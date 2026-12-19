"""Idempotent remediation task completion service."""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AuditFinding, FindingLifecycleStatus
from app.models.remediation import RemediationStatus, RemediationTask


def complete_remediation_task(
    db: Session,
    task: RemediationTask,
    *,
    completed_by: str,
    verification_evidence_doc_id: Optional[int] = None,
    verified: bool = False,
) -> tuple[RemediationTask, bool]:
    """Complete a remediation task idempotently.

    Returns (task, already_completed).
    """
    actor = completed_by.strip()
    if not actor:
        raise ValueError("completed_by is required.")

    if task.status in (RemediationStatus.COMPLETED, RemediationStatus.VERIFIED):
        return task, True

    task.status = RemediationStatus.VERIFIED if verified else RemediationStatus.COMPLETED
    task.completed_at = datetime.now(timezone.utc)
    if verification_evidence_doc_id is not None:
        task.verification_evidence_doc_id = verification_evidence_doc_id

    finding = db.get(AuditFinding, task.finding_id)
    if finding is not None:
        sibling_open = db.scalar(
            select(RemediationTask).where(
                RemediationTask.finding_id == finding.id,
                RemediationTask.id != task.id,
                RemediationTask.status.notin_(
                    [RemediationStatus.COMPLETED, RemediationStatus.VERIFIED]
                ),
            )
        )
        if sibling_open is None:
            finding.status = FindingLifecycleStatus.CLOSED

    return task, False
