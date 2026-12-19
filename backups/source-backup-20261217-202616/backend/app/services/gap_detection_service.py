"""Deterministic MySQL-grounded compliance gap detection with non-authoritative Hindsight enrichment."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AuditFinding, FindingReviewStatus, FindingSeverity
from app.models.control import Control, ControlStatus, ControlTest, ControlTestResult
from app.models.gap_memory import ComplianceGap, GapRiskLevel, GapStatus, GapType
from app.models.policy import Policy, PolicyVersion, PolicyVersionStatus
from app.models.regulation import RegulatoryRequirement
from app.models.remediation import RemediationStatus, RemediationTask
from app.services.hindsight_service import hindsight_service
from app.services.redaction_service import redact_credentials


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _hash_evidence(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass
class _GapCandidate:
    gap_key: str
    gap_title: str
    gap_type: GapType
    risk_level: GapRiskLevel
    description: str
    evidence_summary: str
    evidence_fingerprint: str
    recall_query: str
    requirement_id: Optional[int] = None
    control_id: Optional[int] = None
    finding_id: Optional[int] = None
    is_demo_data: bool = False


def _detect_unmapped_requirements(db: Session) -> list[_GapCandidate]:
    requirements = list(
        db.scalars(
            select(RegulatoryRequirement).where(RegulatoryRequirement.is_active.is_(True))
        ).all()
    )
    candidates: list[_GapCandidate] = []
    for req in requirements:
        active_controls = [
            ctrl for ctrl in req.controls if ctrl.status == ControlStatus.ACTIVE
        ]
        if active_controls:
            continue
        inactive_ids = sorted(ctrl.id for ctrl in req.controls)
        fingerprint = _hash_evidence(
            {
                "rule": GapType.UNMAPPED_REQUIREMENT.value,
                "requirement_id": req.id,
                "clause_code": req.clause_code,
                "is_active": req.is_active,
                "inactive_control_ids": inactive_ids,
            }
        )
        candidates.append(
            _GapCandidate(
                gap_key=f"unmapped_requirement:req:{req.id}",
                gap_title=f"Unmapped active requirement {req.clause_code}: {req.title}"[:255],
                gap_type=GapType.UNMAPPED_REQUIREMENT,
                risk_level=GapRiskLevel.HIGH,
                description=(
                    f"Active requirement {req.clause_code} ({req.title}) has no active mapped "
                    f"controls in MySQL."
                ),
                evidence_summary=(
                    f"MySQL RegulatoryRequirement id={req.id} (clause_code={req.clause_code}, "
                    f"source_citation={req.source_citation}): 0 active controls mapped "
                    f"(inactive/draft mapped controls: {len(inactive_ids)})."
                ),
                evidence_fingerprint=fingerprint,
                recall_query=f"requirement {req.clause_code} {req.title} control mapping gap",
                requirement_id=req.id,
                is_demo_data=req.is_demo_data,
            )
        )
    return candidates


def _detect_stale_control_tests(db: Session, today: date) -> list[_GapCandidate]:
    controls = list(
        db.scalars(select(Control).where(Control.status == ControlStatus.ACTIVE)).all()
    )
    candidates: list[_GapCandidate] = []
    for ctrl in controls:
        latest = db.scalar(
            select(ControlTest)
            .where(ControlTest.control_id == ctrl.id)
            .order_by(ControlTest.test_date.desc(), ControlTest.id.desc())
        )
        reason: Optional[str] = None
        bucket = "ok"
        risk = GapRiskLevel.HIGH

        if latest is None:
            reason = "No ControlTest record exists in MySQL for this active control."
            bucket = "no_test"
        elif latest.result in (
            ControlTestResult.FAIL,
            ControlTestResult.PARTIAL,
            ControlTestResult.NOT_TESTED,
        ):
            reason = (
                f"Latest ControlTest id={latest.id} on {latest.test_date.isoformat()} "
                f"recorded result={latest.result.value}."
            )
            bucket = f"result_{latest.result.value.lower()}"
            if latest.result == ControlTestResult.FAIL:
                risk = GapRiskLevel.CRITICAL
        else:
            due_date = latest.next_due_date or (
                latest.test_date + timedelta(days=ctrl.test_frequency_days)
            )
            if due_date < today:
                reason = (
                    f"Latest passing ControlTest id={latest.id} ({latest.test_date.isoformat()}) "
                    f"expired on {due_date.isoformat()} (frequency {ctrl.test_frequency_days}d)."
                )
                bucket = "overdue"

        if reason is None:
            continue

        fingerprint = _hash_evidence(
            {
                "rule": GapType.STALE_CONTROL_TEST.value,
                "control_id": ctrl.id,
                "test_frequency_days": ctrl.test_frequency_days,
                "latest_test_id": latest.id if latest else None,
                "latest_test_date": latest.test_date.isoformat() if latest else None,
                "latest_result": latest.result.value if latest else None,
                "next_due_date": latest.next_due_date.isoformat()
                if (latest and latest.next_due_date)
                else None,
                "bucket": bucket,
            }
        )
        candidates.append(
            _GapCandidate(
                gap_key=f"stale_control_test:ctrl:{ctrl.id}",
                gap_title=f"Control test attention needed: {ctrl.control_code} ({ctrl.name})"[:255],
                gap_type=GapType.STALE_CONTROL_TEST,
                risk_level=risk,
                description=f"Active control {ctrl.control_code} requires testing attention. {reason}",
                evidence_summary=(
                    f"MySQL Control id={ctrl.id} (code={ctrl.control_code}, owner={ctrl.owner}, "
                    f"frequency={ctrl.test_frequency_days}d): {reason}"
                ),
                evidence_fingerprint=fingerprint,
                recall_query=f"control {ctrl.control_code} {ctrl.name} test failure or overdue",
                control_id=ctrl.id,
                is_demo_data=ctrl.is_demo_data,
            )
        )
    return candidates


def _detect_overdue_remediations(db: Session, today: date) -> list[_GapCandidate]:
    tasks = list(
        db.scalars(
            select(RemediationTask).where(
                RemediationTask.status.notin_(
                    [RemediationStatus.COMPLETED, RemediationStatus.VERIFIED]
                ),
                RemediationTask.due_date.is_not(None),
                RemediationTask.due_date < today,
            )
        ).all()
    )
    candidates: list[_GapCandidate] = []
    for task in tasks:
        finding = db.get(AuditFinding, task.finding_id)
        risk = GapRiskLevel.HIGH
        if finding is not None and finding.severity == FindingSeverity.CRITICAL:
            risk = GapRiskLevel.CRITICAL

        days_overdue = (today - task.due_date).days if task.due_date else 0
        fingerprint = _hash_evidence(
            {
                "rule": GapType.OVERDUE_REMEDIATION.value,
                "task_id": task.id,
                "finding_id": task.finding_id,
                "status": task.status.value,
                "due_date": task.due_date.isoformat() if task.due_date else None,
            }
        )
        finding_code = finding.finding_code if finding is not None else f"finding#{task.finding_id}"
        candidates.append(
            _GapCandidate(
                gap_key=f"overdue_remediation:task:{task.id}",
                gap_title=f"Overdue remediation #{task.id} for {finding_code}: {task.title}"[:255],
                gap_type=GapType.OVERDUE_REMEDIATION,
                risk_level=risk,
                description=(
                    f"Remediation task #{task.id} assigned to {task.assignee} is {days_overdue} day(s) "
                    f"past due date {task.due_date.isoformat()} with status {task.status.value}."
                ),
                evidence_summary=(
                    f"MySQL RemediationTask id={task.id} (finding_id={task.finding_id}, "
                    f"finding_code={finding_code}, status={task.status.value}, "
                    f"due_date={task.due_date.isoformat()}, assignee={task.assignee})."
                ),
                evidence_fingerprint=fingerprint,
                recall_query=f"remediation {finding_code} {task.title} overdue",
                requirement_id=finding.requirement_id if finding else None,
                control_id=finding.control_id if finding else None,
                finding_id=task.finding_id,
                is_demo_data=task.is_demo_data,
            )
        )
    return candidates


def _detect_recurring_findings(db: Session) -> list[_GapCandidate]:
    validated_findings = list(
        db.scalars(
            select(AuditFinding)
            .where(AuditFinding.review_status == FindingReviewStatus.VALIDATED)
            .order_by(AuditFinding.id.asc())
        ).all()
    )
    groups: dict[tuple[str, int], list[AuditFinding]] = {}
    for finding in validated_findings:
        if finding.requirement_id is not None:
            groups.setdefault(("requirement", finding.requirement_id), []).append(finding)
        if finding.control_id is not None:
            groups.setdefault(("control", finding.control_id), []).append(finding)

    candidates: list[_GapCandidate] = []
    for (scope_type, scope_id), items in sorted(groups.items()):
        # Strictly require at least 2 human-validated findings for recurring classification.
        if len(items) < 2:
            continue

        severities = [item.severity for item in items]
        risk = (
            GapRiskLevel.CRITICAL
            if FindingSeverity.CRITICAL in severities
            else GapRiskLevel.HIGH
        )
        codes = [item.finding_code for item in items]
        fingerprint = _hash_evidence(
            {
                "rule": GapType.RECURRING_FINDING.value,
                "scope_type": scope_type,
                "scope_id": scope_id,
                "findings": [
                    {
                        "id": item.id,
                        "code": item.finding_code,
                        "severity": item.severity.value,
                        "status": item.status.value,
                    }
                    for item in items
                ],
            }
        )
        latest_finding = items[-1]
        if scope_type == "requirement":
            req = db.get(RegulatoryRequirement, scope_id)
            label = req.clause_code if req is not None else f"requirement#{scope_id}"
            req_id: Optional[int] = scope_id
            ctrl_id: Optional[int] = None
        else:
            ctrl = db.get(Control, scope_id)
            label = ctrl.control_code if ctrl is not None else f"control#{scope_id}"
            req_id = None
            ctrl_id = scope_id

        candidates.append(
            _GapCandidate(
                gap_key=f"recurring_finding:{scope_type}:{scope_id}",
                gap_title=f"Recurring validated findings ({len(items)}) on {label}"[:255],
                gap_type=GapType.RECURRING_FINDING,
                risk_level=risk,
                description=(
                    f"{len(items)} human-validated audit findings map to {scope_type} {label}: "
                    f"{', '.join(codes)}."
                ),
                evidence_summary=(
                    f"MySQL AuditFinding VALIDATED count={len(items)} for {scope_type}_id={scope_id} "
                    f"({label}): ids={[item.id for item in items]}, codes={codes}."
                ),
                evidence_fingerprint=fingerprint,
                recall_query=f"recurring audit findings {label} {' '.join(codes[:3])}",
                requirement_id=req_id,
                control_id=ctrl_id,
                finding_id=latest_finding.id,
                is_demo_data=all(item.is_demo_data for item in items),
            )
        )
    return candidates


def _detect_policy_drift(db: Session) -> list[_GapCandidate]:
    policies = list(db.scalars(select(Policy).order_by(Policy.id.asc())).all())
    candidates: list[_GapCandidate] = []
    for policy in policies:
        versions = list(
            db.scalars(
                select(PolicyVersion)
                .where(PolicyVersion.policy_id == policy.id)
                .order_by(PolicyVersion.id.asc())
            ).all()
        )
        pending_versions = [
            ver for ver in versions if ver.review_status == PolicyVersionStatus.PENDING_REVIEW
        ]
        if policy.current_version_id is not None and not pending_versions:
            continue

        reasons: list[str] = []
        if policy.current_version_id is None:
            reasons.append("No approved active policy version (current_version_id is NULL)")
        if pending_versions:
            pending_nums = [ver.version_number for ver in pending_versions]
            reasons.append(f"Pending unapproved version(s): {', '.join(pending_nums)}")

        risk = GapRiskLevel.HIGH if policy.current_version_id is None else GapRiskLevel.MEDIUM
        fingerprint = _hash_evidence(
            {
                "rule": GapType.POLICY_DRIFT.value,
                "policy_id": policy.id,
                "current_version_id": policy.current_version_id,
                "versions": [
                    {
                        "id": ver.id,
                        "version_number": ver.version_number,
                        "review_status": ver.review_status.value,
                    }
                    for ver in versions
                ],
            }
        )
        candidates.append(
            _GapCandidate(
                gap_key=f"policy_drift:policy:{policy.id}",
                gap_title=f"Policy drift detected on {policy.policy_code}: {policy.title}"[:255],
                gap_type=GapType.POLICY_DRIFT,
                risk_level=risk,
                description=f"Policy {policy.policy_code} has governance drift: {'; '.join(reasons)}.",
                evidence_summary=(
                    f"MySQL Policy id={policy.id} (policy_code={policy.policy_code}, "
                    f"current_version_id={policy.current_version_id}): {'; '.join(reasons)}."
                ),
                evidence_fingerprint=fingerprint,
                recall_query=f"policy {policy.policy_code} {policy.title} version approval drift",
                is_demo_data=policy.is_demo_data,
            )
        )
    return candidates


def _fetch_non_authoritative_hindsight_context(query: str) -> Optional[str]:
    """Retrieve contextual Hindsight memory without blocking or overriding MySQL facts."""
    if not hindsight_service.is_configured:
        return None
    try:
        response = hindsight_service.recall_memory(
            query=redact_credentials(query),
            max_tokens=1024,
            budget="low",
        )
        items = getattr(response, "results", None)
        if items is None and isinstance(response, dict):
            items = response.get("results", [])
        snippets: list[str] = []
        for item in (items or [])[:3]:
            text_val = getattr(item, "text", None)
            if text_val is None and isinstance(item, dict):
                text_val = item.get("text")
            if text_val:
                snippets.append(redact_credentials(str(text_val).strip()))
        if not snippets:
            return None
        joined = " | ".join(snippets)[:1200]
        return f"[Contextual Hindsight Memory — Non-Authoritative] {joined}"
    except Exception:
        return None


def run_deterministic_gap_scan(
    db: Session,
    *,
    enrich_with_hindsight: bool = True,
    as_of_date: Optional[date] = None,
) -> dict[str, Any]:
    """Execute deterministic gap rules against MySQL, preventing duplicates and preserving history."""
    today = as_of_date or date.today()
    now = _utcnow()

    candidates: list[_GapCandidate] = []
    candidates.extend(_detect_unmapped_requirements(db))
    candidates.extend(_detect_stale_control_tests(db, today))
    candidates.extend(_detect_overdue_remediations(db, today))
    candidates.extend(_detect_recurring_findings(db))
    candidates.extend(_detect_policy_drift(db))

    counts = {
        "scanned_candidates": len(candidates),
        "created": 0,
        "updated": 0,
        "reopened": 0,
        "preserved_closed": 0,
    }
    touched_gaps: list[ComplianceGap] = []

    for candidate in candidates:
        existing_rows = list(
            db.scalars(
                select(ComplianceGap)
                .where(ComplianceGap.gap_key == candidate.gap_key)
                .order_by(ComplianceGap.id.desc())
            ).all()
        )
        active_row = next(
            (
                row
                for row in existing_rows
                if row.status in (GapStatus.OPEN, GapStatus.ACKNOWLEDGED)
            ),
            None,
        )

        if active_row is not None:
            hindsight_note = (
                _fetch_non_authoritative_hindsight_context(candidate.recall_query)
                if enrich_with_hindsight
                else None
            )
            active_row.gap_title = candidate.gap_title
            active_row.risk_level = candidate.risk_level
            active_row.description = candidate.description
            active_row.evidence_summary = candidate.evidence_summary
            active_row.evidence_fingerprint = candidate.evidence_fingerprint
            if hindsight_note is not None:
                active_row.hindsight_context = hindsight_note
            active_row.last_seen_at = now
            counts["updated"] += 1
            touched_gaps.append(active_row)
            continue

        latest_closed = next(
            (
                row
                for row in existing_rows
                if row.status in (GapStatus.RESOLVED, GapStatus.DISMISSED)
            ),
            None,
        )
        if latest_closed is not None:
            # Preserve RESOLVED/DISMISSED history intact; reopen ONLY if underlying MySQL evidence changed.
            if latest_closed.evidence_fingerprint == candidate.evidence_fingerprint:
                counts["preserved_closed"] += 1
                continue
            reopened = True
        else:
            reopened = False

        hindsight_note = (
            _fetch_non_authoritative_hindsight_context(candidate.recall_query)
            if enrich_with_hindsight
            else None
        )

        new_gap = ComplianceGap(
            gap_key=candidate.gap_key,
            gap_title=candidate.gap_title,
            gap_type=candidate.gap_type,
            risk_level=candidate.risk_level,
            description=candidate.description,
            evidence_summary=candidate.evidence_summary,
            evidence_fingerprint=candidate.evidence_fingerprint,
            hindsight_context=hindsight_note,
            requirement_id=candidate.requirement_id,
            control_id=candidate.control_id,
            finding_id=candidate.finding_id,
            status=GapStatus.OPEN,
            is_demo_data=candidate.is_demo_data,
            detected_at=now,
            last_seen_at=now,
        )
        db.add(new_gap)
        if reopened:
            counts["reopened"] += 1
        else:
            counts["created"] += 1
        touched_gaps.append(new_gap)

    db.commit()
    for gap in touched_gaps:
        db.refresh(gap)

    total_open = len(
        db.scalars(
            select(ComplianceGap.id).where(
                ComplianceGap.status.in_([GapStatus.OPEN, GapStatus.ACKNOWLEDGED])
            )
        ).all()
    )
    return {
        **counts,
        "total_open": total_open,
        "gaps": touched_gaps,
    }


def update_gap_status(
    db: Session,
    gap: ComplianceGap,
    *,
    new_status: GapStatus,
    status_note: Optional[str] = None,
) -> ComplianceGap:
    """Transition a ComplianceGap status while preserving resolution/dismissal timestamps."""
    now = _utcnow()
    gap.status = new_status
    if status_note is not None:
        gap.status_note = status_note.strip() or None
    if new_status == GapStatus.RESOLVED:
        gap.resolved_at = gap.resolved_at or now
    elif new_status == GapStatus.DISMISSED:
        gap.dismissed_at = gap.dismissed_at or now
    elif new_status == GapStatus.OPEN:
        gap.last_seen_at = now
    db.commit()
    db.refresh(gap)
    return gap
