"""Optional, clearly labelled fictional demo seed helper for hackathon testing.

IMPORTANT:
- This script creates FICTIONAL demo records (`is_demo_data=True`) solely for testing.
- It does NOT represent real regulations, real controls, or real audit certifications.
- Run manually only if you want sample data: `python -m app.seed`
"""

import argparse
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal, create_all_tables
from app.models import (
    AuditFinding,
    AuditProcessingStatus,
    AuditReport,
    Control,
    ControlStatus,
    ControlTest,
    ControlTestResult,
    FindingLifecycleStatus,
    FindingReviewStatus,
    FindingSeverity,
    Policy,
    PolicyVersion,
    PolicyVersionStatus,
    RegulatoryFramework,
    RegulatoryRequirement,
    RemediationStatus,
    RemediationTask,
)


def seed_demo_data(db: Session) -> dict[str, int]:
    """Insert idempotent, clearly labelled fictional demo records into MySQL."""
    existing = db.scalar(
        select(RegulatoryFramework).where(RegulatoryFramework.code == "DEMO-FICTIONAL-1.0")
    )
    if existing is not None:
        return {"status": "already_seeded", "inserted_frameworks": 0}

    framework = RegulatoryFramework(
        code="DEMO-FICTIONAL-1.0",
        name="DEMO ONLY — Fictional Meridian Cloud Standard (Not a Real Regulation)",
        version="1.0-demo",
        description=(
            "Fictional demo fixture for hackathon testing. "
            "Replace with real uploaded regulatory documents."
        ),
        is_demo_data=True,
    )
    db.add(framework)
    db.flush()

    req_iam = RegulatoryRequirement(
        framework_id=framework.id,
        clause_code="DEMO-REQ-01",
        title="DEMO — Fictional Privileged Access Review Clause",
        requirement_text=(
            "DEMO FIXTURE: Privileged user accounts must be reviewed quarterly "
            "with documented approval records."
        ),
        source_citation="Fictional Demo Fixture Section 1.1",
        category="Access Control",
        is_active=True,
        is_demo_data=True,
    )
    req_log = RegulatoryRequirement(
        framework_id=framework.id,
        clause_code="DEMO-REQ-02",
        title="DEMO — Fictional Audit Log Retention Clause",
        requirement_text=(
            "DEMO FIXTURE: Security audit logs must be retained in tamper-evident "
            "storage for at least 180 days."
        ),
        source_citation="Fictional Demo Fixture Section 2.4",
        category="Logging & Monitoring",
        is_active=True,
        is_demo_data=True,
    )
    db.add_all([req_iam, req_log])
    db.flush()

    ctrl_iam = Control(
        control_code="DEMO-CTRL-IAM-01",
        name="DEMO — Quarterly Privileged Access Review",
        description="Fictional demo control for reviewing admin access lists every 90 days.",
        owner="Demo Security Operations",
        test_frequency_days=90,
        status=ControlStatus.ACTIVE,
        is_demo_data=True,
    )
    ctrl_iam.requirements.append(req_iam)

    ctrl_log = Control(
        control_code="DEMO-CTRL-LOG-02",
        name="DEMO — Centralized Log Archival Check",
        description="Fictional demo control verifying log retention configuration.",
        owner="Demo Platform Engineering",
        test_frequency_days=90,
        status=ControlStatus.ACTIVE,
        is_demo_data=True,
    )
    ctrl_log.requirements.append(req_log)
    db.add_all([ctrl_iam, ctrl_log])
    db.flush()

    today = date.today()
    test_pass = ControlTest(
        control_id=ctrl_iam.id,
        tested_by="Demo Reviewer",
        test_date=today - timedelta(days=120),
        result=ControlTestResult.PARTIAL,
        notes="DEMO FIXTURE: Two service accounts lacked documented owner sign-off.",
        next_due_date=today - timedelta(days=30),
        is_demo_data=True,
    )
    test_log = ControlTest(
        control_id=ctrl_log.id,
        tested_by="Demo Reviewer",
        test_date=today - timedelta(days=15),
        result=ControlTestResult.PASS,
        notes="DEMO FIXTURE: Sample archival check passed for demo staging bucket.",
        next_due_date=today + timedelta(days=75),
        is_demo_data=True,
    )
    db.add_all([test_pass, test_log])

    report = AuditReport(
        title="DEMO ONLY — Fictional Q1 Internal Security Review",
        auditor_name="Demo Internal Audit Team",
        audit_period_start=today - timedelta(days=180),
        audit_period_end=today - timedelta(days=90),
        audit_date=today - timedelta(days=75),
        framework_id=framework.id,
        processing_status=AuditProcessingStatus.EXTRACTED,
        hindsight_synced=False,
        is_demo_data=True,
    )
    db.add(report)
    db.flush()

    finding_validated = AuditFinding(
        audit_report_id=report.id,
        requirement_id=req_iam.id,
        control_id=ctrl_iam.id,
        finding_code="DEMO-FND-001",
        title="DEMO — Incomplete Quarterly Privileged Access Sign-Off",
        description=(
            "DEMO FIXTURE: Two legacy service accounts were excluded from the Q1 access review."
        ),
        severity=FindingSeverity.HIGH,
        source_page=4,
        source_excerpt="DEMO EXCERPT: Service accounts SVC-01 and SVC-02 lacked Q1 owner approval.",
        extracted_by_ai=True,
        review_status=FindingReviewStatus.VALIDATED,
        validated_by="Demo Compliance Lead",
        validated_at=datetime.now(timezone.utc),
        status=FindingLifecycleStatus.IN_REMEDIATION,
        is_demo_data=True,
    )
    finding_pending = AuditFinding(
        audit_report_id=report.id,
        requirement_id=req_log.id,
        control_id=ctrl_log.id,
        finding_code="DEMO-FND-002",
        title="DEMO — Unverified Log Rotation Threshold (Pending Human Review)",
        description=(
            "DEMO FIXTURE: AI-extracted candidate finding awaiting human validation before "
            "becoming an official record."
        ),
        severity=FindingSeverity.MEDIUM,
        source_page=7,
        source_excerpt="DEMO EXCERPT: Log archive lifecycle rule was not attached to Appendix B.",
        extracted_by_ai=True,
        review_status=FindingReviewStatus.PENDING_REVIEW,
        status=FindingLifecycleStatus.OPEN,
        is_demo_data=True,
    )
    db.add_all([finding_validated, finding_pending])
    db.flush()

    remediation = RemediationTask(
        finding_id=finding_validated.id,
        title="DEMO — Assign Owners & Complete Access Attestation for Service Accounts",
        action_plan="DEMO FIXTURE: Map SVC-01 and SVC-02 to service owners and re-run review.",
        assignee="Demo Security Operations",
        due_date=today - timedelta(days=10),
        status=RemediationStatus.IN_PROGRESS,
        is_demo_data=True,
    )
    db.add(remediation)

    policy = Policy(
        policy_code="DEMO-POL-IAM-01",
        title="DEMO ONLY — Fictional Access Control Policy",
        owner="Demo CISO Office",
        is_demo_data=True,
    )
    db.add(policy)
    db.flush()

    pv1 = PolicyVersion(
        policy_id=policy.id,
        version_number="1.0-demo",
        extracted_text="DEMO POLICY v1.0: Privileged accounts must be reviewed every 90 days.",
        effective_date=today - timedelta(days=200),
        review_status=PolicyVersionStatus.SUPERSEDED,
        is_demo_data=True,
    )
    pv2 = PolicyVersion(
        policy_id=policy.id,
        version_number="1.1-demo",
        extracted_text=(
            "DEMO POLICY v1.1: Privileged accounts must be reviewed every 90 days. "
            "Exception waivers require VP approval."
        ),
        diff_summary="DEMO DIFF: Added VP approval requirement for exception waivers.",
        effective_date=today - timedelta(days=30),
        review_status=PolicyVersionStatus.APPROVED,
        is_demo_data=True,
    )
    db.add_all([pv1, pv2])
    db.flush()

    policy.current_version_id = pv2.id
    db.commit()

    return {
        "inserted_frameworks": 1,
        "inserted_requirements": 2,
        "inserted_controls": 2,
        "inserted_findings": 2,
        "inserted_remediations": 1,
        "inserted_policies": 1,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Optionally insert clearly labelled fictional demo data into MySQL."
    )
    parser.add_argument(
        "--confirm-demo",
        action="store_true",
        help="Confirm insertion of clearly labelled fictional demo fixtures.",
    )
    args = parser.parse_args()
    if not args.confirm_demo:
        print(
            "Aborted: pass --confirm-demo to explicitly insert clearly labelled "
            "fictional hackathon demo records."
        )
        return

    create_all_tables()
    db = SessionLocal()
    try:
        result = seed_demo_data(db)
        print(f"Seed result: {result}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
