"""Grounded AI compliance chat backed by MySQL records, DocumentPage evidence, and optional Hindsight context."""

from dataclasses import dataclass
import json
import re
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AuditFinding, AuditReport, FindingLifecycleStatus, FindingReviewStatus
from app.models.control import Control, ControlStatus, ControlTest, ControlTestResult
from app.models.document import Document
from app.models.document_page import DocumentPage
from app.models.gap_memory import ComplianceGap, GapStatus
from app.models.policy import Policy, PolicyVersion, PolicyVersionStatus
from app.models.regulation import RegulatoryFramework, RegulatoryRequirement
from app.models.remediation import RemediationStatus, RemediationTask
from app.services.groq_service import groq_service
from app.services.hindsight_service import hindsight_service
from app.services.redaction_service import redact_credentials

_STOP_WORDS = {
    "what", "which", "when", "where", "there", "their", "about", "status",
    "have", "with", "this", "that", "from", "they", "were", "been", "does",
    "into", "your", "ours", "compliance", "audit", "please", "show", "tell",
}


@dataclass
class _EvidenceRecord:
    source_type: str
    record_id: int
    identifier: str
    summary: str
    document_id: Optional[int] = None
    page_number: Optional[int] = None
    excerpt: Optional[str] = None
    score: int = 0

    def to_citation_dict(self) -> dict[str, Any]:
        return {
            "source_type": self.source_type,
            "record_id": self.record_id,
            "identifier": self.identifier,
            "document_id": self.document_id,
            "page_number": self.page_number,
            "excerpt": self.excerpt,
        }


def _extract_keywords(question: str) -> list[str]:
    tokens = re.findall(r"[A-Za-z0-9_-]{3,}", question.lower())
    return [tok for tok in dict.fromkeys(tokens) if tok not in _STOP_WORDS]


def _keyword_score(text: str, keywords: list[str]) -> int:
    if not keywords:
        return 1
    lowered = text.lower()
    return sum(1 for kw in keywords if kw in lowered)


def _collect_authoritative_evidence(
    db: Session,
    question: str,
) -> tuple[list[_EvidenceRecord], list[dict[str, str]]]:
    """Gather verifiable MySQL records and DocumentPage evidence + explicit uncertainty signals."""
    keywords = _extract_keywords(question)
    records: list[_EvidenceRecord] = []
    uncertainties: list[dict[str, str]] = []

    # 1. Frameworks & Requirements
    for fw in db.scalars(select(RegulatoryFramework).order_by(RegulatoryFramework.id)).all():
        summary = f"Framework {fw.code} ({fw.name} v{fw.version})"
        records.append(
            _EvidenceRecord(
                source_type="regulatory_framework",
                record_id=fw.id,
                identifier=fw.code,
                summary=summary,
                document_id=fw.source_document_id,
                score=_keyword_score(summary + " " + (fw.description or ""), keywords),
            )
        )

    for req in db.scalars(select(RegulatoryRequirement).order_by(RegulatoryRequirement.id)).all():
        summary = (
            f"Requirement {req.clause_code}: {req.title} "
            f"(citation: {req.source_citation}; active={req.is_active})"
        )
        records.append(
            _EvidenceRecord(
                source_type="regulatory_requirement",
                record_id=req.id,
                identifier=req.clause_code,
                summary=summary,
                excerpt=req.requirement_text[:300],
                score=_keyword_score(summary + " " + req.requirement_text, keywords),
            )
        )
        active_controls = [c for c in req.controls if c.status == ControlStatus.ACTIVE]
        if req.is_active and not active_controls:
            uncertainties.append(
                {
                    "category": "MISSING",
                    "detail": (
                        f"Active requirement {req.clause_code} has no active mapped controls in MySQL."
                    ),
                    "source_ref": f"regulatory_requirement:{req.id}",
                }
            )

    # 2. Controls & ControlTests
    controls = list(db.scalars(select(Control).order_by(Control.id)).all())
    latest_test_by_ctrl: dict[int, ControlTest] = {}
    for ctrl in controls:
        latest_test = db.scalar(
            select(ControlTest)
            .where(ControlTest.control_id == ctrl.id)
            .order_by(ControlTest.test_date.desc(), ControlTest.id.desc())
        )
        if latest_test is not None:
            latest_test_by_ctrl[ctrl.id] = latest_test

        test_note = (
            f"latest_test={latest_test.result.value} on {latest_test.test_date.isoformat()}"
            if latest_test is not None
            else "NO ControlTest recorded"
        )
        summary = f"Control {ctrl.control_code} ({ctrl.name}, status={ctrl.status.value}, {test_note})"
        records.append(
            _EvidenceRecord(
                source_type="control",
                record_id=ctrl.id,
                identifier=ctrl.control_code,
                summary=summary,
                excerpt=ctrl.description[:300],
                score=_keyword_score(summary + " " + ctrl.description, keywords),
            )
        )
        if ctrl.status == ControlStatus.ACTIVE and latest_test is None:
            uncertainties.append(
                {
                    "category": "MISSING",
                    "detail": f"Active control {ctrl.control_code} has no ControlTest history in MySQL.",
                    "source_ref": f"control:{ctrl.id}",
                }
            )
        elif latest_test is not None:
            test_summary = (
                f"ControlTest #{latest_test.id} for {ctrl.control_code}: "
                f"result={latest_test.result.value} on {latest_test.test_date.isoformat()} "
                f"by {latest_test.tested_by}"
            )
            records.append(
                _EvidenceRecord(
                    source_type="control_test",
                    record_id=latest_test.id,
                    identifier=f"{ctrl.control_code}-TEST-{latest_test.id}",
                    summary=test_summary,
                    document_id=latest_test.evidence_document_id,
                    excerpt=(latest_test.notes or "")[:300] or None,
                    score=_keyword_score(test_summary + " " + (latest_test.notes or ""), keywords),
                )
            )
            if latest_test.evidence_document_id is None:
                uncertainties.append(
                    {
                        "category": "MISSING",
                        "detail": (
                            f"ControlTest #{latest_test.id} ({ctrl.control_code}) has no linked "
                            f"evidence_document_id."
                        ),
                        "source_ref": f"control_test:{latest_test.id}",
                    }
                )
            if latest_test.result in (ControlTestResult.PARTIAL, ControlTestResult.NOT_TESTED):
                uncertainties.append(
                    {
                        "category": "UNCERTAIN",
                        "detail": (
                            f"Latest test for {ctrl.control_code} is {latest_test.result.value} "
                            f"(not a full PASS)."
                        ),
                        "source_ref": f"control_test:{latest_test.id}",
                    }
                )

    # 3. AuditReports & AuditFindings
    for report in db.scalars(select(AuditReport).order_by(AuditReport.id)).all():
        summary = (
            f"AuditReport #{report.id}: {report.title} by {report.auditor_name} "
            f"on {report.audit_date.isoformat()} (status={report.processing_status.value})"
        )
        records.append(
            _EvidenceRecord(
                source_type="audit_report",
                record_id=report.id,
                identifier=f"REPORT-{report.id}",
                summary=summary,
                document_id=report.document_id,
                score=_keyword_score(summary, keywords),
            )
        )
        if report.document_id is None:
            uncertainties.append(
                {
                    "category": "MISSING",
                    "detail": f"AuditReport #{report.id} ({report.title}) has no linked source PDF document.",
                    "source_ref": f"audit_report:{report.id}",
                }
            )

    findings = list(db.scalars(select(AuditFinding).order_by(AuditFinding.id)).all())
    for finding in findings:
        if finding.review_status == FindingReviewStatus.PENDING_REVIEW:
            uncertainties.append(
                {
                    "category": "UNCERTAIN",
                    "detail": (
                        f"Finding {finding.finding_code} ({finding.title}) is still PENDING_REVIEW "
                        f"and has not been human-validated."
                    ),
                    "source_ref": f"audit_finding:{finding.id}",
                }
            )
            continue
        if finding.review_status == FindingReviewStatus.REJECTED:
            continue

        report = db.get(AuditReport, finding.audit_report_id)
        summary = (
            f"Validated Finding {finding.finding_code} ({finding.severity.value}, "
            f"lifecycle={finding.status.value}): {finding.title}"
        )
        records.append(
            _EvidenceRecord(
                source_type="audit_finding",
                record_id=finding.id,
                identifier=finding.finding_code,
                summary=summary,
                document_id=report.document_id if report else None,
                page_number=finding.source_page,
                excerpt=(finding.source_excerpt or finding.description)[:300],
                score=_keyword_score(
                    summary + " " + finding.description + " " + (finding.source_excerpt or ""),
                    keywords,
                ),
            )
        )

        if (
            finding.control_id is not None
            and finding.status in (FindingLifecycleStatus.OPEN, FindingLifecycleStatus.IN_REMEDIATION)
        ):
            latest_ctrl_test = latest_test_by_ctrl.get(finding.control_id)
            if latest_ctrl_test is not None and latest_ctrl_test.result == ControlTestResult.PASS:
                uncertainties.append(
                    {
                        "category": "CONFLICTING",
                        "detail": (
                            f"Control #{finding.control_id} has a passing ControlTest #{latest_ctrl_test.id} "
                            f"on {latest_ctrl_test.test_date.isoformat()}, but validated finding "
                            f"{finding.finding_code} remains {finding.status.value}."
                        ),
                        "source_ref": f"audit_finding:{finding.id}",
                    }
                )

    # 4. DocumentPage evidence
    docs_by_id = {doc.id: doc for doc in db.scalars(select(Document)).all()}
    for page in db.scalars(select(DocumentPage).order_by(DocumentPage.document_id, DocumentPage.page_number)).all():
        doc = docs_by_id.get(page.document_id)
        doc_name = doc.file_name if doc is not None else f"document#{page.document_id}"
        snippet = page.extracted_text.strip()[:300]
        score = _keyword_score(doc_name + " " + page.extracted_text, keywords)
        if score > 0 or not keywords:
            records.append(
                _EvidenceRecord(
                    source_type="document_page",
                    record_id=page.id,
                    identifier=f"{doc_name}#p{page.page_number}",
                    summary=f"Document {doc_name} page {page.page_number}",
                    document_id=page.document_id,
                    page_number=page.page_number,
                    excerpt=snippet,
                    score=score,
                )
            )

    # 5. Policies & PolicyVersions
    for policy in db.scalars(select(Policy).order_by(Policy.id)).all():
        versions = list(
            db.scalars(
                select(PolicyVersion)
                .where(PolicyVersion.policy_id == policy.id)
                .order_by(PolicyVersion.id)
            ).all()
        )
        pending_versions = [
            v for v in versions if v.review_status == PolicyVersionStatus.PENDING_REVIEW
        ]
        current_ver = (
            db.get(PolicyVersion, policy.current_version_id)
            if policy.current_version_id is not None
            else None
        )
        summary = (
            f"Policy {policy.policy_code} ({policy.title}, owner={policy.owner}, "
            f"active_version={current_ver.version_number if current_ver else 'NONE'})"
        )
        records.append(
            _EvidenceRecord(
                source_type="policy",
                record_id=policy.id,
                identifier=policy.policy_code,
                summary=summary,
                document_id=current_ver.document_id if current_ver else None,
                excerpt=(current_ver.extracted_text[:300] if current_ver else None),
                score=_keyword_score(
                    summary + " " + (current_ver.extracted_text if current_ver else ""),
                    keywords,
                ),
            )
        )
        if policy.current_version_id is None:
            uncertainties.append(
                {
                    "category": "MISSING",
                    "detail": f"Policy {policy.policy_code} has no approved active version.",
                    "source_ref": f"policy:{policy.id}",
                }
            )
        if pending_versions and current_ver is not None:
            uncertainties.append(
                {
                    "category": "CONFLICTING",
                    "detail": (
                        f"Policy {policy.policy_code} has approved version {current_ver.version_number} "
                        f"alongside unapproved pending version(s) "
                        f"{[v.version_number for v in pending_versions]}."
                    ),
                    "source_ref": f"policy:{policy.id}",
                }
            )
        elif pending_versions:
            uncertainties.append(
                {
                    "category": "UNCERTAIN",
                    "detail": (
                        f"Policy {policy.policy_code} has only PENDING_REVIEW version(s): "
                        f"{[v.version_number for v in pending_versions]}."
                    ),
                    "source_ref": f"policy:{policy.id}",
                }
            )

    # 6. Remediations & ComplianceGaps
    for task in db.scalars(select(RemediationTask).order_by(RemediationTask.id)).all():
        summary = (
            f"RemediationTask #{task.id}: {task.title} "
            f"(status={task.status.value}, assignee={task.assignee}, "
            f"due_date={task.due_date.isoformat() if task.due_date else 'none'})"
        )
        records.append(
            _EvidenceRecord(
                source_type="remediation_task",
                record_id=task.id,
                identifier=f"REM-{task.id}",
                summary=summary,
                document_id=task.verification_evidence_doc_id,
                excerpt=task.action_plan[:300],
                score=_keyword_score(summary + " " + task.action_plan, keywords),
            )
        )
        finding = db.get(AuditFinding, task.finding_id)
        if (
            finding is not None
            and finding.status == FindingLifecycleStatus.CLOSED
            and task.status not in (RemediationStatus.COMPLETED, RemediationStatus.VERIFIED)
        ):
            uncertainties.append(
                {
                    "category": "CONFLICTING",
                    "detail": (
                        f"Finding {finding.finding_code} is CLOSED while RemediationTask #{task.id} "
                        f"is still {task.status.value}."
                    ),
                    "source_ref": f"remediation_task:{task.id}",
                }
            )

    for gap in db.scalars(
        select(ComplianceGap)
        .where(ComplianceGap.status.in_([GapStatus.OPEN, GapStatus.ACKNOWLEDGED]))
        .order_by(ComplianceGap.id)
    ).all():
        summary = (
            f"ComplianceGap #{gap.id} [{gap.gap_type.value}/{gap.risk_level.value}]: "
            f"{gap.gap_title} ({gap.evidence_summary})"
        )
        records.append(
            _EvidenceRecord(
                source_type="compliance_gap",
                record_id=gap.id,
                identifier=gap.gap_key,
                summary=summary,
                score=_keyword_score(summary, keywords),
            )
        )

    matched = [rec for rec in records if rec.score > 0]
    if not matched:
        uncertainties.append(
            {
                "category": "MISSING",
                "detail": (
                    "No MySQL compliance records or DocumentPage excerpts matched the query keywords."
                ),
                "source_ref": "mysql:search",
            }
        )
        selected = records[:15]
    else:
        matched.sort(key=lambda r: (-r.score, r.source_type, r.record_id))
        selected = matched[:20]

    return selected, uncertainties


def _fetch_hindsight_memories(question: str, include_hindsight: bool) -> tuple[list[dict[str, Any]], Optional[str]]:
    """Fetch redacted non-authoritative contextual memories from Hindsight Cloud."""
    if not include_hindsight:
        return [], None
    if not hindsight_service.is_configured:
        return [], "Hindsight Cloud is not configured; contextual organizational memory was skipped."

    safe_query = redact_credentials(question)
    memories: list[dict[str, Any]] = []
    try:
        recall_resp = hindsight_service.recall_memory(query=safe_query, max_tokens=1500, budget="low")
        items = getattr(recall_resp, "results", None)
        if items is None and isinstance(recall_resp, dict):
            items = recall_resp.get("results", [])
        for item in (items or [])[:5]:
            text_val = getattr(item, "text", None)
            if text_val is None and isinstance(item, dict):
                text_val = item.get("text")
            if text_val:
                memories.append(
                    {
                        "source": "hindsight_recall",
                        "authoritative": False,
                        "text": redact_credentials(str(text_val).strip()),
                    }
                )
        return memories, None
    except Exception as exc:
        return [], f"Hindsight Cloud unavailable ({type(exc).__name__}); answered from MySQL evidence only."


def answer_compliance_question(
    db: Session,
    *,
    question: str,
    include_hindsight: bool = True,
) -> dict[str, Any]:
    """Answer a compliance question strictly grounded in MySQL & DocumentPage evidence."""
    cleaned_question = question.strip()
    evidence_records, uncertainties = _collect_authoritative_evidence(db, cleaned_question)
    hindsight_memories, hindsight_note = _fetch_hindsight_memories(
        cleaned_question, include_hindsight=include_hindsight
    )
    if hindsight_note:
        uncertainties.append(
            {
                "category": "UNCERTAIN",
                "detail": hindsight_note,
                "source_ref": "hindsight:status",
            }
        )

    if not evidence_records:
        return {
            "question": cleaned_question,
            "answer": (
                "No authoritative MySQL compliance records or extracted DocumentPage evidence "
                "exist yet to answer this question."
            ),
            "grounded": True,
            "used_llm": False,
            "citations": [],
            "missing_conflicting_uncertain": uncertainties,
            "historical_memory_context": hindsight_memories,
        }

    indexed_context = "\n".join(
        f"[{idx}] ({rec.source_type}#{rec.record_id} | {rec.identifier}): {rec.summary}"
        + (f" | excerpt: {rec.excerpt}" if rec.excerpt else "")
        for idx, rec in enumerate(evidence_records)
    )
    hindsight_block = "\n".join(
        f"- [NON-AUTHORITATIVE MEMORY]: {item['text']}" for item in hindsight_memories
    ) or "None."
    uncertainty_block = "\n".join(
        f"- [{u['category']}] ({u['source_ref']}): {u['detail']}" for u in uncertainties
    ) or "None."

    used_llm = False
    answer_text = ""
    cited_records: list[_EvidenceRecord] = []

    if groq_service.is_configured:
        system_prompt = (
            "You are a Compliance Audit Assistant. Answer ONLY from the AUTHORITATIVE MYSQL EVIDENCE below. "
            "Never invent regulations, clauses, controls, dates, or citations. "
            "Treat NON-AUTHORITATIVE HINDSIGHT MEMORY strictly as background context, never as proof overriding MySQL. "
            "Explicitly mention any missing, conflicting, or uncertain evidence from UNCERTAINTIES. "
            "Return JSON with keys: 'answer' (string referencing exact identifiers like [0], control codes, or finding codes) "
            "and 'cited_indices' (array of integer indices from AUTHORITATIVE MYSQL EVIDENCE supporting your factual claims)."
        )
        user_prompt = (
            f"QUESTION:\n{redact_credentials(cleaned_question)}\n\n"
            f"AUTHORITATIVE MYSQL EVIDENCE:\n{indexed_context[:30000]}\n\n"
            f"UNCERTAINTIES (MISSING/CONFLICTING/UNCERTAIN):\n{uncertainty_block[:6000]}\n\n"
            f"NON-AUTHORITATIVE HINDSIGHT MEMORY (CONTEXT ONLY):\n{hindsight_block[:4000]}"
        )
        try:
            raw = groq_service.chat_completion(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.0,
                max_tokens=1500,
                response_format={"type": "json_object"},
            )
            parsed = json.loads(raw)
            candidate_answer = str(parsed.get("answer", "")).strip() if isinstance(parsed, dict) else ""
            raw_indices = parsed.get("cited_indices", []) if isinstance(parsed, dict) else []
            valid_indices: list[int] = []
            if isinstance(raw_indices, list):
                for idx in raw_indices:
                    if (
                        isinstance(idx, int)
                        and not isinstance(idx, bool)
                        and 0 <= idx < len(evidence_records)
                        and idx not in valid_indices
                    ):
                        valid_indices.append(idx)
            if candidate_answer:
                answer_text = candidate_answer
                cited_records = [evidence_records[i] for i in valid_indices]
                used_llm = True
        except Exception as exc:
            uncertainties.append(
                {
                    "category": "UNCERTAIN",
                    "detail": (
                        f"Groq synthesis unavailable ({type(exc).__name__}); returned deterministic "
                        f"MySQL evidence summary."
                    ),
                    "source_ref": "groq:status",
                }
            )
    else:
        uncertainties.append(
            {
                "category": "UNCERTAIN",
                "detail": "Groq LLM is not configured; returned deterministic MySQL evidence summary.",
                "source_ref": "groq:status",
            }
        )

    if not answer_text:
        top_lines = [f"- [{rec.identifier}] {rec.summary}" for rec in evidence_records[:5]]
        answer_text = (
            "Authoritative MySQL compliance evidence summary:\n"
            + "\n".join(top_lines)
        )
        cited_records = evidence_records[:5]
    elif not cited_records:
        # Ensure every factual response carries verifiable citations from matched MySQL/DocumentPage evidence.
        cited_records = evidence_records[:3]

    return {
        "question": cleaned_question,
        "answer": answer_text,
        "grounded": True,
        "used_llm": used_llm,
        "citations": [rec.to_citation_dict() for rec in cited_records],
        "missing_conflicting_uncertain": uncertainties,
        "historical_memory_context": hindsight_memories,
    }
