"""SQLAlchemy MySQL engine, session lifecycle, and verification utilities."""

from collections.abc import Generator
from typing import Any, Dict

import pymysql
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings
from app.services.redaction_service import redact_credentials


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
        duplicate_keys = list(
            conn.execute(
                text(
                    "SELECT event_key FROM hindsight_memory_log "
                    "WHERE event_key IS NOT NULL "
                    "GROUP BY event_key HAVING COUNT(*) > 1"
                )
            ).mappings()
        )
        for duplicate_key_row in duplicate_keys:
            duplicate_key = duplicate_key_row["event_key"]
            rows = list(
                conn.execute(
                    text(
                        "SELECT id, sync_status, document_id, operation_id, "
                        "event_summary, payload_context, payload_metadata, payload_tags, "
                        "retry_count, retained_at "
                        "FROM hindsight_memory_log WHERE event_key = :event_key "
                        "ORDER BY CASE WHEN sync_status = 'SYNCED' THEN 0 ELSE 1 END, id"
                    ),
                    {"event_key": duplicate_key},
                ).mappings()
            )
            if len(rows) < 2:
                continue
            canonical = dict(rows[0])
            canonical_id = canonical["id"]
            for field in (
                "document_id",
                "operation_id",
                "event_summary",
                "payload_context",
                "payload_metadata",
                "payload_tags",
                "retained_at",
            ):
                for row in rows:
                    if row[field] is not None:
                        canonical[field] = row[field]
                        break
            canonical["retry_count"] = max(int(row["retry_count"] or 0) for row in rows)
            canonical["sync_status"] = (
                "SYNCED"
                if any(row["sync_status"] == "SYNCED" for row in rows)
                else canonical["sync_status"]
            )
            conn.execute(
                text(
                    "UPDATE hindsight_memory_log SET "
                    "document_id = :document_id, operation_id = :operation_id, "
                    "event_summary = :event_summary, payload_context = :payload_context, "
                    "payload_metadata = :payload_metadata, payload_tags = :payload_tags, "
                    "retry_count = :retry_count, sync_status = :sync_status, "
                    "retained_at = :retained_at "
                    "WHERE id = :id"
                ),
                {
                    "id": canonical_id,
                    "document_id": canonical["document_id"],
                    "operation_id": canonical["operation_id"],
                    "event_summary": canonical["event_summary"],
                    "payload_context": canonical["payload_context"],
                    "payload_metadata": canonical["payload_metadata"],
                    "payload_tags": canonical["payload_tags"],
                    "retry_count": canonical["retry_count"],
                    "sync_status": canonical["sync_status"],
                    "retained_at": canonical["retained_at"],
                },
            )
            duplicate_ids = [int(row["id"]) for row in rows if int(row["id"]) != canonical_id]
            for duplicate_id in duplicate_ids:
                conn.execute(
                    text("DELETE FROM hindsight_memory_log WHERE id = :id"),
                    {"id": duplicate_id},
                )
        # Defensive second pass: legacy schemas or dialect-specific returned
        # status values must never reach unique-index creation with duplicates.
        all_event_rows = list(
            conn.execute(
                text(
                    "SELECT id, event_key, sync_status "
                    "FROM hindsight_memory_log "
                    "WHERE event_key IS NOT NULL "
                    "ORDER BY event_key, "
                    "CASE WHEN sync_status = 'SYNCED' THEN 0 ELSE 1 END, id"
                )
            ).mappings()
        )
        seen_event_keys: set[str] = set()
        for event_row in all_event_rows:
            event_key = str(event_row["event_key"])
            if event_key in seen_event_keys:
                conn.execute(
                    text("DELETE FROM hindsight_memory_log WHERE id = :id"),
                    {"id": int(event_row["id"])},
                )
            else:
                seen_event_keys.add(event_key)
        # Absolute fallback for schemas/dialects that still report duplicates:
        # preserve each duplicate row by moving it to a deterministic legacy
        # event key, while retaining the original canonical key for the first row.
        remaining_duplicate_keys = list(
            conn.execute(
                text(
                    "SELECT event_key FROM hindsight_memory_log "
                    "WHERE event_key IS NOT NULL "
                    "GROUP BY event_key HAVING COUNT(*) > 1"
                )
            ).mappings()
        )
        for duplicate_key_row in remaining_duplicate_keys:
            duplicate_key = duplicate_key_row["event_key"]
            duplicate_rows = list(
                conn.execute(
                    text(
                        "SELECT id FROM hindsight_memory_log "
                        "WHERE event_key = :event_key "
                        "ORDER BY CASE WHEN sync_status = 'SYNCED' THEN 0 ELSE 1 END, id"
                    ),
                    {"event_key": duplicate_key},
                ).scalars()
            )
            for duplicate_id in duplicate_rows[1:]:
                legacy_key = f"{str(duplicate_key)[:140]}:legacy:{int(duplicate_id)}"
                conn.execute(
                    text(
                        "UPDATE hindsight_memory_log SET event_key = :event_key "
                        "WHERE id = :id"
                    ),
                    {"event_key": legacy_key, "id": int(duplicate_id)},
                )
        # Final absolute guard: every duplicate event-key group must contain
        # exactly one canonical row before the unique index is created.
        event_rows = list(
            conn.execute(
                text(
                    "SELECT id, event_key FROM hindsight_memory_log "
                    "WHERE event_key IS NOT NULL "
                    "ORDER BY event_key, "
                    "CASE WHEN sync_status = 'SYNCED' THEN 0 ELSE 1 END, id"
                )
            ).mappings()
        )
        final_seen: set[str] = set()
        for event_row in event_rows:
            event_key = str(event_row["event_key"])
            if event_key in final_seen:
                conn.execute(
                    text("DELETE FROM hindsight_memory_log WHERE id = :id"),
                    {"id": int(event_row["id"])},
                )
            else:
                final_seen.add(event_key)
        remaining_groups = conn.execute(
            text(
                "SELECT COUNT(*) FROM ("
                "SELECT event_key FROM hindsight_memory_log "
                "WHERE event_key IS NOT NULL "
                "GROUP BY event_key HAVING COUNT(*) > 1"
                ") AS remaining_groups"
            )
        ).scalar()
        if int(remaining_groups or 0) > 0:
            raise RuntimeError(
                f"Duplicate Hindsight event keys remain after reconciliation: "
                f"{int(remaining_groups)}"
            )
        existing_indexes = {idx["name"] for idx in inspector.get_indexes("hindsight_memory_log")}
        if "ix_hindsight_memory_log_event_key" in existing_indexes:
            conn.execute(
                text(
                    "DROP INDEX ix_hindsight_memory_log_event_key "
                    "ON hindsight_memory_log"
                    if dialect == "mysql"
                    else "DROP INDEX ix_hindsight_memory_log_event_key"
                )
            )
        if dialect == "mysql" and "uq_hindsight_event_key" not in existing_indexes:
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


def ensure_audit_finding_unique_index(target_engine=engine) -> None:
    """Deduplicate legacy AI findings and enforce report/finding-code uniqueness."""
    inspector = inspect(target_engine)
    if "audit_findings" not in inspector.get_table_names():
        return

    existing_indexes = {idx["name"] for idx in inspector.get_indexes("audit_findings")}
    if "uq_audit_finding_report_code" in existing_indexes:
        return

    with target_engine.begin() as conn:
        duplicate_keys = list(
            conn.execute(
                text(
                    "SELECT audit_report_id, finding_code "
                    "FROM audit_findings "
                    "GROUP BY audit_report_id, finding_code "
                    "HAVING COUNT(*) > 1"
                )
            ).mappings()
        )
        review_priority = {
            "VALIDATED": 0,
            "REJECTED": 1,
            "PENDING_REVIEW": 2,
        }
        for duplicate_key in duplicate_keys:
            rows = list(
                conn.execute(
                    text(
                        "SELECT id, finding_code, title, description, severity, "
                        "source_page, source_excerpt, extracted_by_ai, review_status, "
                        "validated_by, validated_at, status, is_demo_data "
                        "FROM audit_findings "
                        "WHERE audit_report_id = :audit_report_id "
                        "AND finding_code = :finding_code"
                    ),
                    dict(duplicate_key),
                ).mappings()
            )
            canonical = min(
                (dict(row) for row in rows),
                key=lambda row: (
                    review_priority.get(row["review_status"], 99),
                    int(row["id"]),
                ),
            )
            canonical_id = canonical["id"]
            for field in (
                "title",
                "description",
                "severity",
                "source_page",
                "source_excerpt",
                "validated_by",
                "validated_at",
                "status",
                "is_demo_data",
            ):
                if canonical[field] is None:
                    for row in rows:
                        if row[field] is not None:
                            canonical[field] = row[field]
                            break
            conn.execute(
                text(
                    "UPDATE audit_findings SET "
                    "title = :title, description = :description, severity = :severity, "
                    "source_page = :source_page, source_excerpt = :source_excerpt, "
                    "extracted_by_ai = :extracted_by_ai, review_status = :review_status, "
                    "validated_by = :validated_by, validated_at = :validated_at, "
                    "status = :status, is_demo_data = :is_demo_data "
                    "WHERE id = :id"
                ),
                {
                    **canonical,
                    "id": canonical_id,
                },
            )
            for row in rows:
                if int(row["id"]) != canonical_id:
                    conn.execute(
                        text("DELETE FROM audit_findings WHERE id = :id"),
                        {"id": int(row["id"])},
                    )
        conn.execute(
            text(
                "CREATE UNIQUE INDEX uq_audit_finding_report_code "
                "ON audit_findings (audit_report_id, finding_code)"
            )
        )


def ensure_compliance_gaps_columns(target_engine=engine) -> None:
    """Safely add Phase 4 gap_key and history-tracking columns to compliance_gaps."""
    inspector = inspect(target_engine)
    if "compliance_gaps" not in inspector.get_table_names():
        return

    existing_cols = {col["name"] for col in inspector.get_columns("compliance_gaps")}
    dialect = target_engine.dialect.name
    alter_statements: list[str] = []

    column_defs = [
        ("gap_key", "VARCHAR(180) NULL"),
        ("evidence_fingerprint", "VARCHAR(64) NULL"),
        ("status_note", "TEXT NULL"),
        ("last_seen_at", "DATETIME NULL"),
        ("resolved_at", "DATETIME NULL"),
        ("dismissed_at", "DATETIME NULL"),
    ]
    for col_name, col_sql in column_defs:
        if col_name not in existing_cols:
            alter_statements.append(f"ALTER TABLE compliance_gaps ADD COLUMN {col_name} {col_sql}")

    with target_engine.begin() as conn:
        for stmt in alter_statements:
            conn.execute(text(stmt))
        if alter_statements and "last_seen_at" not in existing_cols:
            conn.execute(
                text(
                    "UPDATE compliance_gaps SET last_seen_at = COALESCE(detected_at, CURRENT_TIMESTAMP) "
                    "WHERE last_seen_at IS NULL"
                )
            )
        if alter_statements and "gap_key" not in existing_cols:
            if dialect == "mysql":
                conn.execute(
                    text(
                        "UPDATE compliance_gaps "
                        "SET gap_key = CONCAT(LOWER(gap_type), ':legacy:', id), "
                        "evidence_fingerprint = SHA2(CONCAT(id, ':', gap_title), 256) "
                        "WHERE gap_key IS NULL"
                    )
                )
                conn.execute(
                    text(
                        "ALTER TABLE compliance_gaps "
                        "MODIFY COLUMN gap_key VARCHAR(180) NOT NULL, "
                        "MODIFY COLUMN evidence_fingerprint VARCHAR(64) NOT NULL, "
                        "MODIFY COLUMN last_seen_at DATETIME NOT NULL"
                    )
                )
            else:
                conn.execute(
                    text(
                        "UPDATE compliance_gaps "
                        "SET gap_key = LOWER(gap_type) || ':legacy:' || id, "
                        "evidence_fingerprint = 'legacy-' || id "
                        "WHERE gap_key IS NULL"
                    )
                )
        existing_indexes = {idx["name"] for idx in inspector.get_indexes("compliance_gaps")}
        if "ix_compliance_gaps_gap_key" not in existing_indexes:
            conn.execute(
                text("CREATE INDEX ix_compliance_gaps_gap_key ON compliance_gaps (gap_key)")
            )


def create_all_tables() -> list[str]:
    """Import all ORM models and create missing tables in MySQL."""
    import app.models  # noqa: F401  # Registers all models on Base.metadata

    Base.metadata.create_all(bind=engine)
    ensure_audit_finding_unique_index(engine)
    ensure_hindsight_memory_log_columns(engine)
    ensure_compliance_gaps_columns(engine)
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
            "detail": redact_credentials(str(exc)),
        }
