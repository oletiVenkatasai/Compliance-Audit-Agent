"""Policy management, version comparison, and human approval endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.document import Document
from app.models.document_page import DocumentPage
from app.models.policy import Policy, PolicyVersion, PolicyVersionStatus
from app.schemas.phase3 import (
    PolicyApprovalResponse,
    PolicyCreate,
    PolicyResponse,
    PolicyVersionApproveRequest,
    PolicyVersionComparisonResponse,
    PolicyVersionCreate,
    PolicyVersionResponse,
)
from app.services.memory_sync_service import retain_compliance_event
from app.services.policy_service import approve_policy_version, compute_policy_diff

router = APIRouter(prefix="/policies", tags=["Policies"])


@router.post("", response_model=PolicyResponse, status_code=status.HTTP_201_CREATED)
def create_policy(payload: PolicyCreate, db: Session = Depends(get_db)) -> Policy:
    existing = db.scalar(select(Policy).where(Policy.policy_code == payload.policy_code))
    if existing is not None:
        raise HTTPException(status_code=409, detail="Policy code already exists.")

    policy = Policy(**payload.model_dump())
    db.add(policy)
    db.commit()
    db.refresh(policy)
    return policy


@router.get("", response_model=list[PolicyResponse])
def list_policies(db: Session = Depends(get_db)) -> list[Policy]:
    return list(db.scalars(select(Policy).order_by(Policy.policy_code)).all())


@router.get("/{policy_id}", response_model=PolicyResponse)
def get_policy(policy_id: int, db: Session = Depends(get_db)) -> Policy:
    policy = db.get(Policy, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found.")
    return policy


@router.post(
    "/{policy_id}/versions",
    response_model=PolicyVersionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_policy_version(
    policy_id: int,
    payload: PolicyVersionCreate,
    db: Session = Depends(get_db),
) -> PolicyVersion:
    policy = db.get(Policy, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found.")

    existing = db.scalar(
        select(PolicyVersion).where(
            PolicyVersion.policy_id == policy_id,
            PolicyVersion.version_number == payload.version_number,
        )
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail="Policy version number already exists.")

    extracted_text = (payload.extracted_text or "").strip()
    if payload.document_id is not None:
        document = db.get(Document, payload.document_id)
        if document is None:
            raise HTTPException(status_code=400, detail="Document not found.")
        if not extracted_text:
            pages = list(
                db.scalars(
                    select(DocumentPage)
                    .where(DocumentPage.document_id == payload.document_id)
                    .order_by(DocumentPage.page_number)
                ).all()
            )
            extracted_text = "\n\n".join(
                f"[Page {page.page_number}]\n{page.extracted_text}" for page in pages
            ).strip()

    if not extracted_text:
        raise HTTPException(
            status_code=400,
            detail="Provide extracted_text or a document_id with extracted pages.",
        )

    previous = db.scalar(
        select(PolicyVersion)
        .where(PolicyVersion.policy_id == policy_id)
        .order_by(PolicyVersion.created_at.desc(), PolicyVersion.id.desc())
    )
    diff_summary = None
    if previous is not None:
        diff_result = compute_policy_diff(
            previous.extracted_text,
            extracted_text,
            from_label=previous.version_number,
            to_label=payload.version_number,
        )
        diff_summary = diff_result["diff_summary"]

    version = PolicyVersion(
        policy_id=policy_id,
        version_number=payload.version_number,
        document_id=payload.document_id,
        extracted_text=extracted_text,
        diff_summary=diff_summary,
        effective_date=payload.effective_date,
        review_status=PolicyVersionStatus.PENDING_REVIEW,
        is_demo_data=payload.is_demo_data,
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    return version


@router.get("/{policy_id}/versions", response_model=list[PolicyVersionResponse])
def list_policy_versions(policy_id: int, db: Session = Depends(get_db)) -> list[PolicyVersion]:
    if db.get(Policy, policy_id) is None:
        raise HTTPException(status_code=404, detail="Policy not found.")
    return list(
        db.scalars(
            select(PolicyVersion)
            .where(PolicyVersion.policy_id == policy_id)
            .order_by(PolicyVersion.created_at.desc(), PolicyVersion.id.desc())
        ).all()
    )


@router.get("/{policy_id}/compare", response_model=PolicyVersionComparisonResponse)
def compare_policy_versions(
    policy_id: int,
    from_version_id: int | None = Query(default=None),
    to_version_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
) -> PolicyVersionComparisonResponse:
    policy = db.get(Policy, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found.")

    versions = list(
        db.scalars(
            select(PolicyVersion)
            .where(PolicyVersion.policy_id == policy_id)
            .order_by(PolicyVersion.created_at.asc(), PolicyVersion.id.asc())
        ).all()
    )
    if len(versions) < 2 and (from_version_id is None or to_version_id is None):
        raise HTTPException(
            status_code=400,
            detail="At least two policy versions are required for comparison.",
        )

    if from_version_id is None:
        from_ver = versions[-2]
    else:
        from_ver = db.get(PolicyVersion, from_version_id)
        if from_ver is None or from_ver.policy_id != policy_id:
            raise HTTPException(status_code=404, detail="Source policy version not found.")

    if to_version_id is None:
        to_ver = versions[-1]
    else:
        to_ver = db.get(PolicyVersion, to_version_id)
        if to_ver is None or to_ver.policy_id != policy_id:
            raise HTTPException(status_code=404, detail="Target policy version not found.")

    diff_data = compute_policy_diff(
        from_ver.extracted_text,
        to_ver.extracted_text,
        from_label=from_ver.version_number,
        to_label=to_ver.version_number,
    )
    return PolicyVersionComparisonResponse(
        policy_id=policy.id,
        policy_code=policy.policy_code,
        from_version_id=from_ver.id,
        from_version_number=from_ver.version_number,
        to_version_id=to_ver.id,
        to_version_number=to_ver.version_number,
        **diff_data,
    )


@router.post(
    "/{policy_id}/versions/{version_id}/approve",
    response_model=PolicyApprovalResponse,
)
def approve_policy_version_endpoint(
    policy_id: int,
    version_id: int,
    payload: PolicyVersionApproveRequest,
    db: Session = Depends(get_db),
) -> PolicyApprovalResponse:
    policy = db.get(Policy, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found.")
    version = db.get(PolicyVersion, version_id)
    if version is None or version.policy_id != policy_id:
        raise HTTPException(status_code=404, detail="Policy version not found.")

    try:
        approve_policy_version(
            db,
            policy,
            version,
            approved_by=payload.approved_by,
            effective_date=payload.effective_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    db.commit()
    db.refresh(policy)
    db.refresh(version)

    summary_parts = [
        f"Policy {policy.policy_code} ({policy.title}) version {version.version_number} "
        f"approved by {payload.approved_by.strip()}."
    ]
    if version.effective_date:
        summary_parts.append(f"Effective date: {version.effective_date.isoformat()}.")
    if version.diff_summary:
        summary_parts.append(f"Change summary: {version.diff_summary}")
    if payload.approval_notes:
        summary_parts.append(f"Approval notes: {payload.approval_notes.strip()}")

    memory_log = retain_compliance_event(
        db,
        entity_type="policy_version",
        entity_id=version.id,
        action="approved",
        content=" ".join(summary_parts),
        context=f"policy_approval:{policy.policy_code}:{version.version_number}",
        metadata={
            "policy_code": policy.policy_code,
            "version_number": version.version_number,
            "approved_by": payload.approved_by.strip(),
        },
        tags=["policy_approval", policy.policy_code],
        is_demo_data=policy.is_demo_data or version.is_demo_data,
    )

    return PolicyApprovalResponse(
        policy=policy,
        approved_version=version,
        memory_sync_status=memory_log.sync_status,
    )
