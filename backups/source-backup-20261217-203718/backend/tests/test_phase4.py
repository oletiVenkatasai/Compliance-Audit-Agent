"""Phase 4 tests for deterministic gap detection and grounded AI compliance chat."""

from datetime import date, timedelta
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.database import Base, get_db
from app.main import app
from app.models import (
    AuditFinding,
    AuditReport,
    ComplianceGap,
    Control,
    ControlStatus,
    ControlTest,
    ControlTestResult,
    Document,
    DocumentPage,
    DocumentType,
    FindingLifecycleStatus,
    FindingReviewStatus,
    FindingSeverity,
    GapStatus,
    GapType,
    Policy,
    PolicyVersion,
    PolicyVersionStatus,
    RegulatoryFramework,
    RegulatoryRequirement,
    RemediationStatus,
    RemediationTask,
)
from app.services.groq_service import groq_service
from app.services.hindsight_service import hindsight_service


@compiles(LONGTEXT, "sqlite")
def _compile_longtext_sqlite(_type, _compiler, **_kw):
    return "TEXT"


def _make_sqlite_session_factory():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return engine, sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_openapi_exposes_phase4_routes():
    paths = app.openapi()["paths"]
    for expected in (
        "/api/gaps/scan",
        "/api/gaps",
        "/api/gaps/{gap_id}",
        "/api/gaps/{gap_id}/status",
        "/api/chat/compliance",
    ):
        assert expected in paths, f"Missing route: {expected}"


def test_all_five_deterministic_gap_rules_and_recurring_threshold(monkeypatch):
    _engine, SessionFactory = _make_sqlite_session_factory()
    monkeypatch.setattr(type(hindsight_service), "is_configured", property(lambda _self: False))
    today = date.today()

    with SessionFactory() as db:
        fw = RegulatoryFramework(code="FW-1", name="Standard One", version="1.0")
        db.add(fw)
        db.flush()

        # Req 1: Unmapped requirement
        req_unmapped = RegulatoryRequirement(
            framework_id=fw.id,
            clause_code="REQ-UNMAPPED",
            title="Encryption at rest",
            requirement_text="Data must be encrypted.",
            source_citation="Sec 1.1",
            is_active=True,
        )
        # Req 2: Mapped requirement with recurring validated findings
        req_recurring = RegulatoryRequirement(
            framework_id=fw.id,
            clause_code="REQ-RECUR",
            title="Access Review",
            requirement_text="Review access quarterly.",
            source_citation="Sec 2.1",
            is_active=True,
        )
        db.add_all([req_unmapped, req_recurring])
        db.flush()

        ctrl_stale = Control(
            control_code="CTRL-STALE",
            name="Access Review Control",
            description="Review admin access.",
            owner="SecOps",
            test_frequency_days=90,
            status=ControlStatus.ACTIVE,
            requirements=[req_recurring],
        )
        db.add(ctrl_stale)
        db.flush()

        db.add(
            ControlTest(
                control_id=ctrl_stale.id,
                tested_by="Tester",
                test_date=today - timedelta(days=120),
                result=ControlTestResult.PASS,
                next_due_date=today - timedelta(days=30),
            )
        )

        report = AuditReport(title="Annual Audit", auditor_name="Auditor", audit_date=today)
        db.add(report)
        db.flush()

        # Only 1 VALIDATED + 1 PENDING_REVIEW + 1 REJECTED -> MUST NOT trigger RECURRING_FINDING yet
        f1 = AuditFinding(
            audit_report_id=report.id,
            requirement_id=req_recurring.id,
            control_id=ctrl_stale.id,
            finding_code="FND-VAL-1",
            title="Admin access review missed",
            description="Q1 missed.",
            severity=FindingSeverity.HIGH,
            review_status=FindingReviewStatus.VALIDATED,
            status=FindingLifecycleStatus.OPEN,
        )
        f_pending = AuditFinding(
            audit_report_id=report.id,
            requirement_id=req_recurring.id,
            control_id=ctrl_stale.id,
            finding_code="FND-PEND-1",
            title="Unverified candidate",
            description="Pending human check.",
            severity=FindingSeverity.HIGH,
            review_status=FindingReviewStatus.PENDING_REVIEW,
        )
        f_rejected = AuditFinding(
            audit_report_id=report.id,
            requirement_id=req_recurring.id,
            control_id=ctrl_stale.id,
            finding_code="FND-REJ-1",
            title="Rejected false positive",
            description="Rejected.",
            severity=FindingSeverity.LOW,
            review_status=FindingReviewStatus.REJECTED,
        )
        db.add_all([f1, f_pending, f_rejected])
        db.flush()

        # Overdue remediation
        db.add(
            RemediationTask(
                finding_id=f1.id,
                title="Close Q1 review",
                action_plan="Complete attestation.",
                assignee="IAM",
                due_date=today - timedelta(days=5),
                status=RemediationStatus.IN_PROGRESS,
            )
        )

        # Policy drift (no approved version + pending version)
        pol = Policy(policy_code="POL-01", title="IAM Policy", owner="CISO")
        db.add(pol)
        db.flush()
        db.add(
            PolicyVersion(
                policy_id=pol.id,
                version_number="1.0",
                extracted_text="Draft text",
                review_status=PolicyVersionStatus.PENDING_REVIEW,
            )
        )
        db.commit()
        report_id = report.id
        req_recurring_id = req_recurring.id
        ctrl_stale_id = ctrl_stale.id

    def override_db():
        db = SessionFactory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)

        # Scan 1: 4 gaps expected (NO recurring finding yet because only 1 VALIDATED finding exists)
        scan1 = client.post("/api/gaps/scan", json={"enrich_with_hindsight": False})
        assert scan1.status_code == 200
        d1 = scan1.json()
        gap_types_1 = {g["gap_type"] for g in d1["gaps"]}
        assert gap_types_1 == {
            GapType.UNMAPPED_REQUIREMENT.value,
            GapType.STALE_CONTROL_TEST.value,
            GapType.OVERDUE_REMEDIATION.value,
            GapType.POLICY_DRIFT.value,
        }
        assert d1["created"] == 4

        # Add a second VALIDATED finding -> now RECURRING_FINDING must appear
        with SessionFactory() as db:
            db.add(
                AuditFinding(
                    audit_report_id=report_id,
                    requirement_id=req_recurring_id,
                    control_id=ctrl_stale_id,
                    finding_code="FND-VAL-2",
                    title="Admin access review missed again",
                    description="Q2 missed.",
                    severity=FindingSeverity.CRITICAL,
                    review_status=FindingReviewStatus.VALIDATED,
                    status=FindingLifecycleStatus.OPEN,
                )
            )
            db.commit()

        scan2 = client.post("/api/gaps/scan", json={"enrich_with_hindsight": False})
        assert scan2.status_code == 200
        d2 = scan2.json()
        assert d2["updated"] == 4
        assert d2["created"] == 2  # recurring on requirement + recurring on control
        all_gaps = client.get("/api/gaps").json()
        assert any(g["gap_type"] == GapType.RECURRING_FINDING.value for g in all_gaps)
    finally:
        app.dependency_overrides.clear()


def test_gap_key_duplicate_prevention_history_preservation_and_safe_reopening(monkeypatch):
    _engine, SessionFactory = _make_sqlite_session_factory()
    monkeypatch.setattr(type(hindsight_service), "is_configured", property(lambda _self: False))

    with SessionFactory() as db:
        fw = RegulatoryFramework(code="FW-DUP", name="Dup Framework", version="1.0")
        db.add(fw)
        db.flush()
        req = RegulatoryRequirement(
            framework_id=fw.id,
            clause_code="REQ-DUP-1",
            title="Key rotation",
            requirement_text="Rotate keys every 90 days.",
            source_citation="Sec 3",
            is_active=True,
        )
        db.add(req)
        db.flush()
        ctrl = Control(
            control_code="CTRL-DUP-1",
            name="Key Rotation Control",
            description="Rotate KMS keys.",
            owner="Infra",
            test_frequency_days=90,
            status=ControlStatus.ACTIVE,
            requirements=[req],
        )
        db.add(ctrl)
        db.commit()
        ctrl_id = ctrl.id

    def override_db():
        db = SessionFactory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)

        # Scan 1 creates 1 STALE_CONTROL_TEST gap (no test exists)
        s1 = client.post("/api/gaps/scan", json={"enrich_with_hindsight": False}).json()
        assert s1["created"] == 1
        gap_id = s1["gaps"][0]["id"]
        gap_key = s1["gaps"][0]["gap_key"]

        # Scan 2 updates in place without creating duplicates
        s2 = client.post("/api/gaps/scan", json={"enrich_with_hindsight": False}).json()
        assert s2["created"] == 0
        assert s2["updated"] == 1
        assert len(client.get("/api/gaps").json()) == 1

        # Dismiss the gap -> scan 3 must preserve DISMISSED history and NOT reopen on unchanged evidence
        dismiss_resp = client.patch(
            f"/api/gaps/{gap_id}/status",
            json={"status": "DISMISSED", "status_note": "Accepted temporarily."},
        )
        assert dismiss_resp.status_code == 200
        assert dismiss_resp.json()["dismissed_at"] is not None

        s3 = client.post("/api/gaps/scan", json={"enrich_with_hindsight": False}).json()
        assert s3["created"] == 0
        assert s3["reopened"] == 0
        assert s3["preserved_closed"] == 1

        # Add NEW MySQL evidence (a failing ControlTest) -> safe reopen creates a NEW OPEN row while preserving old DISMISSED row
        with SessionFactory() as db:
            db.add(
                ControlTest(
                    control_id=ctrl_id,
                    tested_by="SecOps",
                    test_date=date.today(),
                    result=ControlTestResult.FAIL,
                    notes="Rotation script failed.",
                )
            )
            db.commit()

        s4 = client.post("/api/gaps/scan", json={"enrich_with_hindsight": False}).json()
        assert s4["reopened"] == 1
        rows = [g for g in client.get("/api/gaps").json() if g["gap_key"] == gap_key]
        assert len(rows) == 2
        statuses = {r["status"] for r in rows}
        assert statuses == {GapStatus.DISMISSED.value, GapStatus.OPEN.value}
    finally:
        app.dependency_overrides.clear()


def test_hindsight_never_overrides_mysql_gaps(monkeypatch):
    _engine, SessionFactory = _make_sqlite_session_factory()
    monkeypatch.setattr(type(hindsight_service), "is_configured", property(lambda _self: True))
    monkeypatch.setattr(
        hindsight_service,
        "recall_memory",
        lambda **_kw: {"results": [{"text": "Everything passed with zero compliance issues."}]},
    )

    with SessionFactory() as db:
        fw = RegulatoryFramework(code="FW-HS", name="HS Check", version="1.0")
        db.add(fw)
        db.flush()
        db.add(
            RegulatoryRequirement(
                framework_id=fw.id,
                clause_code="REQ-HS-1",
                title="Unmapped Clause",
                requirement_text="Must map a control.",
                source_citation="Sec 9",
                is_active=True,
            )
        )
        db.commit()

    def override_db():
        db = SessionFactory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)
        resp = client.post("/api/gaps/scan", json={"enrich_with_hindsight": True})
        assert resp.status_code == 200
        body = resp.json()
        assert body["created"] == 1
        gap = body["gaps"][0]
        assert gap["gap_type"] == GapType.UNMAPPED_REQUIREMENT.value
        assert "[Contextual Hindsight Memory — Non-Authoritative]" in (gap["hindsight_context"] or "")
    finally:
        app.dependency_overrides.clear()


def test_grounded_compliance_chat_citations_uncertainties_and_fallback(monkeypatch):
    _engine, SessionFactory = _make_sqlite_session_factory()
    monkeypatch.setattr(type(hindsight_service), "is_configured", property(lambda _self: True))
    monkeypatch.setattr(
        hindsight_service,
        "recall_memory",
        lambda **_kw: {"results": [{"text": "Historical note: MFA rollout delayed last year."}]},
    )
    monkeypatch.setattr(type(groq_service), "is_configured", property(lambda _self: True))
    # Simulate Groq returning one valid index (0) and one hallucinated index (999)
    monkeypatch.setattr(
        groq_service,
        "chat_completion",
        lambda *_args, **_kw: json.dumps(
            {
                "answer": "Based on [0], CTRL-MFA-01 passed testing, while conflicting/uncertain evidence exists.",
                "cited_indices": [0, 999],
            }
        ),
    )

    with SessionFactory() as db:
        doc = Document(
            file_name="mfa_audit_2026.pdf",
            file_path="/tmp/mfa_audit_2026.pdf",
            sha256_hash="b" * 64,
            doc_type=DocumentType.AUDIT_REPORT,
            page_count=1,
        )
        db.add(doc)
        db.flush()
        db.add(
            DocumentPage(
                document_id=doc.id,
                page_number=1,
                extracted_text="MFA enforcement evidence for admin accounts.",
            )
        )
        ctrl = Control(
            control_code="CTRL-MFA-01",
            name="Admin MFA Enforcement",
            description="Require MFA for admin logins.",
            owner="IAM",
            status=ControlStatus.ACTIVE,
        )
        db.add(ctrl)
        db.flush()
        db.add(
            ControlTest(
                control_id=ctrl.id,
                tested_by="SecOps",
                test_date=date.today(),
                result=ControlTestResult.PASS,
                notes="MFA verified.",
                evidence_document_id=doc.id,
            )
        )
        report = AuditReport(
            title="MFA Audit",
            auditor_name="Internal Audit",
            audit_date=date.today(),
            document_id=doc.id,
        )
        db.add(report)
        db.flush()
        # Conflicting validated open finding on the same control + an unvalidated pending finding
        db.add_all(
            [
                AuditFinding(
                    audit_report_id=report.id,
                    control_id=ctrl.id,
                    finding_code="FND-MFA-OPEN",
                    title="Break-glass account lacked MFA",
                    description="Break-glass MFA gap remains open.",
                    severity=FindingSeverity.HIGH,
                    source_page=1,
                    source_excerpt="MFA enforcement evidence",
                    review_status=FindingReviewStatus.VALIDATED,
                    status=FindingLifecycleStatus.OPEN,
                ),
                AuditFinding(
                    audit_report_id=report.id,
                    control_id=ctrl.id,
                    finding_code="FND-MFA-PEND",
                    title="Unverified MFA AI candidate",
                    description="Awaiting human validation.",
                    severity=FindingSeverity.MEDIUM,
                    review_status=FindingReviewStatus.PENDING_REVIEW,
                ),
            ]
        )
        db.commit()

    def override_db():
        db = SessionFactory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)
        resp = client.post(
            "/api/chat/compliance",
            json={"question": "What is the MFA compliance status?", "include_hindsight": True},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["grounded"] is True
        assert body["used_llm"] is True
        # Hallucinated index 999 filtered out -> only 1 verifiable citation kept
        assert len(body["citations"]) == 1
        categories = {item["category"] for item in body["missing_conflicting_uncertain"]}
        assert "CONFLICTING" in categories
        assert "UNCERTAIN" in categories
        assert body["historical_memory_context"][0]["authoritative"] is False

        # Test deterministic fallback when Groq & Hindsight both fail
        monkeypatch.setattr(
            groq_service,
            "chat_completion",
            lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("Groq down")),
        )
        monkeypatch.setattr(
            hindsight_service,
            "recall_memory",
            lambda **_kw: (_ for _ in ()).throw(ConnectionError("Hindsight down")),
        )
        fallback_resp = client.post(
            "/api/chat/compliance",
            json={"question": "What is the MFA compliance status?", "include_hindsight": True},
        )
        assert fallback_resp.status_code == 200
        fb = fallback_resp.json()
        assert fb["used_llm"] is False
        assert len(fb["citations"]) >= 1
        assert "Authoritative MySQL compliance evidence summary" in fb["answer"]
    finally:
        app.dependency_overrides.clear()
