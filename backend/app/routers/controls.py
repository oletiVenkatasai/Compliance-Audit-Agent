"""Control and control-test management endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.control import Control, ControlTest
from app.models.regulation import RegulatoryRequirement
from app.schemas.compliance import (
    ControlCreate,
    ControlResponse,
    ControlTestCreate,
    ControlTestResponse,
)
from app.services.memory_sync_service import retain_compliance_event

router = APIRouter(prefix="/controls", tags=["Controls"])


@router.post("", response_model=ControlResponse, status_code=status.HTTP_201_CREATED)
def create_control(payload: ControlCreate, db: Session = Depends(get_db)) -> Control:
    existing = db.scalar(select(Control).where(Control.control_code == payload.control_code))
    if existing is not None:
        raise HTTPException(status_code=409, detail="Control code already exists.")

    requirements = db.scalars(
        select(RegulatoryRequirement).where(RegulatoryRequirement.id.in_(payload.requirement_ids))
    ).all() if payload.requirement_ids else []
    found_ids = {requirement.id for requirement in requirements}
    missing_ids = set(payload.requirement_ids) - found_ids
    if missing_ids:
        raise HTTPException(status_code=400, detail=f"Unknown requirement IDs: {sorted(missing_ids)}")

    control = Control(
        control_code=payload.control_code,
        name=payload.name,
        description=payload.description,
        owner=payload.owner,
        test_frequency_days=payload.test_frequency_days,
        status=payload.status,
        is_demo_data=payload.is_demo_data,
        requirements=requirements,
    )
    db.add(control)
    db.commit()
    db.refresh(control)
    return control


@router.get("", response_model=list[ControlResponse])
def list_controls(db: Session = Depends(get_db)) -> list[Control]:
    return list(db.scalars(select(Control).order_by(Control.control_code)).all())


@router.get("/{control_id}", response_model=ControlResponse)
def get_control(control_id: int, db: Session = Depends(get_db)) -> Control:
    control = db.get(Control, control_id)
    if control is None:
        raise HTTPException(status_code=404, detail="Control not found.")
    return control


@router.post("/{control_id}/tests", response_model=ControlTestResponse, status_code=status.HTTP_201_CREATED)
def create_control_test(
    control_id: int,
    payload: ControlTestCreate,
    db: Session = Depends(get_db),
) -> ControlTest:
    control = db.get(Control, control_id)
    if control is None:
        raise HTTPException(status_code=404, detail="Control not found.")
    if payload.evidence_document_id is not None:
        from app.models.document import Document
        if db.get(Document, payload.evidence_document_id) is None:
            raise HTTPException(status_code=400, detail="Evidence document not found.")

    test = ControlTest(control_id=control_id, **payload.model_dump())
    db.add(test)
    db.commit()
    db.refresh(test)

    notes_text = f" Notes: {test.notes.strip()}" if test.notes else ""
    content = (
        f"Control test for {control.control_code} ({control.name}) on {test.test_date.isoformat()} "
        f"recorded result {test.result.value} by {test.tested_by}.{notes_text}"
    )
    retain_compliance_event(
        db,
        entity_type="control_test",
        entity_id=test.id,
        action="recorded",
        content=content,
        context=f"control_test:{control.control_code}",
        metadata={
            "control_code": control.control_code,
            "result": test.result.value,
            "tested_by": test.tested_by,
            "test_date": test.test_date.isoformat(),
        },
        tags=["control_test", control.control_code, test.result.value],
        is_demo_data=test.is_demo_data,
    )
    db.refresh(test)
    return test


@router.get("/{control_id}/tests", response_model=list[ControlTestResponse])
def list_control_tests(control_id: int, db: Session = Depends(get_db)) -> list[ControlTest]:
    if db.get(Control, control_id) is None:
        raise HTTPException(status_code=404, detail="Control not found.")
    return list(
        db.scalars(
            select(ControlTest)
            .where(ControlTest.control_id == control_id)
            .order_by(ControlTest.test_date.desc())
        ).all()
    )
