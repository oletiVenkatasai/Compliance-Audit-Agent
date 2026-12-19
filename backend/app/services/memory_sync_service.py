"""Persistent outbox, Cloud reconciliation, and non-blocking retry for Hindsight memory."""

from datetime import datetime, timedelta, timezone
import json
import logging
import re
from typing import Any, Dict, Optional
import uuid

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.audit import AuditFinding, AuditReport
from app.models.gap_memory import HindsightMemoryLog, MemorySyncStatus
from app.services.hindsight_service import hindsight_service
from app.services.redaction_service import redact_credentials, redact_mapping

logger = logging.getLogger(__name__)

_DOC_ID_SAFE_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def build_event_key(entity_type: str, entity_id: int, action: str) -> str:
    """Build a deterministic uniqueness key for a logical compliance memory event."""
    safe_type = redact_credentials(entity_type.strip().lower())
    safe_action = redact_credentials(action.strip().lower())
    raw = f"{safe_type}:{entity_id}:{safe_action}"
    return raw[:160]


def build_document_id(bank_id: str, event_key: str) -> str:
    """Build a deterministic Hindsight document_id for idempotent replace/reconciliation."""
    safe_bank_id = redact_credentials(bank_id)
    safe_event_key = redact_credentials(event_key)
    slug = _DOC_ID_SAFE_RE.sub("-", f"{safe_bank_id}-{safe_event_key}").strip("-")
    return f"caa-{slug}"[:160]


def build_operation_id(bank_id: str, event_key: str) -> str:
    """Build a deterministic UUIDv5 operation_id for Hindsight async idempotency."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{bank_id}:{event_key}"))


def _serialize_metadata(metadata: Optional[Dict[str, Any]]) -> Optional[str]:
    cleaned = redact_mapping(metadata)
    if not cleaned:
        return None
    return json.dumps(cleaned, sort_keys=True)


def _deserialize_metadata(raw: Optional[str]) -> Optional[Dict[str, str]]:
    if not raw:
        return None
    try:
        loaded = json.loads(raw)
        if isinstance(loaded, dict):
            return {str(k): redact_credentials(str(v)) for k, v in loaded.items()}
    except ValueError:
        pass
    return None


def _serialize_tags(tags: Optional[list[str]]) -> Optional[str]:
    if not tags:
        return None
    cleaned = [redact_credentials(str(tag).strip()) for tag in tags if str(tag).strip()]
    return json.dumps(cleaned) if cleaned else None


def _deserialize_tags(raw: Optional[str]) -> Optional[list[str]]:
    if not raw:
        return None
    try:
        loaded = json.loads(raw)
        if isinstance(loaded, list):
            return [redact_credentials(str(item)) for item in loaded if item]
    except ValueError:
        pass
    return None


def _mark_audit_report_synced(db: Session, log: HindsightMemoryLog) -> None:
    """Update AuditReport.hindsight_synced when a finding/report memory is synced."""
    if log.entity_type == "audit_report":
        report = db.get(AuditReport, log.entity_id)
        if report is not None:
            report.hindsight_synced = True
    elif log.entity_type == "audit_finding":
        finding = db.get(AuditFinding, log.entity_id)
        if finding is not None:
            report = db.get(AuditReport, finding.audit_report_id)
            if report is not None:
                report.hindsight_synced = True


def queue_memory_event(
    db: Session,
    *,
    entity_type: str,
    entity_id: int,
    action: str,
    content: str,
    context: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    tags: Optional[list[str]] = None,
    is_demo_data: bool = False,
) -> tuple[HindsightMemoryLog, bool]:
    """Persist a redacted PENDING outbox row in MySQL before calling Hindsight Cloud.

    Returns (log, already_existed).
    """
    settings = get_settings()
    bank_id = settings.HINDSIGHT_BANK_ID
    safe_entity_type = redact_credentials(entity_type.strip().lower())[:50]
    safe_action = redact_credentials(action.strip().lower())[:50]
    event_key = build_event_key(safe_entity_type, entity_id, safe_action)
    document_id = build_document_id(bank_id, event_key)
    operation_id = build_operation_id(bank_id, event_key)

    safe_content = redact_credentials(content)
    safe_context = redact_credentials(context)[:255] if context else None
    serialized_meta = _serialize_metadata(metadata)
    serialized_tags = _serialize_tags(tags)

    existing = db.scalar(
        select(HindsightMemoryLog).where(HindsightMemoryLog.event_key == event_key)
    )
    if existing is not None:
        if existing.sync_status == MemorySyncStatus.SYNCED:
            return existing, True
        existing.event_summary = safe_content
        existing.payload_context = safe_context
        existing.payload_metadata = serialized_meta
        existing.payload_tags = serialized_tags
        existing.document_id = existing.document_id or document_id
        existing.operation_id = existing.operation_id or operation_id
        db.commit()
        db.refresh(existing)
        return existing, True

    log = HindsightMemoryLog(
        bank_id=bank_id,
        entity_type=safe_entity_type,
        entity_id=entity_id,
        event_key=event_key,
        document_id=document_id,
        operation_id=operation_id,
        sync_status=MemorySyncStatus.PENDING,
        event_summary=safe_content,
        payload_context=safe_context,
        payload_metadata=serialized_meta,
        payload_tags=serialized_tags,
        retry_count=0,
        next_retry_at=_utcnow(),
        is_demo_data=is_demo_data,
        created_at=_utcnow(),
    )
    db.add(log)
    try:
        db.commit()
        db.refresh(log)
        return log, False
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(HindsightMemoryLog).where(HindsightMemoryLog.event_key == event_key)
        )
        if existing is not None:
            return existing, True
        raise


def sync_memory_log(
    db: Session,
    log: HindsightMemoryLog,
    *,
    check_cloud_first: bool = False,
) -> tuple[HindsightMemoryLog, str]:
    """Synchronize a single HindsightMemoryLog entry without blocking compliance flows.

    Returns (log, outcome) where outcome is one of:
    'already_synced', 'reconciled', 'synced', 'pending_unconfigured', 'failed', 'local_commit_failed'.
    """
    if log.sync_status == MemorySyncStatus.SYNCED:
        return log, "already_synced"

    if not hindsight_service.is_configured:
        log.last_attempt_at = _utcnow()
        log.last_error = "Hindsight Cloud is not configured."
        try:
            db.commit()
            db.refresh(log)
        except Exception:
            db.rollback()
        return log, "pending_unconfigured"

    should_reconcile = (
        check_cloud_first or log.retry_count > 0 or log.last_attempt_at is not None
    )

    try:
        if should_reconcile and hindsight_service.document_exists(log.document_id):
            now = _utcnow()
            log.sync_status = MemorySyncStatus.SYNCED
            log.retained_at = log.retained_at or now
            log.last_attempt_at = now
            log.next_retry_at = None
            log.last_error = None
            _mark_audit_report_synced(db, log)
            db.commit()
            db.refresh(log)
            return log, "reconciled"

        log.operation_id = log.operation_id or build_operation_id(log.bank_id, log.event_key)
        log.last_attempt_at = _utcnow()
        db.commit()
        db.refresh(log)

        metadata = _deserialize_metadata(log.payload_metadata) or {}
        metadata.setdefault("event_key", log.event_key)
        metadata.setdefault("entity_type", log.entity_type)
        metadata.setdefault("entity_id", str(log.entity_id))

        retain_response = hindsight_service.retain_memory(
            content=log.event_summary,
            context=log.payload_context,
            metadata=metadata,
            document_id=log.document_id,
            tags=_deserialize_tags(log.payload_tags),
            update_mode="replace",
            retain_async=True,
            operation_id=log.operation_id,
        )
        response_success = (
            retain_response.get("success")
            if isinstance(retain_response, dict)
            else getattr(retain_response, "success", None)
        )
        if response_success is False:
            raise RuntimeError("Hindsight Cloud did not accept the Retain operation.")

        response_operation_id = (
            retain_response.get("operation_id")
            if isinstance(retain_response, dict)
            else getattr(retain_response, "operation_id", None)
        )
        if response_operation_id and response_operation_id != log.operation_id:
            raise RuntimeError("Hindsight Cloud returned an unexpected operation ID.")

        operation_status = hindsight_service.get_operation_status(log.operation_id)
        raw_status = getattr(operation_status, "status", None)
        operation_state = getattr(raw_status, "value", raw_status)
        operation_state = str(operation_state).lower()

        if operation_state in ("failed", "cancelled"):
            retry_response = hindsight_service.retry_operation(log.operation_id)
            retry_success = (
                retry_response.get("success")
                if isinstance(retry_response, dict)
                else getattr(retry_response, "success", None)
            )
            if retry_success is False:
                raise RuntimeError("Hindsight Cloud did not requeue the Retain operation.")
            operation_state = "pending"

        if operation_state in ("pending", "processing"):
            now = _utcnow()
            log.sync_status = MemorySyncStatus.PENDING
            log.last_attempt_at = now
            log.next_retry_at = now + timedelta(seconds=30)
            log.last_error = None
            db.commit()
            db.refresh(log)
            return log, "pending_operation"
        if operation_state != "completed":
            raise RuntimeError("Hindsight Cloud returned an unknown Retain operation status.")
    except Exception as exc:
        logger.warning(
            "Hindsight sync deferred for %s (%s)",
            log.event_key,
            type(exc).__name__,
        )
        db.rollback()
        persisted = db.get(HindsightMemoryLog, log.id)
        if persisted is None:
            return log, "failed"
        persisted.retry_count += 1
        persisted.sync_status = MemorySyncStatus.FAILED
        now = _utcnow()
        persisted.last_attempt_at = now
        backoff_seconds = min(3600, 30 * (2 ** max(0, persisted.retry_count - 1)))
        persisted.next_retry_at = now + timedelta(seconds=backoff_seconds)
        persisted.last_error = redact_credentials(f"{type(exc).__name__}: {exc}")[:2000]
        try:
            db.commit()
            db.refresh(persisted)
        except Exception:
            db.rollback()
        return persisted, "failed"

    now = _utcnow()
    log.sync_status = MemorySyncStatus.SYNCED
    log.retained_at = now
    log.last_attempt_at = now
    log.next_retry_at = None
    log.last_error = None
    _mark_audit_report_synced(db, log)

    try:
        db.commit()
        db.refresh(log)
        return log, "synced"
    except Exception as db_exc:
        # Cloud Retain succeeded while local MySQL log update failed.
        # Keep the pre-committed PENDING outbox row intact for reconciliation.
        logger.warning(
            "Local MySQL status update failed after Cloud retain for %s (%s)",
            log.event_key,
            type(db_exc).__name__,
        )
        db.rollback()
        persisted = db.get(HindsightMemoryLog, log.id)
        return (persisted if persisted is not None else log), "local_commit_failed"


def retain_compliance_event(
    db: Session,
    *,
    entity_type: str,
    entity_id: int,
    action: str,
    content: str,
    context: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    tags: Optional[list[str]] = None,
    is_demo_data: bool = False,
) -> HindsightMemoryLog:
    """Persist an outbox record in MySQL and attempt non-blocking Hindsight sync."""
    log, already_existed = queue_memory_event(
        db,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        content=content,
        context=context,
        metadata=metadata,
        tags=tags,
        is_demo_data=is_demo_data,
    )
    if log.sync_status == MemorySyncStatus.SYNCED:
        return log
    updated_log, _outcome = sync_memory_log(
        db,
        log,
        check_cloud_first=already_existed,
    )
    return updated_log


def process_pending_memory_logs(
    db: Session,
    *,
    limit: int = 50,
    include_future_backoff: bool = False,
) -> Dict[str, int]:
    """Retry and reconcile PENDING/FAILED HindsightMemoryLog entries from MySQL."""
    now = _utcnow()
    stmt = select(HindsightMemoryLog).where(
        HindsightMemoryLog.sync_status.in_(
            [MemorySyncStatus.PENDING, MemorySyncStatus.FAILED]
        )
    )
    if not include_future_backoff:
        stmt = stmt.where(
            or_(
                HindsightMemoryLog.next_retry_at.is_(None),
                HindsightMemoryLog.next_retry_at <= now,
            )
        )
    stmt = stmt.order_by(HindsightMemoryLog.created_at.asc()).limit(limit)

    logs = list(db.scalars(stmt).all())
    summary = {
        "processed": 0,
        "reconciled": 0,
        "synced": 0,
        "failed": 0,
        "skipped": 0,
    }

    for entry in logs:
        summary["processed"] += 1
        _updated, outcome = sync_memory_log(db, entry, check_cloud_first=True)
        if outcome == "reconciled":
            summary["reconciled"] += 1
        elif outcome == "synced":
            summary["synced"] += 1
        elif outcome in ("failed", "local_commit_failed"):
            summary["failed"] += 1
        else:
            summary["skipped"] += 1

    return summary
