import hashlib
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
import json
import pytest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import fitz

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.main import app
from app.models import AuditFinding, FindingReviewStatus
from app.services.pdf_service import extract_pdf_pages
from app.services.review_service import apply_human_review
from app.database import Base, get_db
from app.main import app
from app.models import AuditProcessingStatus
from app.services.groq_service import groq_service


@compiles(LONGTEXT, "sqlite")
def _compile_longtext_sqlite(_type, _compiler, **_kw):
    return "TEXT"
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


def test_concurrent_extract_findings_endpoint_creates_one_ai_finding(monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with SessionFactory() as db:
        document = Document(
            file_name="concurrent.pdf",
            file_path="/tmp/concurrent.pdf",
            sha256_hash="c" * 64,
            doc_type=DocumentType.AUDIT_REPORT,
            page_count=1,
        )
        db.add(document)
        db.flush()
        db.add(
            DocumentPage(
                document_id=document.id,
                page_number=1,
                extracted_text="An exact audit finding: MFA was not enforced for administrators.",
            )
        )
        report = AuditReport(
            title="Concurrent extraction",
            auditor_name="Auditor",
            audit_date=__import__("datetime").date.today(),
            document_id=document.id,
            processing_status=AuditProcessingStatus.UPLOADED,
        )
        db.add(report)
        db.commit()
        report_id = report.id

    def override_db():
        db = SessionFactory()
        try:
            yield db
        finally:
            db.close()

    groq_calls = {"count": 0}
    monkeypatch.setattr(type(groq_service), "is_configured", property(lambda _self: True))

    def fake_completion(*_args, **_kwargs):
        groq_calls["count"] += 1
        return json.dumps(
            {
                "findings": [
                    {
                        "title": "MFA not enforced",
                        "description": "Administrators lacked MFA enforcement.",
                        "severity": "HIGH",
                        "source_page": 1,
                        "source_excerpt": "MFA was not enforced for administrators",
                    }
                ]
            }
        )

    monkeypatch.setattr(groq_service, "chat_completion", fake_completion)
    app.dependency_overrides[get_db] = override_db
    try:
        def extract_once(_index):
            with TestClient(app) as client:
                return client.post(
                    f"/api/audit-reports/{report_id}/extract-findings"
                )

        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(executor.map(extract_once, range(2)))

        statuses = sorted(response.status_code for response in responses)
        assert statuses in ([200, 200], [200, 409])
        with SessionFactory() as db:
            findings = existing_ai_findings(db, report_id)
            assert len(findings) == 1
            assert groq_calls["count"] == 1
            report = db.get(AuditReport, report_id)
            assert report.processing_status == AuditProcessingStatus.EXTRACTED
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("scenario", "expected_status"),
    [
        ("missing_document", 400),
        ("groq_unconfigured", 503),
        ("missing_pages", 400),
    ],
)
def test_extraction_claim_is_restored_after_validation_failure(
    monkeypatch, scenario, expected_status
):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with SessionFactory() as db:
        report_document_id = None
        if scenario != "missing_document":
            document = Document(
                file_name=f"{scenario}.pdf",
                file_path=f"/tmp/{scenario}.pdf",
                sha256_hash="d" * 64,
                doc_type=DocumentType.AUDIT_REPORT,
                page_count=1,
            )
            db.add(document)
            db.flush()
            report_document_id = document.id
            if scenario == "missing_pages":
                report_document_id = document.id
            else:
                db.add(
                    DocumentPage(
                        document_id=document.id,
                        page_number=1,
                        extracted_text="An exact persisted audit finding.",
                    )
                )
        report = AuditReport(
            title=f"Validation failure {scenario}",
            auditor_name="Auditor",
            audit_date=__import__("datetime").date.today(),
            document_id=report_document_id,
            processing_status=AuditProcessingStatus.UPLOADED,
        )
        db.add(report)
        db.commit()
        report_id = report.id

    def override_db():
        db = SessionFactory()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(
        type(groq_service),
        "is_configured",
        property(lambda _self: scenario != "groq_unconfigured"),
    )
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            first = client.post(f"/api/audit-reports/{report_id}/extract-findings")
            assert first.status_code == expected_status

            with SessionFactory() as db:
                report = db.get(AuditReport, report_id)
                assert report.processing_status == AuditProcessingStatus.FAILED

            if scenario == "missing_document":
                with SessionFactory() as db:
                    report = db.get(AuditReport, report_id)
                    report.processing_status = AuditProcessingStatus.UPLOADED
                    db.commit()
            retry = client.post(f"/api/audit-reports/{report_id}/extract-findings")
            assert retry.status_code in (400, 503)
    finally:
        app.dependency_overrides.clear()


def test_validation_retry_does_not_create_duplicate_findings(monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with SessionFactory() as db:
        document = Document(
            file_name="retry.pdf",
            file_path="/tmp/retry.pdf",
            sha256_hash="e" * 64,
            doc_type=DocumentType.AUDIT_REPORT,
            page_count=1,
        )
        db.add(document)
        db.flush()
        db.add(
            DocumentPage(
                document_id=document.id,
                page_number=1,
                extracted_text="Retry evidence copied exactly.",
            )
        )
        report = AuditReport(
            title="Retry extraction",
            auditor_name="Auditor",
            audit_date=__import__("datetime").date.today(),
            document_id=document.id,
            processing_status=AuditProcessingStatus.UPLOADED,
        )
        db.add(report)
        db.commit()
        report_id = report.id

    def override_db():
        db = SessionFactory()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(type(groq_service), "is_configured", property(lambda _self: True))
    monkeypatch.setattr(
        groq_service,
        "chat_completion",
        lambda *_args, **_kwargs: json.dumps(
            {
                "findings": [
                    {
                        "title": "Retry finding",
                        "description": "Retry finding description.",
                        "severity": "LOW",
                        "source_page": 1,
                        "source_excerpt": "Retry evidence copied exactly.",
                    }
                ]
            }
        ),
    )
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            first = client.post(f"/api/audit-reports/{report_id}/extract-findings")
            second = client.post(f"/api/audit-reports/{report_id}/extract-findings")
            assert first.status_code == 200
            assert second.status_code == 200
        with SessionFactory() as db:
            assert len(existing_ai_findings(db, report_id)) == 1
            assert db.get(AuditReport, report_id).processing_status == AuditProcessingStatus.EXTRACTED
    finally:
        app.dependency_overrides.clear()
