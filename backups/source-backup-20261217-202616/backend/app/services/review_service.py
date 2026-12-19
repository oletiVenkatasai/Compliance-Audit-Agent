"""Human review guard for AI-generated audit findings."""

from datetime import datetime, timezone

from app.models.audit import AuditFinding, FindingLifecycleStatus, FindingReviewStatus


def apply_human_review(
    finding: AuditFinding,
    decision: str,
    reviewer_name: str,
) -> AuditFinding:
    reviewer_name = reviewer_name.strip()
    if not reviewer_name:
        raise ValueError("reviewed_by is required")
    if finding.review_status != FindingReviewStatus.PENDING_REVIEW:
        raise ValueError("Only PENDING_REVIEW findings can be decided")

    decision = decision.upper()
    if decision == FindingReviewStatus.VALIDATED:
        finding.review_status = FindingReviewStatus.VALIDATED
    elif decision == FindingReviewStatus.REJECTED:
        finding.review_status = FindingReviewStatus.REJECTED
        finding.status = FindingLifecycleStatus.CLOSED
    else:
        raise ValueError("Decision must be VALIDATED or REJECTED")

    finding.validated_by = reviewer_name
    finding.validated_at = datetime.now(timezone.utc)
    return finding
