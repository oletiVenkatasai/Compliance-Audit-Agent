"""ORM models for security controls, requirement mappings, and control testing history."""

from datetime import date, datetime, timezone
from enum import Enum as PyEnum
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Table,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.regulation import RegulatoryRequirement


class ControlStatus(str, PyEnum):
    ACTIVE = "ACTIVE"
    DEPRECATED = "DEPRECATED"
    DRAFT = "DRAFT"


class ControlTestResult(str, PyEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    PARTIAL = "PARTIAL"
    NOT_TESTED = "NOT_TESTED"


control_requirement_mappings = Table(
    "control_requirement_mappings",
    Base.metadata,
    Column(
        "control_id",
        Integer,
        ForeignKey("controls.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "requirement_id",
        Integer,
        ForeignKey("regulatory_requirements.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class Control(Base):
    """Organizational security or operational compliance control."""

    __tablename__ = "controls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    control_code: Mapped[str] = mapped_column(String(50), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    owner: Mapped[str] = mapped_column(String(120), nullable=False)
    test_frequency_days: Mapped[int] = mapped_column(Integer, nullable=False, default=90)
    status: Mapped[ControlStatus] = mapped_column(
        Enum(ControlStatus, native_enum=False, length=20),
        nullable=False,
        default=ControlStatus.ACTIVE,
    )
    is_demo_data: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    requirements: Mapped[List["RegulatoryRequirement"]] = relationship(
        secondary=control_requirement_mappings, back_populates="controls"
    )
    tests: Mapped[List["ControlTest"]] = relationship(
        back_populates="control", cascade="all, delete-orphan", order_by="ControlTest.test_date.desc()"
    )


class ControlTest(Base):
    """Historical record of testing a compliance control with evidence linkage."""

    __tablename__ = "control_tests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    control_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("controls.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tested_by: Mapped[str] = mapped_column(String(120), nullable=False)
    test_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    result: Mapped[ControlTestResult] = mapped_column(
        Enum(ControlTestResult, native_enum=False, length=20), nullable=False
    )
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    evidence_document_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("documents.id", ondelete="SET NULL"), nullable=True
    )
    next_due_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    is_demo_data: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    control: Mapped["Control"] = relationship(back_populates="tests")
