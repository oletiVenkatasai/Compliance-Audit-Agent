"""Pydantic schemas for system health and configuration verification."""

from typing import Any, Dict, Optional

from pydantic import BaseModel


class ServiceHealth(BaseModel):
    """Non-sensitive connectivity and configuration state for a subsystem."""

    configured: bool
    status: str
    details: Optional[Dict[str, Any]] = None


class HealthResponse(BaseModel):
    """Aggregate health response for FastAPI, MySQL, Groq, and Hindsight Cloud."""

    app_name: str
    environment: str
    mysql: ServiceHealth
    groq: ServiceHealth
    hindsight: ServiceHealth
