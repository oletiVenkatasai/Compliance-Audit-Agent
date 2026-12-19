"""Deterministic compliance gap detection and lifecycle management endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.gap_memory import ComplianceGap, GapRiskLevel, GapStatus, GapType
from app.schemas.phase4 import (
    ComplianceGapResponse,
    GapScanRequest,
    GapScanResponse,
    GapStatusUpdateRequest,
)
from app.services.gap_detection_service import run_deterministic_gap_scan, update_gap_status

router = APIRouter(prefix="/gaps", tags=["Compliance Gaps"])


@router.post("/scan", response_model=GapScanResponse)
def scan_compliance_gaps(
    payload: GapScanRequest = GapScanRequest(),
    db: Session = Depends(get_db),
) -> GapScanResponse:
    """Run deterministic MySQL gap detection with optional non-authoritative Hindsight context."""
    result = run_deterministic_gap_scan(
        db,
        enrich_with_hindsight=payload.enrich_with_hindsight,
    )
    return GapScanResponse(**result)


@router.get("", response_model=list[ComplianceGapResponse])
def list_compliance_gaps(
    gap_status: GapStatus | None = Query(default=None, alias="status"),
    gap_type: GapType | None = Query(default=None),
    risk_level: GapRiskLevel | None = Query(default=None),
    requirement_id: int | None = Query(default=None),
    control_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[ComplianceGap]:
    stmt = select(ComplianceGap)
    if gap_status is not None:
        stmt = stmt.where(ComplianceGap.status == gap_status)
    if gap_type is not None:
        stmt = stmt.where(ComplianceGap.gap_type == gap_type)
    if risk_level is not None:
        stmt = stmt.where(ComplianceGap.risk_level == risk_level)
    if requirement_id is not None:
        stmt = stmt.where(ComplianceGap.requirement_id == requirement_id)
    if control_id is not None:
        stmt = stmt.where(ComplianceGap.control_id == control_id)
    return list(
        db.scalars(
            stmt.order_by(ComplianceGap.last_seen_at.desc(), ComplianceGap.id.desc())
        ).all()
    )


@router.get("/{gap_id}", response_model=ComplianceGapResponse)
def get_compliance_gap(gap_id: int, db: Session = Depends(get_db)) -> ComplianceGap:
    gap = db.get(ComplianceGap, gap_id)
    if gap is None:
        raise HTTPException(status_code=404, detail="Compliance gap not found.")
    return gap


@router.patch("/{gap_id}/status", response_model=ComplianceGapResponse)
def update_compliance_gap_status(
    gap_id: int,
    payload: GapStatusUpdateRequest,
    db: Session = Depends(get_db),
) -> ComplianceGap:
    gap = db.get(ComplianceGap, gap_id)
    if gap is None:
        raise HTTPException(status_code=404, detail="Compliance gap not found.")
    return update_gap_status(
        db,
        gap,
        new_status=payload.status,
        status_note=payload.status_note,
    )
