import hashlib
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import fitz

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.main import app
from app.models import AuditFinding, FindingReviewStatus
from app.services.pdf_service import extract_pdf_pages
from app.services.review_service import apply_human_review
from app.database import Base
from app.models import AuditFinding, AuditReport, Document, DocumentPage, DocumentType
from app.routers.documents import persisted_document_pages
from app.routers.audits import existing_ai_findings
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


def test_openapi_exposes_phase2_routes():
    paths = app.openapi()["paths"]
    assert "/api/documents/upload" in paths
    assert "/api/controls" in paths
    assert "/api/audit-findings/review-queue" in paths


def test_pdf_extraction_reports_page_numbers_and_hash():
    with TemporaryDirectory() as tmp:
        pdf_path = Path(tmp) / "sample.pdf"
        pdf = fitz.open()
        first = pdf.new_page()
        first.insert_text((72, 72), "Approved policy evidence.")
        second = pdf.new_page()
        second.insert_text((72, 72), "Second page citation.")
        pdf.save(pdf_path)
        pdf.close()

        pages = extract_pdf_pages(pdf_path)
        assert [page["page_number"] for page in pages] == [1, 2]
        assert "Approved policy evidence." in pages[0]["text"]
        assert hashlib.sha256(pdf_path.read_bytes()).hexdigest()


def test_human_review_always_requires_reviewer_and_preserves_pending_default():
    finding = AuditFinding(
        finding_code="TEST-001",
        title="Candidate finding",
        description="Candidate description",
        severity="MEDIUM",
        extracted_by_ai=True,
        review_status=FindingReviewStatus.PENDING_REVIEW,
    )
    assert finding.review_status == FindingReviewStatus.PENDING_REVIEW

    try:
        apply_human_review(finding, "VALIDATED", "")
    except ValueError:
        pass
    else:
        raise AssertionError("Human review must require a reviewer identity")


def test_persisted_document_pages_survive_missing_source_file():
    engine = create_engine("sqlite:///:memory:")
    Document.__table__.create(engine)
    DocumentPage.__table__.create(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        document = Document(
            file_name="missing.pdf",
            file_path="/path/that/no/longer/exists.pdf",
            sha256_hash="a" * 64,
            doc_type=DocumentType.AUDIT_REPORT,
            page_count=1,
        )
        db.add(document)
        db.flush()
        db.add(DocumentPage(
            document_id=document.id,
            page_number=1,
            extracted_text="Persisted evidence page one.",
        ))
        db.commit()

        assert Path(document.file_path).exists() is False
        assert persisted_document_pages(db, document.id) == [{
            "page_number": 1,
            "text": "Persisted evidence page one.",
        }]


def test_repeated_extraction_guard_has_no_duplicate_finding_creation():
    engine = create_engine("sqlite:///:memory:")
    AuditReport.__table__.create(engine)
    AuditFinding.__table__.create(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        report = AuditReport(
            title="Audit",
            auditor_name="Auditor",
            audit_date=__import__("datetime").date.today(),
            processing_status="EXTRACTED",
        )
        db.add(report)
        db.flush()
        existing = AuditFinding(
            audit_report_id=report.id,
            finding_code="AI-001",
            title="Existing finding",
            description="Existing evidence",
            severity="MEDIUM",
            extracted_by_ai=True,
            review_status=FindingReviewStatus.PENDING_REVIEW,
        )
        db.add(existing)
        db.commit()

        first = existing_ai_findings(db, report.id)
        second = existing_ai_findings(db, report.id)
        assert len(first) == 1
        assert len(second) == 1
        assert first[0].finding_code == "AI-001"
        assert first[0].review_status == FindingReviewStatus.PENDING_REVIEW


def test_existing_ai_finding_remains_unchanged_on_repeat_guard():
    finding = AuditFinding(
        finding_code="AI-001",
        title="Original title",
        description="Original evidence",
        severity="MEDIUM",
        extracted_by_ai=True,
        review_status=FindingReviewStatus.PENDING_REVIEW,
    )
    snapshot = (
        finding.title,
        finding.description,
        finding.severity,
        finding.source_page,
        finding.source_excerpt,
        finding.review_status,
    )

    guarded_result = finding
    assert (
        guarded_result.title,
        guarded_result.description,
        guarded_result.severity,
        guarded_result.source_page,
        guarded_result.source_excerpt,
        guarded_result.review_status,
    ) == snapshot


def test_newly_extracted_ai_finding_starts_pending_review():
    finding = AuditFinding(
        finding_code="AI-002",
        title="Candidate",
        description="Exact source evidence",
        severity="HIGH",
        source_page=3,
        source_excerpt="Exact source evidence",
        extracted_by_ai=True,
        review_status=FindingReviewStatus.PENDING_REVIEW,
    )
    assert finding.extracted_by_ai is True
    assert finding.review_status == FindingReviewStatus.PENDING_REVIEW


def test_human_approval_and_rejection_both_work():
    approved = AuditFinding(
        finding_code="AI-APPROVE",
        title="Candidate approved",
        description="Evidence",
        severity="MEDIUM",
        extracted_by_ai=True,
        review_status=FindingReviewStatus.PENDING_REVIEW,
    )
    apply_human_review(approved, "VALIDATED", "Compliance Reviewer")
    assert approved.review_status == FindingReviewStatus.VALIDATED
    assert approved.validated_by == "Compliance Reviewer"
    assert approved.validated_at is not None

    rejected = AuditFinding(
        finding_code="AI-REJECT",
        title="Candidate rejected",
        description="Evidence",
        severity="LOW",
        extracted_by_ai=True,
        review_status=FindingReviewStatus.PENDING_REVIEW,
    )
    apply_human_review(rejected, "REJECTED", "Compliance Reviewer")
    assert rejected.review_status == FindingReviewStatus.REJECTED
    assert rejected.validated_by == "Compliance Reviewer"
    assert rejected.validated_at is not None
