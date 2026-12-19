"""ORM models for audit reports and human-validated audit findings."""

from datetime import date, datetime, timezone
from enum import Enum as PyEnum
from typing import List, Optional

from sqlalchemy import Boolean, Date, DateTime, Enum, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class AuditProcessingStatus(str, PyEnum):
    UPLOADED = "UPLOADED"
    EXTRACTING = "EXTRACTING"
    EXTRACTED = "EXTRACTED"
    VALIDATED = "VALIDATED"
    FAILED = "FAILED"


class FindingSeverity(str, PyEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    OBSERVATION = "OBSERVATION"


class FindingReviewStatus(str, PyEnum):
    PENDING_REVIEW = "PENDING_REVIEW"
    VALIDATED = "VALIDATED"
    REJECTED = "REJECTED"


class FindingLifecycleStatus(str, PyEnum):
    OPEN = "OPEN"
    IN_REMEDIATION = "IN_REMEDIATION"
    CLOSED = "CLOSED"
    ACCEPTED_RISK = "ACCEPTED_RISK"


class AuditReport(Base):
    """Represents an uploaded internal or external audit report."""

    __tablename__ = "audit_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    auditor_name: Mapped[str] = mapped_column(String(150), nullable=False)
    audit_period_start: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    audit_period_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    audit_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    framework_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("regulatory_frameworks.id", ondelete="SET NULL"), nullable=True
    )
    document_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("documents.id", ondelete="SET NULL"), nullable=True
    )
    processing_status: Mapped[AuditProcessingStatus] = mapped_column(
        Enum(AuditProcessingStatus, native_enum=False, length=20),
        nullable=False,
        default=AuditProcessingStatus.UPLOADED,
    )
    hindsight_synced: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_demo_data: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    findings: Mapped[List["AuditFinding"]] = relationship(
        back_populates="audit_report", cascade="all, delete-orphan"
    )


class AuditFinding(Base):
    """Individual audit finding; AI-extracted findings start in PENDING_REVIEW."""

    __tablename__ = "audit_findings"
    __table_args__ = (
        UniqueConstraint(
            "audit_report_id",
            "finding_code",
            name="uq_audit_finding_report_code",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    audit_report_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("audit_reports.id", ondelete="CASCADE"), nullable=False, index=True
    )
    requirement_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("regulatory_requirements.id", ondelete="SET NULL"), nullable=True
    )
    control_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("controls.id", ondelete="SET NULL"), nullable=True
    )
    finding_code: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[FindingSeverity] = mapped_column(
        Enum(FindingSeverity, native_enum=False, length=20), nullable=False
    )
    source_page: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    source_excerpt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    extracted_by_ai: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    review_status: Mapped[FindingReviewStatus] = mapped_column(
        Enum(FindingReviewStatus, native_enum=False, length=20),
        nullable=False,
        default=FindingReviewStatus.PENDING_REVIEW,
        index=True,
    )
    validated_by: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    validated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    status: Mapped[FindingLifecycleStatus] = mapped_column(
        Enum(FindingLifecycleStatus, native_enum=False, length=20),
        nullable=False,
        default=FindingLifecycleStatus.OPEN,
    )
    is_demo_data: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    audit_report: Mapped["AuditReport"] = relationship(back_populates="findings")
