"""FastAPI application entry point for the Compliance & Audit Agent."""

from contextlib import asynccontextmanager
import logging
import os
import threading

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

from app.config import STORAGE_UPLOADS_DIR, get_settings
from app.database import (
    SessionLocal,
    ensure_compliance_gaps_columns,
    ensure_hindsight_memory_log_columns,
)
from app.routers import (
    audits,
    chat,
    controls,
    documents,
    gaps,
    health,
    memory,
    policies,
    regulations,
    remediations,
)
from app.services.hindsight_service import hindsight_service
from app.services.memory_sync_service import process_pending_memory_logs
from app.services.redaction_service import redact_credentials

settings = get_settings()
logger = logging.getLogger(__name__)
MEMORY_SYNC_RETRY_INTERVAL_SECONDS = 60


def reconcile_pending_memories_on_startup() -> dict[str, int] | None:
    """Best-effort reconciliation of pending Hindsight logs after an app restart."""
    if not hindsight_service.is_configured:
        return None
    db = SessionLocal()
    try:
        return process_pending_memory_logs(db, limit=50, include_future_backoff=False)
    except Exception as exc:
        logger.warning("Startup Hindsight reconciliation skipped (%s)", type(exc).__name__)
        return None
    finally:
        db.close()


def memory_sync_retry_worker(
    stop_event: threading.Event,
    interval_seconds: int = MEMORY_SYNC_RETRY_INTERVAL_SECONDS,
) -> None:
    """Keep retrying the persistent outbox while the application process is running."""
    while not stop_event.is_set():
        reconcile_pending_memories_on_startup()
        if stop_event.wait(interval_seconds):
            break


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Ensure local storage directories, schema upgrades, and startup recovery run safely."""
    STORAGE_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    retry_stop_event = threading.Event()
    retry_thread: threading.Thread | None = None
    if settings.mysql_configured and "PYTEST_CURRENT_TEST" not in os.environ:
        try:
            ensure_hindsight_memory_log_columns()
            ensure_compliance_gaps_columns()
            if hindsight_service.is_configured:
                retry_thread = threading.Thread(
                    target=memory_sync_retry_worker,
                    args=(retry_stop_event,),
                    name="hindsight-startup-reconcile",
                    daemon=True,
                )
                retry_thread.start()
        except Exception as exc:
            logger.warning("Startup schema/reconcile check skipped (%s)", type(exc).__name__)
    try:
        yield
    finally:
        retry_stop_event.set()
        if retry_thread is not None:
            retry_thread.join(timeout=2)


app = FastAPI(
    title=settings.APP_NAME,
    version="0.1.0",
    description=(
        "AI-powered compliance management and audit readiness platform "
        "backed by MySQL, Groq, PyMuPDF, and Hindsight Cloud."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router, prefix="/api")
app.include_router(documents.router, prefix="/api")
app.include_router(controls.router, prefix="/api")
app.include_router(audits.router, prefix="/api")
app.include_router(regulations.router, prefix="/api")
app.include_router(policies.router, prefix="/api")
app.include_router(remediations.router, prefix="/api")
app.include_router(memory.router, prefix="/api")
app.include_router(gaps.router, prefix="/api")
app.include_router(chat.router, prefix="/api")


@app.exception_handler(OperationalError)
async def handle_db_operational_error(
    _request: Request, exc: OperationalError
) -> JSONResponse:
    """Return a CORS-friendly 503 error when MySQL is unreachable or misconfigured."""
    detail = redact_credentials(str(exc.orig or exc))
    return JSONResponse(
        status_code=503,
        content={
            "detail": (
                "Database unavailable. Check MYSQL_HOST, MYSQL_PORT, MYSQL_USER, "
                "MYSQL_PASSWORD, and MYSQL_DATABASE in root .env and ensure MySQL "
                f"is running and initialized. ({detail})"
            )
        },
    )


@app.get("/")
def root() -> dict[str, str]:
    """Root endpoint pointing to API health and interactive OpenAPI docs."""
    return {
        "app": settings.APP_NAME,
        "status": "running",
        "health": "/api/health",
        "docs": "/docs",
    }
