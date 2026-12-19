# R1/R2 Implementation Report

## Changed files

- `backend/app/routers/audits.py`
- `backend/app/database.py`
- `backend/tests/test_phase2.py`
- `backend/tests/test_phase3.py`

## R1

Missing document, unconfigured Groq, and missing extracted pages now restore
the audit report to `FAILED` after the extraction claim instead of leaving it
in `EXTRACTING`. Groq call failures already restored `FAILED`.

Regression coverage includes all three validation failures, retry behavior,
concurrent endpoint calls, and no duplicate findings on concurrent/repeated
extraction.

## R2

The Hindsight migration now inspects existing event-key duplicates, preserves
the canonical `SYNCED` row and idempotency fields where available, reconciles
remaining duplicates, and creates exactly one MySQL unique event-key index.

Legacy audit finding duplicates are reconciled by review priority and preserve
the unique `(audit_report_id, finding_code)` constraint.

## Verification

- Complete suite: 39 passed, 8 warnings, exit 0.
- `compileall app tests`: exit 0.
- Isolated MySQL migration evidence: 0 Hindsight duplicate groups,
  0 audit-finding duplicate groups.
- MySQL indexes:
  - `uq_hindsight_event_key` unique on `event_key`
  - `uq_audit_finding_report_code` unique on
    `(audit_report_id, finding_code)`

The isolated database was created and dropped after verification.

## Remaining limitations

- Live Hindsight Retain/Recall/Reflect and real Cloud operation retry behavior
  were not reverified in this pass.
- A genuinely independent reviewer must inspect and approve the revision.
- Phase 5 remains blocked.
