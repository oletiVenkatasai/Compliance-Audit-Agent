"""ORM models for organizational policies and versioned change history."""

from datetime import date, datetime, timezone
from enum import Enum as PyEnum
from typing import List, Optional

from sqlalchemy import Boolean, Date, DateTime, Enum, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class PolicyVersionStatus(str, PyEnum):
    PENDING_REVIEW = "PENDING_REVIEW"
    APPROVED = "APPROVED"
    SUPERSEDED = "SUPERSEDED"


class Policy(Base):
    """Master policy record pointing to the currently active approved version."""

    __tablename__ = "policies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    policy_code: Mapped[str] = mapped_column(String(50), nullable=False, unique=True, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    owner: Mapped[str] = mapped_column(String(120), nullable=False)
    current_version_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey(
            "policy_versions.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_policies_current_version",
        ),
        nullable=True,
    )
    is_demo_data: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    versions: Mapped[List["PolicyVersion"]] = relationship(
        back_populates="policy",
        foreign_keys="PolicyVersion.policy_id",
        cascade="all, delete-orphan",
    )


class PolicyVersion(Base):
    """Versioned snapshot of policy text, PDF link, and diff summary."""

    __tablename__ = "policy_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    policy_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("policies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[str] = mapped_column(String(32), nullable=False)
    document_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("documents.id", ondelete="SET NULL"), nullable=True
    )
    extracted_text: Mapped[str] = mapped_column(LONGTEXT, nullable=False)
    diff_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    effective_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    review_status: Mapped[PolicyVersionStatus] = mapped_column(
        Enum(PolicyVersionStatus, native_enum=False, length=20),
        nullable=False,
        default=PolicyVersionStatus.PENDING_REVIEW,
    )
    is_demo_data: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    policy: Mapped["Policy"] = relationship(
        back_populates="versions", foreign_keys=[policy_id]
    )
