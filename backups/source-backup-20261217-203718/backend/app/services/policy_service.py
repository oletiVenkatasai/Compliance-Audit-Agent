"""Deterministic policy version comparison and human approval services."""

from datetime import date
import difflib
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.policy import Policy, PolicyVersion, PolicyVersionStatus


def compute_policy_diff(
    from_text: str,
    to_text: str,
    *,
    from_label: str = "previous",
    to_label: str = "current",
) -> dict:
    """Compute deterministic unified diff and summary counts between two policy versions."""
    from_lines = from_text.splitlines()
    to_lines = to_text.splitlines()
    diff_lines = list(
        difflib.unified_diff(
            from_lines,
            to_lines,
            fromfile=from_label,
            tofile=to_label,
            lineterm="",
        )
    )
    added_lines = sum(
        1 for line in diff_lines if line.startswith("+") and not line.startswith("+++")
    )
    removed_lines = sum(
        1 for line in diff_lines if line.startswith("-") and not line.startswith("---")
    )
    unchanged = added_lines == 0 and removed_lines == 0

    if unchanged:
        summary = f"No textual changes between {from_label} and {to_label}."
    else:
        summary = (
            f"Changed {from_label} -> {to_label}: "
            f"+{added_lines} line(s) added, -{removed_lines} line(s) removed."
        )

    return {
        "added_lines": added_lines,
        "removed_lines": removed_lines,
        "unchanged": unchanged,
        "diff_summary": summary,
        "unified_diff": "\n".join(diff_lines),
    }


def approve_policy_version(
    db: Session,
    policy: Policy,
    version: PolicyVersion,
    *,
    approved_by: str,
    effective_date: Optional[date] = None,
) -> PolicyVersion:
    """Approve a policy version, superseding prior approved versions in MySQL."""
    reviewer = approved_by.strip()
    if not reviewer:
        raise ValueError("approved_by is required.")
    if version.policy_id != policy.id:
        raise ValueError("Policy version does not belong to the specified policy.")
    if version.review_status == PolicyVersionStatus.SUPERSEDED:
        raise ValueError("Cannot approve an already superseded policy version.")

    if version.review_status == PolicyVersionStatus.APPROVED:
        if policy.current_version_id != version.id:
            policy.current_version_id = version.id
        return version

    prior_approved = list(
        db.scalars(
            select(PolicyVersion).where(
                PolicyVersion.policy_id == policy.id,
                PolicyVersion.review_status == PolicyVersionStatus.APPROVED,
                PolicyVersion.id != version.id,
            )
        ).all()
    )
    for old_ver in prior_approved:
        old_ver.review_status = PolicyVersionStatus.SUPERSEDED

    version.review_status = PolicyVersionStatus.APPROVED
    if effective_date is not None:
        version.effective_date = effective_date
    policy.current_version_id = version.id
    return version
