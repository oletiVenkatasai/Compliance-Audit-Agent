"""Pydantic request and response schemas for Phase 3 policies, remediations, and memory APIs."""

from datetime import date, datetime
from typing import Any, Dict, Optional

from pydantic import BaseModel, Field

from app.models.gap_memory import MemorySyncStatus
from app.models.policy import PolicyVersionStatus
from app.models.remediation import RemediationStatus


class PolicyCreate(BaseModel):
    policy_code: str = Field(min_length=1, max_length=50)
    title: str = Field(min_length=1, max_length=255)
    owner: str = Field(min_length=1, max_length=120)
    is_demo_data: bool = False


class PolicyVersionCreate(BaseModel):
    version_number: str = Field(min_length=1, max_length=32)
    document_id: Optional[int] = None
    extracted_text: Optional[str] = None
    effective_date: Optional[date] = None
    is_demo_data: bool = False


class PolicyVersionResponse(BaseModel):
    id: int
    policy_id: int
    version_number: str
    document_id: Optional[int]
    extracted_text: str
    diff_summary: Optional[str]
    effective_date: Optional[date]
    review_status: PolicyVersionStatus
    is_demo_data: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class PolicyResponse(BaseModel):
    id: int
    policy_code: str
    title: str
    owner: str
    current_version_id: Optional[int]
    is_demo_data: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class PolicyVersionComparisonResponse(BaseModel):
    policy_id: int
    policy_code: str
    from_version_id: int
    from_version_number: str
    to_version_id: int
    to_version_number: str
    added_lines: int
    removed_lines: int
    unchanged: bool
    diff_summary: str
    unified_diff: str


class PolicyVersionApproveRequest(BaseModel):
    approved_by: str = Field(min_length=1, max_length=120)
    effective_date: Optional[date] = None
    approval_notes: Optional[str] = None


class PolicyApprovalResponse(BaseModel):
    policy: PolicyResponse
    approved_version: PolicyVersionResponse
    memory_sync_status: MemorySyncStatus


class RemediationCreate(BaseModel):
    finding_id: int
    title: str = Field(min_length=1, max_length=255)
    action_plan: str = Field(min_length=1)
    assignee: str = Field(min_length=1, max_length=120)
    due_date: Optional[date] = None
    is_demo_data: bool = False


class RemediationUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    action_plan: Optional[str] = Field(default=None, min_length=1)
    assignee: Optional[str] = Field(default=None, min_length=1, max_length=120)
    due_date: Optional[date] = None
    status: Optional[RemediationStatus] = None
    verification_evidence_doc_id: Optional[int] = None


class RemediationCompleteRequest(BaseModel):
    completed_by: str = Field(min_length=1, max_length=120)
    verification_evidence_doc_id: Optional[int] = None
    verified: bool = False
    completion_notes: Optional[str] = None


class RemediationResponse(BaseModel):
    id: int
    finding_id: int
    title: str
    action_plan: str
    assignee: str
    due_date: Optional[date]
    status: RemediationStatus
    verification_evidence_doc_id: Optional[int]
    completed_at: Optional[datetime]
    is_demo_data: bool
    updated_at: datetime

    model_config = {"from_attributes": True}


class RemediationCompleteResponse(BaseModel):
    remediation: RemediationResponse
    already_completed: bool
    memory_sync_status: Optional[MemorySyncStatus] = None


class MemoryRetainRequest(BaseModel):
    entity_type: str = Field(min_length=1, max_length=50)
    entity_id: int = Field(ge=0)
    action: str = Field(default="manual", min_length=1, max_length=50)
    content: str = Field(min_length=1)
    context: Optional[str] = Field(default=None, max_length=255)
    metadata: Optional[Dict[str, str]] = None
    tags: Optional[list[str]] = None
    is_demo_data: bool = False


class MemoryRecallRequest(BaseModel):
    query: str = Field(min_length=1)
    max_tokens: int = Field(default=4096, ge=128, le=32768)
    budget: str = Field(default="mid")
    tags: Optional[list[str]] = None


class MemoryReflectRequest(BaseModel):
    query: str = Field(min_length=1)
    context: Optional[str] = None


class MemoryLogResponse(BaseModel):
    id: int
    bank_id: str
    entity_type: str
    entity_id: int
    event_key: str
    document_id: str
    operation_id: Optional[str]
    sync_status: MemorySyncStatus
    event_summary: str
    payload_context: Optional[str]
    retry_count: int
    last_attempt_at: Optional[datetime]
    next_retry_at: Optional[datetime]
    last_error: Optional[str]
    is_demo_data: bool
    created_at: datetime
    retained_at: Optional[datetime]

    model_config = {"from_attributes": True}


class MemoryRecallResponse(BaseModel):
    bank_id: str
    query: str
    results: list[Dict[str, Any]]


class MemoryReflectResponse(BaseModel):
    bank_id: str
    query: str
    text: str
    based_on: Optional[Any] = None


class MemoryRetryResponse(BaseModel):
    processed: int
    reconciled: int
    synced: int
    failed: int
    skipped: int
