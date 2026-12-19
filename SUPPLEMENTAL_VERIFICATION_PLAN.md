# Plan - Supplemental Verification

## Scope

DW1: Address the remaining Hindsight test-record cleanup limitation.
DW2: Verify genuine MySQL unavailability after Cloud Retain against a disposable database.
DW3: Verify genuine Hindsight operation cancellation/failure and service recovery where the SDK/Cloud permits them.
DW4: Verify temporary Recall/retention visibility delays without losing idempotency.
DW5: Produce sanitized evidence with pass/fail criteria and rollback instructions.

## Out of Scope

- Changing application source or tests.
- Deleting, suspending, or modifying data in the main Hindsight bank.
- Interrupting the main project MySQL database.
- Starting Phase 4 or Phase 5.
- Claiming Phase 3 approval or closeout.

## Findings

F1: The active application uses `hindsight-client==1.3.2` and wraps synchronous Retain/Recall/Reflect plus asynchronous operation status/retry APIs in `backend/app/services/hindsight_service.py:12-243`.

F2: Async operation support is explicit: the SDK exposes operation status, retry, cancel, delete, and list operations in the installed `hindsight_client` package. `delete_operation` deletes operation metadata; it does not provide guaranteed deletion of already-retained memory records.

F3: The SDK exposes `Hindsight.delete_bank(bank_id)` and `Hindsight.delete_knowledge_document(bank_id, document_id)`. Generic Retain memories do not appear to expose a single-memory delete API in the inspected public methods.

F4: The application derives a deterministic document ID and operation ID in `backend/app/services/memory_sync_service.py:38-48`.

F5: The application persists outbox state in `HindsightMemoryLog`, reconciles on startup, and runs a 60-second retry worker in `backend/app/main.py:34-59`.

F6: Existing tests cover fake Cloud success/failure, visibility delay, concurrent outbox workers, operation retry, and process restart using SQLite in `backend/tests/test_phase3.py:783-1065`. They do not prove genuine Cloud/operation or database-outage behavior.

F7: Controlled credentials are loaded from root `.env`; test code must use environment-only overrides and must not copy or log secret values. The documented names are `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DATABASE`, `HINDSIGHT_BASE_URL`, `HINDSIGHT_API_KEY`, and `HINDSIGHT_BANK_ID` in `backend/app/config.py:42-55`.

## Decisions

D1 — **Settled:** Use a dedicated disposable Hindsight bank for every live test.

D2 — **Settled:** Generate one unique test bank ID and include `task4-supplemental`, a UTC timestamp, and a random suffix in every test document/tag/metadata identifier.

D3 — **Settled:** Cleanup Hindsight resources by deleting the entire disposable test bank with `Hindsight.delete_bank(test_bank_id)` after identity verification. Do not delete memories in `compliance-org-main`.

D4 — **Settled:** Treat `delete_knowledge_document` as unsupported for generic Retain memories and do not use it for cleanup.

D5 — **Settled:** Use a disposable Docker/local MySQL database instance and a dedicated test database. The main project database remains read-only and never receives the outage stop.

D6 — **Recommended:** For live Cloud operation failure/cancellation, first attempt SDK cancellation of a real operation that is still pending or processing. If it completes too quickly, report cancellation as unexerciseable and use a real service-unavailability test without inventing a Cloud failure state.

D7 — **Assumed:** The Hindsight service permits creation/deletion of a dedicated test bank. If it does not, cleanup shall leave no new production memory and the independent reviewer shall mark bank cleanup unverified.

D8 — **Unresolved:** Whether the installed Cloud account exposes a real non-cancellable/failed operation window. It resolves during execution; no failure state will be fabricated.

## Units

U1 — Prepare isolated identities.

- What changes: Create one disposable Hindsight bank ID and one disposable MySQL database/container. Record the IDs and timestamps outside application logs.
- What proves it: Both resources contain only test records; database host/port and bank ID are unique from production.
- Invariant: `compliance-org-main` and `compliance_audit_db` remain untouched.

U2 — Establish cleanup capability.

- What changes: Preflight `create_bank`, `list_documents`, `list_memories`, and `delete_bank` against the disposable bank.
- What proves it: A throwaway document is visible and the bank can be deleted completely.
- Invariant: Cleanup never targets the main bank and no `delete_knowledge_document` call is used for generic memories.

U3 — Test Cloud Retain and service visibility.

- What changes: Submit one async Retain with a deterministic `document_id` and `operation_id`, then poll operation status and Cloud document/memory visibility.
- What proves it: Each repeated submit reuses the same IDs and yields one matching document/memory.
- Invariant: Existing document/update mode and operation idempotency remain stable.

U4 — Test real MySQL unavailability after Cloud Retain.

- What changes: Queue and precommit the PENDING outbox, obtain a successful Cloud Retain, then stop only the disposable MySQL container or revoke only its test listener.
- What proves it: The MySQL status commit fails, while the local outbox record remains PENDING or FAILED recoverably and no second Cloud Retain is called.
- Invariant: Restore the database, run startup reconciliation or the 60-second worker, and observe `SYNCED` and `retained_at` without duplicate Cloud/document records.
- Required evidence: database status before, during, and after outage; operation ID; document ID; row status; timing.

U5 — Test real operation cancellation/failure.

- What changes: Create a real async retain in the disposable bank, observe pending/processing status, cancel it with `operations.cancel_operation`, then status-check and call `retry_operation`.
- What proves it: Cancelled/failed operations move to pending or retryable state and the same operation ID is reused.
- Invariant: No unrelated operation or bank is affected.
- If natural failure cannot be created safely, stop after controlled service-unavailability test and mark real failure unverified.

U6 — Test service unavailability and visibility delay.

- What changes: Run one application test process with a temporary invalid base URL or network denial for Hindsight only, then restore the real base URL.
- What proves it: The operation is added to the outbox, marked FAILED or PENDING according to the failure phase, retried with backoff, and reconciled once connectivity returns.
- Invariant: MySQL remains source of truth and a later success creates no duplicate document/memory.
- This is controlled service-unavailability evidence, not proof of an actual Hindsight provider outage.

U7 — Test temporary Recall visibility delay.

- What changes: Submit a real async Retain, poll Cloud document/memory and Recall for a fixed bounded interval, and retry with the same operation/document IDs.
- What proves it: Visibility may lag, but document-id reconciliation and operation-id reuse prevent duplicate Cloud records.
- Invariant: The test stops at a documented timeout and records no more than the first matching document.

U8 — Test cleanup and rollback.

- What changes: Verify test rows by exact bank/document/tag prefixes, delete the disposable test bank, stop test containers, drop the disposable test database, and remove test process environment overrides.
- What proves it: The test bank and database no longer exist and main-bank/main-database counts are unchanged.
- Invariant: No production bank, memory, database, credential, or log entry is deleted or altered.

## Final Gate

PASS requires:

- Disposable Hindsight bank and MySQL database confirmed separate.
- Preflight cleanup demonstrated only against the disposable bank.
- Cloud Retain + real MySQL outage passed without duplicate Cloud memory or lost outbox row.
- Backend restart and 60-second retry eventually reconcile `SYNCED`.
- Repeated/concurrent retry paths reuse one operation/document ID.
- Live Recall/Reflect plus controlled credential-shaped values do not expose secrets.
- Cancellation/retry, or the explicitly documented unexerciseable cancellation window, is reported honestly.
- Service-unavailability and visibility-delay behavior are distinguishable.
- Cleanup removed the disposable bank/database and left the main bank/database untouched.

FAIL if:

- Any cleanup target is not exact or reaches the main bank/database.
- A duplicate Cloud document/memory appears after repeated/concurrent retry.
- A PENDING/FAILED outbox row is lost after database restoration.
- The 60-second worker or startup reconciliation never converges to `SYNCED`.
- Recall/Reflect/log output exposes a controlled credential-shaped value.
- Migration or retry uses a mismatched operation/document ID.
- Any real outage damages unrelated data.

## Unverified

- SDK delete-bank behavior is inspected locally and must be proven against the Cloud account at execution.
- A real Hindsight operation cancellation window may be too short or unsupported.
- Real Hindsight provider outages cannot be induced without provider cooperation; use only application-level controlled unavailability.
- The plan does not prove Cloud-side memory cleanup if generic single-memory deletion is unsupported.
- Live database-outage and Cloud cancel tests require a disposable environment and credentials not available to this plan.
- Repository/commit freeze: the project has no `.git` metadata, so a branch commit cannot be made here; the plan can be reviewed as `SUPPLEMENTAL_VERIFICATION_PLAN.md` once the workspace state is named.
