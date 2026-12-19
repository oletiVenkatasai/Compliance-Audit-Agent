"""Grounded AI compliance chat endpoint backed by MySQL and DocumentPage evidence."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.phase4 import ComplianceChatRequest, ComplianceChatResponse
from app.services.compliance_chat_service import answer_compliance_question

router = APIRouter(prefix="/chat", tags=["Compliance Chat"])


@router.post("/compliance", response_model=ComplianceChatResponse)
def compliance_chat(
    payload: ComplianceChatRequest,
    db: Session = Depends(get_db),
) -> ComplianceChatResponse:
    """Answer compliance questions grounded in MySQL records and PDF DocumentPage citations."""
    result = answer_compliance_question(
        db,
        question=payload.question,
        include_hindsight=payload.include_hindsight,
    )
    return ComplianceChatResponse(**result)
