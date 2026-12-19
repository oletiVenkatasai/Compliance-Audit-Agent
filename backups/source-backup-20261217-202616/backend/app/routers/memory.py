"""Hindsight Cloud memory Retain, Recall, Reflect, sync log, and retry endpoints."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.gap_memory import HindsightMemoryLog, MemorySyncStatus
from app.schemas.phase3 import (
    MemoryLogResponse,
    MemoryRecallRequest,
    MemoryRecallResponse,
    MemoryReflectRequest,
    MemoryReflectResponse,
    MemoryRetainRequest,
    MemoryRetryResponse,
)
from app.services.hindsight_service import hindsight_service
from app.services.memory_sync_service import (
    process_pending_memory_logs,
    retain_compliance_event,
)
from app.services.redaction_service import (
    redact_credentials,
    redact_sensitive_data,
)

router = APIRouter(prefix="/memory", tags=["Hindsight Memory"])


def _serialize_recall_results(raw: Any) -> list[Dict[str, Any]]:
    items = getattr(raw, "results", None)
    if items is None and isinstance(raw, dict):
        items = raw.get("results", [])
    serialized: list[Dict[str, Any]] = []
    for item in items or []:
        if hasattr(item, "model_dump"):
            serialized.append(item.model_dump())
        elif isinstance(item, dict):
            serialized.append(item)
        else:
            serialized.append({"text": str(item)})
    return [
        redact_sensitive_data(item)
        if isinstance(item, dict)
        else {"text": redact_credentials(str(item))}
        for item in serialized
    ]


@router.post("/retain", response_model=MemoryLogResponse)
def retain_memory_endpoint(
    payload: MemoryRetainRequest,
    db: Session = Depends(get_db),
) -> HindsightMemoryLog:
    """Persist and sync a redacted compliance memory into Hindsight Cloud."""
    return retain_compliance_event(
        db,
        entity_type=payload.entity_type,
        entity_id=payload.entity_id,
        action=payload.action,
        content=payload.content,
        context=payload.context,
        metadata=payload.metadata,
        tags=payload.tags,
        is_demo_data=payload.is_demo_data,
    )


@router.post("/recall", response_model=MemoryRecallResponse)
def recall_memory_endpoint(payload: MemoryRecallRequest) -> MemoryRecallResponse:
    """Query historical organizational compliance memory via Hindsight Recall."""
    if not hindsight_service.is_configured:
        raise HTTPException(
            status_code=503,
            detail="Hindsight Cloud is not configured.",
        )
    safe_query = redact_credentials(payload.query)
    try:
        response = hindsight_service.recall_memory(
            query=safe_query,
            max_tokens=payload.max_tokens,
            budget=payload.budget,
            tags=payload.tags,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Hindsight Recall unavailable: {type(exc).__name__}",
        ) from exc

    return MemoryRecallResponse(
        bank_id=hindsight_service.bank_id,
        query=safe_query,
        results=_serialize_recall_results(response),
    )


@router.post("/reflect", response_model=MemoryReflectResponse)
def reflect_memory_endpoint(payload: MemoryReflectRequest) -> MemoryReflectResponse:
    """Synthesize longitudinal compliance patterns via Hindsight Reflect."""
    if not hindsight_service.is_configured:
        raise HTTPException(
            status_code=503,
            detail="Hindsight Cloud is not configured.",
        )
    safe_query = redact_credentials(payload.query)
    safe_context = redact_credentials(payload.context) if payload.context else None
    try:
        response = hindsight_service.reflect_memory(
            query=safe_query,
            context=safe_context,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Hindsight Reflect unavailable: {type(exc).__name__}",
        ) from exc

    text_val = getattr(response, "text", None)
    if text_val is None and isinstance(response, dict):
        text_val = response.get("text", "")
    based_on = getattr(response, "based_on", None)
    if based_on is None and isinstance(response, dict):
        based_on = response.get("based_on")
    if hasattr(based_on, "model_dump"):
        based_on = based_on.model_dump()

    return MemoryReflectResponse(
        bank_id=hindsight_service.bank_id,
        query=safe_query,
        text=redact_credentials(str(text_val or "")),
        based_on=redact_sensitive_data(based_on),
    )


@router.get("/logs", response_model=list[MemoryLogResponse])
def list_memory_logs(
    sync_status: MemorySyncStatus | None = Query(default=None),
    entity_type: str | None = Query(default=None),
    entity_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[HindsightMemoryLog]:
    """List MySQL-backed Hindsight synchronization logs and retry states."""
    stmt = select(HindsightMemoryLog)
    if sync_status is not None:
        stmt = stmt.where(HindsightMemoryLog.sync_status == sync_status)
    if entity_type is not None:
        stmt = stmt.where(HindsightMemoryLog.entity_type == entity_type)
    if entity_id is not None:
        stmt = stmt.where(HindsightMemoryLog.entity_id == entity_id)
    return list(db.scalars(stmt.order_by(HindsightMemoryLog.created_at.desc(), HindsightMemoryLog.id.desc())).all())


@router.post("/retry-pending", response_model=MemoryRetryResponse)
def retry_pending_memories(
    limit: int = Query(default=50, ge=1, le=500),
    include_future_backoff: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> MemoryRetryResponse:
    """Reconcile and retry pending/failed Hindsight synchronization records."""
    summary = process_pending_memory_logs(
        db,
        limit=limit,
        include_future_backoff=include_future_backoff,
    )
    return MemoryRetryResponse(**summary)
