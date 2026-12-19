"""Health check and system verification endpoints."""

from fastapi import APIRouter, Query

from app.config import get_settings
from app.database import verify_mysql_connection
from app.schemas.health import HealthResponse, ServiceHealth
from app.services.groq_service import groq_service
from app.services.hindsight_service import hindsight_service

router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthResponse)
def get_health(
    live: bool = Query(
        default=False,
        description="When true, performs live API verification against Groq and Hindsight Cloud.",
    ),
) -> HealthResponse:
    """Verify MySQL connectivity and report Groq / Hindsight Cloud readiness."""
    settings = get_settings()

    mysql_diag = verify_mysql_connection()
    mysql_status = mysql_diag.pop("status", "error")
    mysql_health = ServiceHealth(
        configured=settings.mysql_configured or mysql_status == "connected",
        status=mysql_status,
        details=mysql_diag,
    )

    groq_diag = groq_service.check_status(live=live)
    groq_health = ServiceHealth(**groq_diag)

    hindsight_diag = hindsight_service.check_status(live=live)
    hindsight_health = ServiceHealth(**hindsight_diag)

    return HealthResponse(
        app_name=settings.APP_NAME,
        environment=settings.APP_ENV,
        mysql=mysql_health,
        groq=groq_health,
        hindsight=hindsight_health,
    )
