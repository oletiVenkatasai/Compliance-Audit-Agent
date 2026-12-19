"""ORM models for proactive compliance gaps and Hindsight memory audit logs."""

from datetime import datetime, timezone
from enum import Enum as PyEnum
from typing import Optional

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class GapType(str, PyEnum):
    RECURRING_FINDING = "RECURRING_FINDING"
    OVERDUE_REMEDIATION = "OVERDUE_REMEDIATION"
    STALE_CONTROL_TEST = "STALE_CONTROL_TEST"
    POLICY_DRIFT = "POLICY_DRIFT"
    UNMAPPED_REQUIREMENT = "UNMAPPED_REQUIREMENT"


class GapRiskLevel(str, PyEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class GapStatus(str, PyEnum):
    OPEN = "OPEN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    RESOLVED = "RESOLVED"
    DISMISSED = "DISMISSED"


class ComplianceGap(Base):
    """Proactively identified compliance risk grounded in MySQL evidence and Hindsight memory."""

    __tablename__ = "compliance_gaps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    gap_key: Mapped[str] = mapped_column(String(180), nullable=False, index=True)
    gap_title: Mapped[str] = mapped_column(String(255), nullable=False)
    gap_type: Mapped[GapType] = mapped_column(
        Enum(GapType, native_enum=False, length=32), nullable=False
    )
    risk_level: Mapped[GapRiskLevel] = mapped_column(
        Enum(GapRiskLevel, native_enum=False, length=20), nullable=False
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_summary: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    hindsight_context: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    requirement_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("regulatory_requirements.id", ondelete="SET NULL"), nullable=True
    )
    control_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("controls.id", ondelete="SET NULL"), nullable=True
    )
    finding_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("audit_findings.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[GapStatus] = mapped_column(
        Enum(GapStatus, native_enum=False, length=20),
        nullable=False,
        default=GapStatus.OPEN,
    )
    status_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_demo_data: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    dismissed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class MemorySyncStatus(str, PyEnum):
    PENDING = "PENDING"
    SYNCED = "SYNCED"
    FAILED = "FAILED"


class HindsightMemoryLog(Base):
    """Audit trail and persistent outbox of compliance events synced to Hindsight Cloud."""

    __tablename__ = "hindsight_memory_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bank_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    event_key: Mapped[str] = mapped_column(String(160), nullable=False, unique=True, index=False)
    document_id: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    operation_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    sync_status: Mapped[MemorySyncStatus] = mapped_column(
        Enum(MemorySyncStatus, native_enum=False, length=20),
        nullable=False,
        default=MemorySyncStatus.PENDING,
        index=True,
    )
    event_summary: Mapped[str] = mapped_column(Text, nullable=False)
    payload_context: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    payload_metadata: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    payload_tags: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_attempt_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    next_retry_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_demo_data: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    retained_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
