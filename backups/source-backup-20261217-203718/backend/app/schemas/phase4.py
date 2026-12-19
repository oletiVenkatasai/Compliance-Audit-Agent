"""Pydantic request and response schemas for Phase 4 gap detection and compliance chat."""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.models.gap_memory import GapRiskLevel, GapStatus, GapType


class ComplianceGapResponse(BaseModel):
    id: int
    gap_key: str
    gap_title: str
    gap_type: GapType
    risk_level: GapRiskLevel
    description: str
    evidence_summary: str
    evidence_fingerprint: str
    hindsight_context: Optional[str]
    requirement_id: Optional[int]
    control_id: Optional[int]
    finding_id: Optional[int]
    status: GapStatus
    status_note: Optional[str]
    is_demo_data: bool
    detected_at: datetime
    last_seen_at: datetime
    resolved_at: Optional[datetime]
    dismissed_at: Optional[datetime]

    model_config = {"from_attributes": True}


class GapScanRequest(BaseModel):
    enrich_with_hindsight: bool = True


class GapScanResponse(BaseModel):
    scanned_candidates: int
    created: int
    updated: int
    reopened: int
    preserved_closed: int
    total_open: int
    gaps: list[ComplianceGapResponse]


class GapStatusUpdateRequest(BaseModel):
    status: GapStatus
    status_note: Optional[str] = None


class EvidenceCitation(BaseModel):
    source_type: str
    record_id: int
    identifier: str
    document_id: Optional[int] = None
    page_number: Optional[int] = None
    excerpt: Optional[str] = None


class EvidenceUncertaintyItem(BaseModel):
    category: str = Field(description="MISSING, CONFLICTING, or UNCERTAIN")
    detail: str
    source_ref: str


class ComplianceChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    include_hindsight: bool = True


class ComplianceChatResponse(BaseModel):
    question: str
    answer: str
    grounded: bool
    used_llm: bool
    citations: list[EvidenceCitation]
    missing_conflicting_uncertain: list[EvidenceUncertaintyItem]
    historical_memory_context: list[dict[str, Any]]
