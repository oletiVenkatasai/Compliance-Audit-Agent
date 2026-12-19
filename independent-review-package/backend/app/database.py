"""SQLAlchemy MySQL engine, session lifecycle, and verification utilities."""

from collections.abc import Generator
from typing import Any, Dict

import pymysql
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


settings = get_settings()

engine = create_engine(
    settings.mysql_sqlalchemy_url,
    pool_pre_ping=True,
    pool_recycle=3600,
    echo=False,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    """Yield a transactional database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_database_exists() -> None:
    """Create the target MySQL database if it does not already exist."""
    connection = pymysql.connect(
        host=settings.MYSQL_HOST,
        port=settings.MYSQL_PORT,
        user=settings.MYSQL_USER,
        password=settings.MYSQL_PASSWORD.get_secret_value(),
        charset="utf8mb4",
    )
    try:
        with connection.cursor() as cursor:
            safe_db_name = settings.MYSQL_DATABASE.replace("`", "``")
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{safe_db_name}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
        connection.commit()
    finally:
        connection.close()


def ensure_hindsight_memory_log_columns(target_engine=engine) -> None:
    """Safely add persistent sync-tracking columns to existing hindsight_memory_log tables."""
    inspector = inspect(target_engine)
    if "hindsight_memory_log" not in inspector.get_table_names():
        return

    existing_cols = {col["name"]: col for col in inspector.get_columns("hindsight_memory_log")}
    dialect = target_engine.dialect.name
    alter_statements: list[str] = []

    column_defs = [
        ("event_key", "VARCHAR(160) NULL"),
        ("document_id", "VARCHAR(160) NULL"),
        ("operation_id", "VARCHAR(64) NULL"),
        ("sync_status", "VARCHAR(20) NOT NULL DEFAULT 'PENDING'"),
        ("payload_context", "VARCHAR(255) NULL"),
        ("payload_metadata", "TEXT NULL"),
        ("payload_tags", "TEXT NULL"),
        ("retry_count", "INTEGER NOT NULL DEFAULT 0"),
        ("last_attempt_at", "DATETIME NULL"),
        ("next_retry_at", "DATETIME NULL"),
        ("last_error", "TEXT NULL"),
        ("created_at", "DATETIME NULL"),
    ]
    for col_name, col_sql in column_defs:
        if col_name not in existing_cols:
            alter_statements.append(
                f"ALTER TABLE hindsight_memory_log ADD COLUMN {col_name} {col_sql}"
            )

    if dialect == "mysql":
        retained_col = existing_cols.get("retained_at")
        if retained_col is not None and not retained_col.get("nullable", True):
            alter_statements.append(
                "ALTER TABLE hindsight_memory_log MODIFY COLUMN retained_at DATETIME NULL"
            )

    with target_engine.begin() as conn:
        for stmt in alter_statements:
            conn.execute(text(stmt))
        if alter_statements and "created_at" not in existing_cols:
            conn.execute(
                text(
                    "UPDATE hindsight_memory_log SET created_at = COALESCE(retained_at, CURRENT_TIMESTAMP) "
                    "WHERE created_at IS NULL"
                )
            )
        if alter_statements and "event_key" not in existing_cols:
            if dialect == "mysql":
                conn.execute(
                    text(
                        "UPDATE hindsight_memory_log "
                        "SET event_key = CONCAT(entity_type, ':', entity_id, ':legacy:', id), "
                        "document_id = CONCAT('caa-', entity_type, '-', entity_id, '-legacy-', id) "
                        "WHERE event_key IS NULL"
                    )
                )
                conn.execute(
                    text(
                        "ALTER TABLE hindsight_memory_log "
                        "MODIFY COLUMN event_key VARCHAR(160) NOT NULL, "
                        "MODIFY COLUMN document_id VARCHAR(160) NOT NULL, "
                        "MODIFY COLUMN created_at DATETIME NOT NULL"
                    )
                )
            else:
                conn.execute(
                    text(
                        "UPDATE hindsight_memory_log "
                        "SET event_key = entity_type || ':' || entity_id || ':legacy:' || id, "
                        "document_id = 'caa-' || entity_type || '-' || entity_id || '-legacy-' || id "
                        "WHERE event_key IS NULL"
                    )
                )
        existing_indexes = {idx["name"] for idx in inspector.get_indexes("hindsight_memory_log")}
        if "uq_hindsight_event_key" not in existing_indexes:
            conn.execute(
                text(
                    "CREATE UNIQUE INDEX uq_hindsight_event_key "
                    "ON hindsight_memory_log (event_key)"
                )
            )
        if "ix_hindsight_memory_log_sync_status" not in existing_indexes:
            conn.execute(
                text(
                    "CREATE INDEX ix_hindsight_memory_log_sync_status "
                    "ON hindsight_memory_log (sync_status)"
                )
            )


def create_all_tables() -> list[str]:
    """Import all ORM models and create missing tables in MySQL."""
    import app.models  # noqa: F401  # Registers all models on Base.metadata

    Base.metadata.create_all(bind=engine)
    ensure_hindsight_memory_log_columns(engine)
    inspector = inspect(engine)
    return sorted(inspector.get_table_names())


def verify_mysql_connection() -> Dict[str, Any]:
    """Verify live MySQL connectivity and return safe diagnostics."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            version_row = conn.execute(text("SELECT VERSION()")).scalar()
        inspector = inspect(engine)
        tables = sorted(inspector.get_table_names())
        return {
            "status": "connected",
            "host": settings.MYSQL_HOST,
            "port": settings.MYSQL_PORT,
            "database": settings.MYSQL_DATABASE,
            "mysql_version": str(version_row) if version_row else None,
            "table_count": len(tables),
            "tables": tables,
        }
    except Exception as exc:
        return {
            "status": "error",
            "host": settings.MYSQL_HOST,
            "port": settings.MYSQL_PORT,
            "database": settings.MYSQL_DATABASE,
            "error": type(exc).__name__,
            "detail": str(exc),
        }
