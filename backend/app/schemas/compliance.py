"""Pydantic request and response schemas for Phase 2 compliance APIs."""

from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field

from app.models.audit import FindingLifecycleStatus, FindingReviewStatus, FindingSeverity
from app.models.control import ControlStatus, ControlTestResult
from app.models.document import DocumentType


class DocumentResponse(BaseModel):
    id: int
    file_name: str
    sha256_hash: str
    doc_type: DocumentType
    page_count: int
    is_demo_data: bool
    uploaded_at: datetime

    model_config = {"from_attributes": True}


class PageText(BaseModel):
    page_number: int
    text: str


class DocumentUploadResponse(BaseModel):
    document: DocumentResponse
    pages: list[PageText]


class ControlCreate(BaseModel):
    control_code: str = Field(min_length=1, max_length=50)
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1)
    owner: str = Field(min_length=1, max_length=120)
    test_frequency_days: int = Field(default=90, ge=1)
    status: ControlStatus = ControlStatus.ACTIVE
    requirement_ids: list[int] = Field(default_factory=list)
    is_demo_data: bool = False


class ControlResponse(BaseModel):
    id: int
    control_code: str
    name: str
    description: str
    owner: str
    test_frequency_days: int
    status: ControlStatus
    is_demo_data: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class ControlTestCreate(BaseModel):
    tested_by: str = Field(min_length=1, max_length=120)
    test_date: date
    result: ControlTestResult
    notes: Optional[str] = None
    evidence_document_id: Optional[int] = None
    next_due_date: Optional[date] = None
    is_demo_data: bool = False


class ControlTestResponse(BaseModel):
    id: int
    control_id: int
    tested_by: str
    test_date: date
    result: ControlTestResult
    notes: Optional[str]
    evidence_document_id: Optional[int]
    next_due_date: Optional[date]
    is_demo_data: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class AuditReportCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    auditor_name: str = Field(min_length=1, max_length=150)
    audit_period_start: Optional[date] = None
    audit_period_end: Optional[date] = None
    audit_date: date
    framework_id: Optional[int] = None
    document_id: Optional[int] = None
    is_demo_data: bool = False


class AuditReportResponse(BaseModel):
    id: int
    title: str
    auditor_name: str
    audit_period_start: Optional[date]
    audit_period_end: Optional[date]
    audit_date: date
    framework_id: Optional[int]
    document_id: Optional[int]
    processing_status: str
    hindsight_synced: bool
    is_demo_data: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class FindingCreate(BaseModel):
    requirement_id: Optional[int] = None
    control_id: Optional[int] = None
    finding_code: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1)
    severity: FindingSeverity
    source_page: Optional[int] = Field(default=None, ge=1)
    source_excerpt: Optional[str] = None
    extracted_by_ai: bool = False
    is_demo_data: bool = False


class FindingResponse(BaseModel):
    id: int
    audit_report_id: int
    requirement_id: Optional[int]
    control_id: Optional[int]
    finding_code: str
    title: str
    description: str
    severity: FindingSeverity
    source_page: Optional[int]
    source_excerpt: Optional[str]
    extracted_by_ai: bool
    review_status: FindingReviewStatus
    validated_by: Optional[str]
    validated_at: Optional[datetime]
    status: FindingLifecycleStatus
    is_demo_data: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class FindingDecision(BaseModel):
    decision: FindingReviewStatus = Field(description="VALIDATED or REJECTED")
    validated_by: str = Field(min_length=1, max_length=120)


class FrameworkCreate(BaseModel):
    code: str = Field(min_length=1, max_length=50)
    name: str = Field(min_length=1, max_length=255)
    version: str = Field(default="1.0", max_length=50)
    description: Optional[str] = None
    source_document_id: Optional[int] = None
    is_demo_data: bool = False


class FrameworkResponse(BaseModel):
    id: int
    code: str
    name: str
    version: str
    description: Optional[str]
    source_document_id: Optional[int]
    is_demo_data: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class RequirementCreate(BaseModel):
    clause_code: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=255)
    requirement_text: str = Field(min_length=1)
    source_citation: str = Field(min_length=1, max_length=255)
    category: Optional[str] = Field(default=None, max_length=100)
    is_active: bool = True
    is_demo_data: bool = False


class RequirementResponse(BaseModel):
    id: int
    framework_id: int
    clause_code: str
    title: str
    requirement_text: str
    source_citation: str
    category: Optional[str]
    is_active: bool
    is_demo_data: bool
    created_at: datetime

    model_config = {"from_attributes": True}
