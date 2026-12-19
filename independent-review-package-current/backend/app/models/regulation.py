"""ORM models for regulatory frameworks and traceable regulatory requirements."""

from datetime import datetime, timezone
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.control import Control


class RegulatoryFramework(Base):
    """Represents a regulatory standard or internal compliance framework."""

    __tablename__ = "regulatory_frameworks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(50), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[str] = mapped_column(String(50), nullable=False, default="1.0")
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_document_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("documents.id", ondelete="SET NULL"), nullable=True
    )
    is_demo_data: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    requirements: Mapped[List["RegulatoryRequirement"]] = relationship(
        back_populates="framework", cascade="all, delete-orphan"
    )


class RegulatoryRequirement(Base):
    """Individual requirement/clause traced to an official or user-provided source."""

    __tablename__ = "regulatory_requirements"
    __table_args__ = (
        UniqueConstraint("framework_id", "clause_code", name="uq_framework_clause"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    framework_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("regulatory_frameworks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    clause_code: Mapped[str] = mapped_column(String(100), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    requirement_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_citation: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_demo_data: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    framework: Mapped["RegulatoryFramework"] = relationship(back_populates="requirements")
    controls: Mapped[List["Control"]] = relationship(
        secondary="control_requirement_mappings", back_populates="requirements"
    )
