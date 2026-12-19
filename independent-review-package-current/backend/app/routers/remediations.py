"""Remediation task CRUD and idempotent completion endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.audit import AuditFinding, FindingLifecycleStatus, FindingReviewStatus
from app.models.document import Document
from app.models.remediation import RemediationStatus, RemediationTask
from app.schemas.phase3 import (
    RemediationCompleteRequest,
    RemediationCompleteResponse,
    RemediationCreate,
    RemediationResponse,
    RemediationUpdate,
)
from app.services.memory_sync_service import retain_compliance_event
from app.services.remediation_service import complete_remediation_task

router = APIRouter(prefix="/remediations", tags=["Remediations"])


@router.post("", response_model=RemediationResponse, status_code=status.HTTP_201_CREATED)
def create_remediation(
    payload: RemediationCreate,
    db: Session = Depends(get_db),
) -> RemediationTask:
    finding = db.get(AuditFinding, payload.finding_id)
    if finding is None:
        raise HTTPException(status_code=404, detail="Audit finding not found.")

    task = RemediationTask(
        **payload.model_dump(),
        status=RemediationStatus.NOT_STARTED,
    )
    if (
        finding.review_status == FindingReviewStatus.VALIDATED
        and finding.status == FindingLifecycleStatus.OPEN
    ):
        finding.status = FindingLifecycleStatus.IN_REMEDIATION

    db.add(task)
    db.commit()
    db.refresh(task)
    return task


@router.get("", response_model=list[RemediationResponse])
def list_remediations(
    finding_id: int | None = Query(default=None),
    task_status: RemediationStatus | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> list[RemediationTask]:
    stmt = select(RemediationTask)
    if finding_id is not None:
        stmt = stmt.where(RemediationTask.finding_id == finding_id)
    if task_status is not None:
        stmt = stmt.where(RemediationTask.status == task_status)
    return list(db.scalars(stmt.order_by(RemediationTask.updated_at.desc())).all())


@router.get("/{task_id}", response_model=RemediationResponse)
def get_remediation(task_id: int, db: Session = Depends(get_db)) -> RemediationTask:
    task = db.get(RemediationTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Remediation task not found.")
    return task


@router.patch("/{task_id}", response_model=RemediationResponse)
def update_remediation(
    task_id: int,
    payload: RemediationUpdate,
    db: Session = Depends(get_db),
) -> RemediationTask:
    task = db.get(RemediationTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Remediation task not found.")
    if payload.status in (RemediationStatus.COMPLETED, RemediationStatus.VERIFIED):
        raise HTTPException(
            status_code=400,
            detail="Use POST /api/remediations/{task_id}/complete to complete a task.",
        )
    if payload.verification_evidence_doc_id is not None:
        if db.get(Document, payload.verification_evidence_doc_id) is None:
            raise HTTPException(status_code=400, detail="Verification evidence document not found.")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(task, field, value)

    db.commit()
    db.refresh(task)
    return task


@router.post("/{task_id}/complete", response_model=RemediationCompleteResponse)
def complete_remediation(
    task_id: int,
    payload: RemediationCompleteRequest,
    db: Session = Depends(get_db),
) -> RemediationCompleteResponse:
    task = db.get(RemediationTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Remediation task not found.")
    if payload.verification_evidence_doc_id is not None:
        if db.get(Document, payload.verification_evidence_doc_id) is None:
            raise HTTPException(status_code=400, detail="Verification evidence document not found.")

    try:
        task, already_completed = complete_remediation_task(
            db,
            task,
            completed_by=payload.completed_by,
            verification_evidence_doc_id=payload.verification_evidence_doc_id,
            verified=payload.verified,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if already_completed:
        return RemediationCompleteResponse(
            remediation=task,
            already_completed=True,
            memory_sync_status=None,
        )

    db.commit()
    db.refresh(task)

    finding = db.get(AuditFinding, task.finding_id)
    finding_label = finding.finding_code if finding is not None else str(task.finding_id)
    notes_part = f" Notes: {payload.completion_notes.strip()}" if payload.completion_notes else ""
    content = (
        f"Remediation task #{task.id} ({task.title}) for finding {finding_label} "
        f"marked {task.status.value} by {payload.completed_by.strip()}.{notes_part}"
    )

    memory_log = retain_compliance_event(
        db,
        entity_type="remediation_task",
        entity_id=task.id,
        action="completed",
        content=content,
        context=f"remediation_completion:{finding_label}",
        metadata={
            "remediation_id": str(task.id),
            "finding_code": finding_label,
            "completed_by": payload.completed_by.strip(),
            "status": task.status.value,
        },
        tags=["remediation", finding_label],
        is_demo_data=task.is_demo_data,
    )
    db.refresh(task)

    return RemediationCompleteResponse(
        remediation=task,
        already_completed=False,
        memory_sync_status=memory_log.sync_status,
    )
