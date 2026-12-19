"""ORM model for uploaded PDFs and official evidence artifacts."""

from datetime import datetime, timezone
from enum import Enum as PyEnum

from sqlalchemy import DateTime, Enum, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class DocumentType(str, PyEnum):
    AUDIT_REPORT = "AUDIT_REPORT"
    POLICY = "POLICY"
    REGULATION = "REGULATION"
    TEST_EVIDENCE = "TEST_EVIDENCE"


class Document(Base):
    """Stores metadata and SHA-256 checksums for uploaded evidence documents."""

    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    doc_type: Mapped[DocumentType] = mapped_column(
        Enum(DocumentType, native_enum=False, length=32), nullable=False
    )
    page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_demo_data: Mapped[bool] = mapped_column(nullable=False, default=False)
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
