"""Compliance framework and regulatory requirement CRUD endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.document import Document
from app.models.regulation import RegulatoryFramework, RegulatoryRequirement
from app.schemas.compliance import (
    FrameworkCreate,
    FrameworkResponse,
    RequirementCreate,
    RequirementResponse,
)

router = APIRouter(tags=["Regulations"])


@router.post("/frameworks", response_model=FrameworkResponse, status_code=status.HTTP_201_CREATED)
def create_framework(payload: FrameworkCreate, db: Session = Depends(get_db)):
    existing = db.scalar(select(RegulatoryFramework).where(RegulatoryFramework.code == payload.code))
    if existing is not None:
        raise HTTPException(status_code=409, detail="Framework code already exists.")
    if payload.source_document_id is not None and db.get(Document, payload.source_document_id) is None:
        raise HTTPException(status_code=400, detail="Source document not found.")

    framework = RegulatoryFramework(**payload.model_dump())
    db.add(framework)
    db.commit()
    db.refresh(framework)
    return framework


@router.get("/frameworks", response_model=list[FrameworkResponse])
def list_frameworks(db: Session = Depends(get_db)):
    return list(db.scalars(select(RegulatoryFramework).order_by(RegulatoryFramework.code)).all())


@router.get("/frameworks/{framework_id}", response_model=FrameworkResponse)
def get_framework(framework_id: int, db: Session = Depends(get_db)):
    framework = db.get(RegulatoryFramework, framework_id)
    if framework is None:
        raise HTTPException(status_code=404, detail="Framework not found.")
    return framework


@router.post(
    "/frameworks/{framework_id}/requirements",
    response_model=RequirementResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_requirement(
    framework_id: int,
    payload: RequirementCreate,
    db: Session = Depends(get_db),
):
    if db.get(RegulatoryFramework, framework_id) is None:
        raise HTTPException(status_code=404, detail="Framework not found.")
    existing = db.scalar(
        select(RegulatoryRequirement).where(
            RegulatoryRequirement.framework_id == framework_id,
            RegulatoryRequirement.clause_code == payload.clause_code,
        )
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail="Requirement clause code already exists.")

    requirement = RegulatoryRequirement(framework_id=framework_id, **payload.model_dump())
    db.add(requirement)
    db.commit()
    db.refresh(requirement)
    return requirement


@router.get("/frameworks/{framework_id}/requirements", response_model=list[RequirementResponse])
def list_requirements(framework_id: int, db: Session = Depends(get_db)):
    if db.get(RegulatoryFramework, framework_id) is None:
        raise HTTPException(status_code=404, detail="Framework not found.")
    return list(
        db.scalars(
            select(RegulatoryRequirement)
            .where(RegulatoryRequirement.framework_id == framework_id)
            .order_by(RegulatoryRequirement.clause_code)
        ).all()
    )
