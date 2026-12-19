"""Audit report, finding, and human-review queue endpoints."""

from datetime import datetime, timezone
import json
import threading
from contextlib import contextmanager

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.database import get_db
from app.models.audit import (
    AuditFinding,
    AuditProcessingStatus,
    AuditReport,
    FindingReviewStatus,
    FindingSeverity,
)
from app.models.control import Control
from app.models.document import Document
from app.models.document_page import DocumentPage
from app.models.regulation import RegulatoryFramework, RegulatoryRequirement
from app.schemas.compliance import (
    AuditReportCreate,
    AuditReportResponse,
    FindingCreate,
    FindingDecision,
    FindingResponse,
)
from app.services.groq_service import groq_service
from app.services.memory_sync_service import retain_compliance_event
from app.services.review_service import apply_human_review

router = APIRouter(tags=["Audits"])
_EXTRACTION_LOCKS: dict[int, threading.Lock] = {}


@contextmanager
def serialized_extraction(report_id: int):
    lock = _EXTRACTION_LOCKS.setdefault(report_id, threading.Lock())
    acquired = lock.acquire(blocking=False)
    if not acquired:
        yield False
        return
    try:
        yield True
    finally:
        lock.release()


def existing_ai_findings(db: Session, report_id: int) -> list[AuditFinding]:
    return list(
        db.scalars(
            select(AuditFinding)
            .where(
                AuditFinding.audit_report_id == report_id,
                AuditFinding.extracted_by_ai.is_(True),
            )
            .order_by(AuditFinding.created_at.desc())
        ).all()
    )


@router.post("/audit-reports", response_model=AuditReportResponse, status_code=status.HTTP_201_CREATED)
def create_audit_report(payload: AuditReportCreate, db: Session = Depends(get_db)) -> AuditReport:
    if payload.framework_id is not None and db.get(RegulatoryFramework, payload.framework_id) is None:
        raise HTTPException(status_code=400, detail="Framework not found.")
    if payload.document_id is not None and db.get(Document, payload.document_id) is None:
        raise HTTPException(status_code=400, detail="Document not found.")

    report = AuditReport(
        **payload.model_dump(),
        processing_status=AuditProcessingStatus.UPLOADED,
        hindsight_synced=False,
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return report


@router.get("/audit-reports", response_model=list[AuditReportResponse])
def list_audit_reports(db: Session = Depends(get_db)) -> list[AuditReport]:
    return list(db.scalars(select(AuditReport).order_by(AuditReport.audit_date.desc())).all())


@router.get("/audit-reports/{report_id}", response_model=AuditReportResponse)
def get_audit_report(report_id: int, db: Session = Depends(get_db)) -> AuditReport:
    report = db.get(AuditReport, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Audit report not found.")
    return report


@router.post("/audit-reports/{report_id}/extract-findings", response_model=list[FindingResponse])
def extract_structured_findings(
    report_id: int,
    db: Session = Depends(get_db),
) -> list[AuditFinding]:
    with serialized_extraction(report_id) as acquired:
        if not acquired:
            raise HTTPException(
                status_code=409,
                detail="Audit finding extraction is already in progress.",
            )
        return extract_structured_findings_impl(report_id, db)


def extract_structured_findings_impl(report_id: int, db: Session) -> list[AuditFinding]:
    report = db.get(AuditReport, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Audit report not found.")
    if report.processing_status == AuditProcessingStatus.EXTRACTED:
        return existing_ai_findings(db, report_id)
    existing = existing_ai_findings(db, report_id)
    if existing:
        return existing

    claimed = db.execute(
        update(AuditReport)
        .where(
            AuditReport.id == report_id,
            AuditReport.processing_status.in_(
                [
                    AuditProcessingStatus.UPLOADED,
                    AuditProcessingStatus.FAILED,
                ]
            ),
        )
        .values(processing_status=AuditProcessingStatus.EXTRACTING)
    )
    db.commit()
    if claimed.rowcount != 1:
        db.refresh(report)
        if report.processing_status == AuditProcessingStatus.EXTRACTED:
            return existing_ai_findings(db, report_id)
        raise HTTPException(
            status_code=409,
            detail="Audit finding extraction is already in progress.",
        )
    def restore_claim_after_validation_failure(status_code: int, detail: str):
        report.processing_status = AuditProcessingStatus.FAILED
        db.commit()
        raise HTTPException(status_code=status_code, detail=detail)

    if report.document_id is None:
        restore_claim_after_validation_failure(
            400,
            "Audit report has no linked source document.",
        )
    if not groq_service.is_configured:
        restore_claim_after_validation_failure(
            503,
            "Groq is not configured.",
        )

    pages = list(
        db.scalars(
            select(DocumentPage)
            .where(DocumentPage.document_id == report.document_id)
            .order_by(DocumentPage.page_number)
        ).all()
    )
    if not pages:
        restore_claim_after_validation_failure(
            400,
            "The source document has no extracted page text.",
        )

    evidence = "\n\n".join(
        f"PAGE {page.page_number}\n{page.extracted_text[:12000]}" for page in pages
    )
    prompt = (
        "Extract only explicit audit findings present in the evidence below. "
        "Do not infer, invent, or add regulations, evidence, or citations. "
        "Return JSON with key findings; each item must contain title, description, "
        "severity (CRITICAL/HIGH/MEDIUM/LOW/OBSERVATION), source_page, and source_excerpt. "
        "source_excerpt must be copied exactly from evidence and source_page must match that page."
    )
    try:
        raw = groq_service.chat_completion(
            [
                {"role": "system", "content": prompt},
                {"role": "user", "content": evidence[:60000]},
            ],
            temperature=0.0,
            max_tokens=3000,
            response_format={"type": "json_object"},
        )
        payload = json.loads(raw)
    except Exception as exc:
        report.processing_status = AuditProcessingStatus.FAILED
        db.commit()
        raise HTTPException(status_code=502, detail=f"Groq extraction failed: {type(exc).__name__}") from exc

    candidates = payload.get("findings", []) if isinstance(payload, dict) else []
    created: list[AuditFinding] = []
    for index, candidate in enumerate(candidates, start=1):
        if not isinstance(candidate, dict):
            continue
        try:
            severity = FindingSeverity(candidate.get("severity"))
        except (TypeError, ValueError):
            continue
        source_page = candidate.get("source_page")
        source_excerpt = candidate.get("source_excerpt")
        if not isinstance(source_page, int) or not isinstance(source_excerpt, str):
            continue
        page = next((item for item in pages if item.page_number == source_page), None)
        if page is None or source_excerpt.strip() not in page.extracted_text:
            continue
        title = str(candidate.get("title", "")).strip()
        description = str(candidate.get("description", "")).strip()
        if not title or not description:
            continue

        finding = AuditFinding(
            audit_report_id=report_id,
            finding_code=f"{report_id}-AI-{index:04d}",
            title=title[:255],
            description=description,
            severity=severity,
            source_page=source_page,
            source_excerpt=source_excerpt.strip(),
            extracted_by_ai=True,
            review_status=FindingReviewStatus.PENDING_REVIEW,
            is_demo_data=report.is_demo_data,
        )
        db.add(finding)
        created.append(finding)

    report.processing_status = AuditProcessingStatus.EXTRACTED
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        db.refresh(report)
        existing_after_conflict = existing_ai_findings(db, report_id)
        if existing_after_conflict:
            report.processing_status = AuditProcessingStatus.EXTRACTED
            db.commit()
            return existing_after_conflict
        raise
    for finding in created:
        db.refresh(finding)
    return created


@router.post(
    "/audit-reports/{report_id}/findings",
    response_model=FindingResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_finding(
    report_id: int,
    payload: FindingCreate,
    db: Session = Depends(get_db),
) -> AuditFinding:
    if db.get(AuditReport, report_id) is None:
        raise HTTPException(status_code=404, detail="Audit report not found.")
    if payload.requirement_id is not None and db.get(RegulatoryRequirement, payload.requirement_id) is None:
        raise HTTPException(status_code=400, detail="Requirement not found.")
    if payload.control_id is not None and db.get(Control, payload.control_id) is None:
        raise HTTPException(status_code=400, detail="Control not found.")

    finding = AuditFinding(
        audit_report_id=report_id,
        **payload.model_dump(),
        review_status=FindingReviewStatus.PENDING_REVIEW,
    )
    db.add(finding)
    db.commit()
    db.refresh(finding)
    return finding


@router.get("/review/findings", response_model=list[FindingResponse])
def human_review_queue(db: Session = Depends(get_db)) -> list[AuditFinding]:
    return list(
        db.scalars(
            select(AuditFinding)
            .where(AuditFinding.review_status == FindingReviewStatus.PENDING_REVIEW)
            .order_by(AuditFinding.created_at.desc())
        ).all()
    )


@router.get("/audit-findings/review-queue", response_model=list[FindingResponse])
def audit_finding_review_queue(db: Session = Depends(get_db)) -> list[AuditFinding]:
    return list(
        db.scalars(
            select(AuditFinding)
            .where(AuditFinding.review_status == FindingReviewStatus.PENDING_REVIEW)
            .order_by(AuditFinding.created_at.desc())
        ).all()
    )


@router.post("/review/findings/{finding_id}/decision", response_model=FindingResponse)
def decide_finding(
    finding_id: int,
    payload: FindingDecision,
    db: Session = Depends(get_db),
) -> AuditFinding:
    finding = db.get(AuditFinding, finding_id)
    if finding is None:
        raise HTTPException(status_code=404, detail="Audit finding not found.")
    try:
        apply_human_review(finding, payload.decision.value, payload.validated_by)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    db.refresh(finding)

    if finding.review_status == FindingReviewStatus.VALIDATED:
        report = db.get(AuditReport, finding.audit_report_id)
        report_title = report.title if report is not None else f"Report #{finding.audit_report_id}"
        content = (
            f"Validated audit finding {finding.finding_code} ({finding.severity.value}) "
            f"in {report_title}: {finding.title}. {finding.description}"
        )
        retain_compliance_event(
            db,
            entity_type="audit_finding",
            entity_id=finding.id,
            action="validated",
            content=content,
            context=f"audit_finding_validation:{finding.finding_code}",
            metadata={
                "finding_code": finding.finding_code,
                "severity": finding.severity.value,
                "validated_by": finding.validated_by or payload.validated_by,
                "audit_report_id": str(finding.audit_report_id),
            },
            tags=["audit_finding", finding.severity.value, finding.finding_code],
            is_demo_data=finding.is_demo_data,
        )
        db.refresh(finding)

    return finding
