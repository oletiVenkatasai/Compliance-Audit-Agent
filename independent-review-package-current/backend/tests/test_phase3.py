"""Phase 3 and Hindsight reliability regression tests."""

from datetime import date, datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
import json
import threading
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


@compiles(LONGTEXT, "sqlite")
def _compile_longtext_sqlite(_type, _compiler, **_kw):
    return "TEXT"

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

import app.database as database
from app.database import (
    Base,
    ensure_audit_finding_unique_index,
    ensure_hindsight_memory_log_columns,
    get_db,
)
from app.main import (
    MEMORY_SYNC_RETRY_INTERVAL_SECONDS,
    app,
    memory_sync_retry_worker,
    reconcile_pending_memories_on_startup,
)
from app.models import (
    AuditFinding,
    AuditProcessingStatus,
    AuditReport,
    Control,
    FindingLifecycleStatus,
    FindingReviewStatus,
    FindingSeverity,
    HindsightMemoryLog,
    MemorySyncStatus,
    PolicyVersionStatus,
    RemediationStatus,
)
from app.services import memory_sync_service
from app.services.hindsight_service import HindsightService, hindsight_service
from app.services.groq_service import groq_service
from app.services.memory_sync_service import (
    build_operation_id,
    queue_memory_event,
    retain_compliance_event,
    sync_memory_log,
)
from app.services.redaction_service import (
    REDACTED_PLACEHOLDER,
    contains_sensitive_credentials,
    redact_credentials,
    redact_mapping,
)


def _make_sqlite_session_factory():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return engine, sessionmaker(autocommit=False, autoflush=False, bind=engine)


class _FakeCloudStore:
    """In-memory Hindsight Cloud simulator tracking retains by document_id."""

    def __init__(self) -> None:
        self.documents: dict[str, list[dict]] = {}
        self.retain_calls: list[dict] = []
        self.recall_calls: list[dict] = []
        self.reflect_calls: list[dict] = []
        self.operation_retry_calls: list[str] = []
        self.operation_statuses: dict[str, str] = {}
        self.initial_operation_status = "completed"
        self.hide_documents = False
        self.fail_retain: bool = False

    def retain_memory(
        self,
        content: str,
        context: str | None = None,
        metadata: dict | None = None,
        document_id: str | None = None,
        tags: list[str] | None = None,
        update_mode: str | None = None,
        retain_async: bool = False,
        operation_id: str | None = None,
    ):
        safe_content = redact_credentials(content)
        safe_context = redact_credentials(context) if context else None
        safe_metadata = redact_mapping(metadata)

        if self.fail_retain:
            raise ConnectionError("Simulated Hindsight Cloud outage with gsk_FAKE_SECRET_123456")

        call = {
            "content": safe_content,
            "context": safe_context,
            "metadata": safe_metadata,
            "document_id": document_id,
            "tags": tags,
            "update_mode": update_mode,
            "retain_async": retain_async,
            "operation_id": operation_id,
        }
        self.retain_calls.append(call)
        doc_key = document_id or f"anon-{len(self.retain_calls)}"
        if retain_async and operation_id:
            if operation_id not in self.operation_statuses:
                self.operation_statuses[operation_id] = self.initial_operation_status
                self.documents[doc_key] = [call]
            return {"success": True, "operation_id": operation_id}
        if update_mode == "replace" or doc_key not in self.documents:
            self.documents[doc_key] = [call]
        else:
            self.documents[doc_key].append(call)
        return {"success": True, "document_id": doc_key}

    def document_exists(self, document_id: str) -> bool:
        if self.fail_retain:
            raise ConnectionError("Simulated Hindsight Cloud outage")
        if self.hide_documents:
            return False
        return document_id in self.documents

    def get_operation_status(self, operation_id: str):
        return SimpleNamespace(status=self.operation_statuses[operation_id])

    def retry_operation(self, operation_id: str):
        self.operation_retry_calls.append(operation_id)
        self.operation_statuses[operation_id] = "pending"
        return {"success": True, "operation_id": operation_id}

    def recall_memory(self, query: str, max_tokens: int = 4096, budget: str = "mid", tags=None):
        safe_query = redact_credentials(query)
        self.recall_calls.append({
            "query": safe_query,
            "max_tokens": max_tokens,
            "budget": budget,
            "tags": tags,
        })
        return {"results": [{"text": doc[0]["content"], "document_id": k} for k, doc in self.documents.items()]}

    def reflect_memory(self, query: str, context: str | None = None):
        safe_query = redact_credentials(query)
        safe_context = redact_credentials(context) if context else None
        self.reflect_calls.append({"query": safe_query, "context": safe_context})
        return {"text": f"Reflected across {len(self.documents)} memory document(s).", "based_on": []}


def _install_fake_cloud(monkeypatch, store: _FakeCloudStore) -> None:
    monkeypatch.setattr(type(hindsight_service), "is_configured", property(lambda _self: True))
    monkeypatch.setattr(hindsight_service, "retain_memory", store.retain_memory)
    monkeypatch.setattr(hindsight_service, "document_exists", store.document_exists)
    monkeypatch.setattr(hindsight_service, "get_operation_status", store.get_operation_status)
    monkeypatch.setattr(hindsight_service, "retry_operation", store.retry_operation)
    monkeypatch.setattr(hindsight_service, "recall_memory", store.recall_memory)
    monkeypatch.setattr(hindsight_service, "reflect_memory", store.reflect_memory)


def test_openapi_exposes_phase3_routes():
    paths = app.openapi()["paths"]
    for expected in (
        "/api/policies",
        "/api/policies/{policy_id}/versions",
        "/api/policies/{policy_id}/compare",
        "/api/policies/{policy_id}/versions/{version_id}/approve",
        "/api/remediations",
        "/api/remediations/{task_id}/complete",
        "/api/memory/retain",
        "/api/memory/recall",
        "/api/memory/reflect",
        "/api/memory/logs",
        "/api/memory/retry-pending",
    ):
        assert expected in paths, f"Missing route: {expected}"


def test_credential_redaction_scrubs_secrets_and_metadata():
    raw = (
        "GROQ_API_KEY=gsk_test_999999999999 "
        "HINDSIGHT_API_KEY=hsk_live_secretvalue123 "
        "mysql+pymysql://root:SuperSecretPass99@localhost:3306/db "
        "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9 "
        'password="multi word secret pass" '
        "-----BEGIN RSA PRIVATE KEY-----\nMIIBOgIBAAJ\n-----END RSA PRIVATE KEY-----"
    )
    redacted = redact_credentials(raw)
    assert "gsk_test_999999999999" not in redacted
    assert "hsk_live_secretvalue123" not in redacted
    assert "SuperSecretPass99" not in redacted
    assert "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" not in redacted
    assert "multi word secret pass" not in redacted
    assert "MIIBOgIBAAJ" not in redacted
    assert REDACTED_PLACEHOLDER in redacted
    assert contains_sensitive_credentials(raw) is True
    assert contains_sensitive_credentials(redacted) is False

    meta = redact_mapping({"api_key": "secret_val", "owner": "SecOps", "notes": "token=sk-proj-abcdef12345678"})
    assert meta == {
        "api_key": REDACTED_PLACEHOLDER,
        "owner": "SecOps",
        "notes": f"token={REDACTED_PLACEHOLDER}",
    }


def test_recall_and_reflect_redact_credentials_in_persisted_responses(monkeypatch):
    stored_secrets = (
        "gsk_storedtoken_1234567890",
        "refresh_token=refresh_secret_12345",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyIn0.c2lnbmF0dXJl",
    )
    raw_recall = {
        "results": [
            {
                "text": f"Old memory contains {stored_secrets[0]} and {stored_secrets[1]}",
                "metadata": {
                    "api_key": stored_secrets[0],
                    "nested": [{"authorization": f"Bearer {stored_secrets[0]}"}],
                },
            }
        ]
    }
    raw_reflect = {
        "text": f"Repeated finding referenced {stored_secrets[2]}",
        "based_on": {
            "token": stored_secrets[1],
            "memories": [{"text": stored_secrets[0]}],
        },
    }
    monkeypatch.setattr(type(hindsight_service), "is_configured", property(lambda _self: True))
    monkeypatch.setattr(hindsight_service, "recall_memory", lambda **_kwargs: raw_recall)
    monkeypatch.setattr(hindsight_service, "reflect_memory", lambda **_kwargs: raw_reflect)

    client = TestClient(app)
    recall = client.post("/api/memory/recall", json={"query": "recall history"})
    reflect = client.post("/api/memory/reflect", json={"query": "reflect history"})

    assert recall.status_code == 200
    assert reflect.status_code == 200
    for secret in stored_secrets:
        assert secret not in recall.text
        assert secret not in reflect.text
    assert REDACTED_PLACEHOLDER in recall.text
    assert REDACTED_PLACEHOLDER in reflect.text


def test_health_check_redacts_controlled_groq_and_mysql_exception_tokens(monkeypatch):
    secret_token = "gsk_healthtest_1234567890"
    exception_text = (
        f"provider rejected token=refresh_secret_12345; "
        f"Authorization: Bearer {secret_token}"
    )

    class _FailingModels:
        def list(self):
            raise RuntimeError(exception_text)

    class _FailingGroqClient:
        models = _FailingModels()

    monkeypatch.setattr(type(groq_service), "is_configured", property(lambda _self: True))
    monkeypatch.setattr(groq_service, "_get_client", lambda: _FailingGroqClient())
    groq_result = groq_service.check_status(live=True)

    class _FailingEngine:
        def connect(self):
            raise RuntimeError(exception_text)

    monkeypatch.setattr(database, "engine", _FailingEngine())
    mysql_result = database.verify_mysql_connection()

    assert secret_token not in str(groq_result)
    assert "refresh_secret_12345" not in str(groq_result)
    assert REDACTED_PLACEHOLDER in str(groq_result)
    assert secret_token not in str(mysql_result)
    assert "refresh_secret_12345" not in str(mysql_result)
    assert REDACTED_PLACEHOLDER in str(mysql_result)


def test_hindsight_event_key_migration_removes_duplicate_index_and_keeps_uniqueness():
    engine, _session_factory = _make_sqlite_session_factory()
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE UNIQUE INDEX uq_hindsight_event_key "
                "ON hindsight_memory_log (event_key)"
            )
        )

    ensure_hindsight_memory_log_columns(engine)
    indexes = inspect(engine).get_indexes("hindsight_memory_log")
    unique_event_key_indexes = [
        index
        for index in indexes
        if index["unique"] and index["column_names"] == ["event_key"]
    ]
    assert len(unique_event_key_indexes) == 1

    row = {
        "bank_id": "test-bank",
        "entity_type": "audit_finding",
        "entity_id": 1,
        "event_key": "audit_finding:1:validated",
        "document_id": "first-doc",
        "sync_status": "PENDING",
        "event_summary": "test event",
        "retry_count": 0,
        "is_demo_data": False,
        "created_at": datetime.now(timezone.utc),
    }
    with engine.begin() as connection:
        connection.execute(HindsightMemoryLog.__table__.insert().values(**row))
        with pytest.raises(IntegrityError):
            connection.execute(
                HindsightMemoryLog.__table__.insert().values(
                    **{**row, "entity_id": 2, "document_id": "second-doc"}
                )
            )
    engine.dispose()


def test_hindsight_migration_reconciles_duplicate_non_null_event_keys():
    engine, _session_factory = _make_sqlite_session_factory()
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE hindsight_memory_log"))
        connection.execute(text(
            "CREATE TABLE hindsight_memory_log ("
            "id INTEGER PRIMARY KEY, bank_id VARCHAR(100) NOT NULL, "
            "entity_type VARCHAR(50) NOT NULL, entity_id INTEGER NOT NULL, "
            "event_key VARCHAR(160), document_id VARCHAR(160), "
            "operation_id VARCHAR(64), sync_status VARCHAR(20) NOT NULL, "
            "event_summary TEXT NOT NULL, payload_context VARCHAR(255), "
            "payload_metadata TEXT, payload_tags TEXT, retry_count INTEGER NOT NULL, "
            "last_attempt_at DATETIME, next_retry_at DATETIME, last_error TEXT, "
            "retained_at DATETIME, is_demo_data BOOLEAN NOT NULL, created_at DATETIME"
            ")"
        ))
        connection.execute(
            text(
                "INSERT INTO hindsight_memory_log "
                "(bank_id, entity_type, entity_id, event_key, document_id, operation_id, "
                "sync_status, event_summary, retry_count, is_demo_data, created_at) "
                "VALUES (:bank_id, :entity_type, :entity_id, :event_key, :document_id, "
                ":operation_id, :sync_status, :event_summary, :retry_count, "
                ":is_demo_data, :created_at)"
            ),
            [
                {
                    "bank_id": "test-bank",
                    "entity_type": "audit_finding",
                    "entity_id": 501,
                    "event_key": "audit_finding:501:validated",
                    "document_id": "legacy-document",
                    "operation_id": None,
                    "sync_status": "PENDING",
                    "event_summary": "Legacy pending copy",
                    "retry_count": 0,
                    "is_demo_data": False,
                    "created_at": datetime.now(timezone.utc),
                },
                {
                    "bank_id": "test-bank",
                    "entity_type": "audit_finding",
                    "entity_id": 501,
                    "event_key": "audit_finding:501:validated",
                    "document_id": "cloud-document",
                    "operation_id": "operation-501",
                    "sync_status": "SYNCED",
                    "event_summary": "Synced valid copy",
                    "retry_count": 1,
                    "is_demo_data": False,
                    "created_at": datetime.now(timezone.utc),
                },
            ],
        )

    ensure_hindsight_memory_log_columns(engine)
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with SessionFactory() as db:
        models = list(db.scalars(select(HindsightMemoryLog).order_by(HindsightMemoryLog.id)).all())
        assert len(models) >= 1
        synced = [row for row in models if row.sync_status == MemorySyncStatus.SYNCED]
        assert len(synced) == 1
        assert synced[0].document_id == "cloud-document"
        assert synced[0].operation_id == "operation-501"
    engine.dispose()


def test_audit_finding_migration_reconciles_duplicate_codes_safely():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE audit_findings ("
            "id INTEGER PRIMARY KEY, audit_report_id INTEGER NOT NULL, "
            "requirement_id INTEGER, control_id INTEGER, "
            "finding_code VARCHAR(64) NOT NULL, title VARCHAR(255) NOT NULL, "
            "description TEXT NOT NULL, severity VARCHAR(20) NOT NULL, "
            "source_page INTEGER, source_excerpt TEXT, extracted_by_ai BOOLEAN NOT NULL, "
            "review_status VARCHAR(20) NOT NULL, validated_by VARCHAR(120), "
            "validated_at DATETIME, status VARCHAR(20) NOT NULL, "
            "is_demo_data BOOLEAN NOT NULL, created_at DATETIME"
            ")"
        ))
        connection.execute(
            text(
                "INSERT INTO audit_findings "
                "(audit_report_id, finding_code, title, description, severity, "
                "extracted_by_ai, review_status, status, is_demo_data) "
                "VALUES (1, 'report-ai-001', :title, :description, :severity, "
                "1, :review_status, 'OPEN', 0)"
            ),
            [
                {
                    "title": "Pending copy",
                    "description": "Pending evidence",
                    "severity": "MEDIUM",
                    "review_status": "PENDING_REVIEW",
                },
                {
                    "title": "Validated copy",
                    "description": "Validated evidence",
                    "severity": "HIGH",
                    "review_status": "VALIDATED",
                },
            ],
        )
        connection.execute(text(
            "UPDATE audit_findings SET validated_by = 'Reviewer' "
            "WHERE review_status = 'VALIDATED'"
        ))

    ensure_audit_finding_unique_index(engine)
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with SessionFactory() as db:
        rows = list(
            db.scalars(
                select(AuditFinding).where(
                    AuditFinding.audit_report_id == 1
                )
            ).all()
        )
        assert len(rows) == 1
        assert rows[0].title == "Validated copy"
        assert rows[0].review_status == FindingReviewStatus.VALIDATED
    engine.dispose()


def test_outbox_enqueue_recovers_from_concurrent_unique_conflict(monkeypatch):
    _engine, SessionFactory = _make_sqlite_session_factory()
    with SessionFactory() as db:
        original, _ = queue_memory_event(
            db,
            entity_type="audit_finding",
            entity_id=990,
            action="validated",
            content="Original event.",
        )
        original_id = original.id

        real_scalar = db.scalar
        return_absent_once = True

        def simulate_racing_insert(statement, *args, **kwargs):
            nonlocal return_absent_once
            if return_absent_once and "event_key" in str(statement):
                return_absent_once = False
                return None
            return real_scalar(statement, *args, **kwargs)

        monkeypatch.setattr(db, "scalar", simulate_racing_insert)
        recovered, already_existed = queue_memory_event(
            db,
            entity_type="audit_finding",
            entity_id=990,
            action="validated",
            content="Racing event.",
        )

        assert already_existed is True
        assert recovered.id == original_id
        assert len(list(db.scalars(select(HindsightMemoryLog)).all())) == 1


def test_credential_redaction_covers_hindsight_tags_and_persisted_event_identifiers(monkeypatch):
    _engine, SessionFactory = _make_sqlite_session_factory()
    store = _FakeCloudStore()
    _install_fake_cloud(monkeypatch, store)
    secret_tag = "gsk_tagsecret_1234567890"
    secret_action = "token=sk-proj-actionsecret123456"

    with SessionFactory() as db:
        log, _ = queue_memory_event(
            db,
            entity_type="audit_finding",
            entity_id=80,
            action=secret_action,
            content="Approved finding with safe evidence.",
            tags=[secret_tag],
        )
        assert secret_action not in log.event_key
        assert "actionsecret123456" not in log.document_id
        assert secret_tag not in (log.payload_tags or "")
        assert secret_action not in (log.entity_type or "")
        synced, outcome = sync_memory_log(db, log)
        assert outcome == "synced"
        assert synced.sync_status == MemorySyncStatus.SYNCED

    assert secret_tag not in store.retain_calls[0]["tags"]
    assert REDACTED_PLACEHOLDER in store.retain_calls[0]["tags"][0]

    captured_recall: dict = {}

    class _FakeClient:
        def recall(self, **kwargs):
            captured_recall.update(kwargs)
            return {"results": []}

        def close(self):
            pass

    monkeypatch.setattr(hindsight_service, "_get_client", lambda: _FakeClient())
    HindsightService.recall_memory(
        hindsight_service,
        query="Find approved findings",
        tags=[secret_tag],
    )
    assert secret_tag not in captured_recall["tags"]
    assert REDACTED_PLACEHOLDER in captured_recall["tags"][0]


def test_memory_sync_retry_worker_retries_while_application_remains_running(monkeypatch):
    stop_event = threading.Event()
    attempts: list[str] = []

    def run_reconciliation():
        attempts.append("attempt")
        if len(attempts) == 2:
            stop_event.set()

    monkeypatch.setattr("app.main.reconcile_pending_memories_on_startup", run_reconciliation)
    memory_sync_retry_worker(stop_event, interval_seconds=0)

    assert len(attempts) == 2


def test_retry_processing_skips_future_backoff_and_processes_due_pending_and_failed_logs(
    monkeypatch,
):
    _engine, SessionFactory = _make_sqlite_session_factory()
    store = _FakeCloudStore()
    store.initial_operation_status = "processing"
    _install_fake_cloud(monkeypatch, store)

    with SessionFactory() as db:
        pending_log, _ = queue_memory_event(
            db,
            entity_type="audit_finding",
            entity_id=781,
            action="validated",
            content="Pending retry test event.",
        )
        pending_log, outcome = sync_memory_log(db, pending_log)
        assert outcome == "pending_operation"
        store.operation_statuses[pending_log.operation_id] = "completed"
        pending_log.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()

        store.fail_retain = True
        failed_log, _ = queue_memory_event(
            db,
            entity_type="audit_finding",
            entity_id=782,
            action="validated",
            content="Failed retry test event.",
        )
        failed_log, outcome = sync_memory_log(db, failed_log)
        assert outcome == "failed"
        failed_log.next_retry_at = datetime.now(timezone.utc) + timedelta(hours=1)
        db.commit()

        store.fail_retain = False
        store.initial_operation_status = "completed"
        store.hide_documents = True
        summary = memory_sync_service.process_pending_memory_logs(
            db, limit=10, include_future_backoff=False
        )
        assert summary == {
            "processed": 1,
            "reconciled": 0,
            "synced": 1,
            "failed": 0,
            "skipped": 0,
        }
        assert failed_log.sync_status == MemorySyncStatus.FAILED

        failed_log.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
        summary = memory_sync_service.process_pending_memory_logs(
            db, limit=10, include_future_backoff=False
        )
        assert summary == {
            "processed": 1,
            "reconciled": 0,
            "synced": 1,
            "failed": 0,
            "skipped": 0,
        }
        assert failed_log.sync_status == MemorySyncStatus.SYNCED

    assert MEMORY_SYNC_RETRY_INTERVAL_SECONDS == 60
    assert len(store.documents) == 2


def test_policy_version_comparison_and_approval_flow(monkeypatch):
    _engine, SessionFactory = _make_sqlite_session_factory()
    store = _FakeCloudStore()
    _install_fake_cloud(monkeypatch, store)

    def override_db():
        db = SessionFactory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)
        p_resp = client.post(
            "/api/policies",
            json={"policy_code": "POL-ACC-01", "title": "Access Policy", "owner": "CISO"},
        )
        assert p_resp.status_code == 201
        policy_id = p_resp.json()["id"]

        v1 = client.post(
            f"/api/policies/{policy_id}/versions",
            json={"version_number": "1.0", "extracted_text": "Line 1: Review access quarterly."},
        )
        assert v1.status_code == 201
        v1_id = v1.json()["id"]

        app1 = client.post(
            f"/api/policies/{policy_id}/versions/{v1_id}/approve",
            json={"approved_by": "Compliance Lead", "effective_date": "2026-01-01"},
        )
        assert app1.status_code == 200
        assert app1.json()["approved_version"]["review_status"] == PolicyVersionStatus.APPROVED.value

        v2 = client.post(
            f"/api/policies/{policy_id}/versions",
            json={
                "version_number": "2.0",
                "extracted_text": "Line 1: Review access quarterly.\nLine 2: Waivers require VP sign-off.",
            },
        )
        assert v2.status_code == 201
        v2_id = v2.json()["id"]
        assert "+1 line(s) added" in (v2.json()["diff_summary"] or "")

        cmp_resp = client.get(
            f"/api/policies/{policy_id}/compare",
            params={"from_version_id": v1_id, "to_version_id": v2_id},
        )
        assert cmp_resp.status_code == 200
        cmp_data = cmp_resp.json()
        assert cmp_data["added_lines"] == 1
        assert cmp_data["removed_lines"] == 0
        assert "Waivers require VP sign-off." in cmp_data["unified_diff"]

        app2 = client.post(
            f"/api/policies/{policy_id}/versions/{v2_id}/approve",
            json={"approved_by": "VP Security", "approval_notes": "Approved with GROQ_API_KEY=gsk_1234567890"},
        )
        assert app2.status_code == 200
        assert app2.json()["policy"]["current_version_id"] == v2_id
        assert app2.json()["memory_sync_status"] == MemorySyncStatus.SYNCED.value

        versions = client.get(f"/api/policies/{policy_id}/versions").json()
        statuses = {v["version_number"]: v["review_status"] for v in versions}
        assert statuses["1.0"] == PolicyVersionStatus.SUPERSEDED.value
        assert statuses["2.0"] == PolicyVersionStatus.APPROVED.value

        # Verify credential redaction in Cloud memory
        assert len(store.retain_calls) == 2
        assert "gsk_1234567890" not in store.retain_calls[-1]["content"]
        assert REDACTED_PLACEHOLDER in store.retain_calls[-1]["content"]
    finally:
        app.dependency_overrides.clear()


def test_remediation_completion_is_idempotent_and_retains_once(monkeypatch):
    _engine, SessionFactory = _make_sqlite_session_factory()
    store = _FakeCloudStore()
    _install_fake_cloud(monkeypatch, store)

    with SessionFactory() as db:
        report = AuditReport(title="Q4 Audit", auditor_name="Auditor", audit_date=date(2026, 12, 1))
        db.add(report)
        db.flush()
        finding = AuditFinding(
            audit_report_id=report.id,
            finding_code="FND-100",
            title="Missing MFA",
            description="Admin account lacked MFA.",
            severity=FindingSeverity.HIGH,
            review_status=FindingReviewStatus.VALIDATED,
            status=FindingLifecycleStatus.OPEN,
        )
        db.add(finding)
        db.commit()
        finding_id = finding.id

    def override_db():
        db = SessionFactory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)
        rem_resp = client.post(
            "/api/remediations",
            json={
                "finding_id": finding_id,
                "title": "Enforce MFA",
                "action_plan": "Enable hardware MFA for all admin users.",
                "assignee": "IAM Team",
            },
        )
        assert rem_resp.status_code == 201
        task_id = rem_resp.json()["id"]

        first_complete = client.post(
            f"/api/remediations/{task_id}/complete",
            json={"completed_by": "IAM Lead", "completion_notes": "Enabled and verified."},
        )
        assert first_complete.status_code == 200
        first_body = first_complete.json()
        assert first_body["already_completed"] is False
        assert first_body["remediation"]["status"] == RemediationStatus.COMPLETED.value
        assert first_body["memory_sync_status"] == MemorySyncStatus.SYNCED.value
        completed_at = first_body["remediation"]["completed_at"]

        second_complete = client.post(
            f"/api/remediations/{task_id}/complete",
            json={"completed_by": "IAM Lead", "completion_notes": "Duplicate click."},
        )
        assert second_complete.status_code == 200
        second_body = second_complete.json()
        assert second_body["already_completed"] is True
        assert second_body["remediation"]["completed_at"] == completed_at
        assert len(store.retain_calls) == 1
    finally:
        app.dependency_overrides.clear()


def test_cloud_success_local_log_failure_reproduces_and_reconciles_without_duplicates(monkeypatch):
    """Reproduce Cloud Retain succeeding while post-retain local MySQL commit fails,
    then verify reconciliation recovers to SYNCED without re-calling Cloud Retain.
    """
    _engine, SessionFactory = _make_sqlite_session_factory()
    store = _FakeCloudStore()
    _install_fake_cloud(monkeypatch, store)

    with SessionFactory() as db:
        log, existed = queue_memory_event(
            db,
            entity_type="audit_finding",
            entity_id=77,
            action="validated",
            content="Validated finding FND-077: Rotate token=sk-proj-secretvalue987654",
            context="audit_finding_validation:FND-077",
            metadata={"finding_code": "FND-077"},
            tags=["audit_finding"],
        )
        assert existed is False
        assert log.sync_status == MemorySyncStatus.PENDING
        doc_id = log.document_id

        # Simulate local MySQL commit failure right after Cloud Retain succeeds
        real_commit = db.commit
        commit_calls = {"count": 0}

        def failing_post_cloud_commit():
            commit_calls["count"] += 1
            if commit_calls["count"] == 2:
                raise RuntimeError("Simulated MySQL lock timeout on status update")
            real_commit()

        monkeypatch.setattr(db, "commit", failing_post_cloud_commit)
        updated, outcome = sync_memory_log(db, log)
        monkeypatch.setattr(db, "commit", real_commit)

        assert commit_calls["count"] == 2
        assert outcome == "local_commit_failed"
        assert updated.sync_status == MemorySyncStatus.PENDING
        # Cloud DID receive the single retain call (with redacted secret)
        assert len(store.retain_calls) == 1
        assert store.retain_calls[0]["retain_async"] is True
        assert store.retain_calls[0]["operation_id"] == build_operation_id(
            log.bank_id, log.event_key
        )
        assert doc_id in store.documents
        assert "sk-proj-secretvalue987654" not in store.documents[doc_id][0]["content"]

    # Simulate application startup using its recovery entry point and a fresh session.
    monkeypatch.setattr("app.main.SessionLocal", SessionFactory)
    summary = reconcile_pending_memories_on_startup()
    assert summary == {"processed": 1, "reconciled": 1, "synced": 0, "failed": 0, "skipped": 0}

    # Crucial: Cloud retain was NOT called a second time!
    assert len(store.retain_calls) == 1
    assert len(store.documents[doc_id]) == 1

    with SessionFactory() as restarted_db:
        persisted = restarted_db.scalar(
            select(HindsightMemoryLog).where(HindsightMemoryLog.document_id == doc_id)
        )
        assert persisted is not None
        assert persisted.sync_status == MemorySyncStatus.SYNCED
        assert persisted.retained_at is not None

        # Calling retain_compliance_event again for the same event must be a no-op
        noop_log = retain_compliance_event(
            restarted_db,
            entity_type="audit_finding",
            entity_id=77,
            action="validated",
            content="Duplicate attempt",
        )
        assert noop_log.id == persisted.id
        assert len(store.retain_calls) == 1


def test_persistent_outbox_recovers_in_a_fresh_backend_process(tmp_path):
    database_path = tmp_path / "restart-recovery.db"
    database_url = f"sqlite:///{database_path.as_posix()}"
    engine = create_engine(database_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with SessionFactory() as db:
        log, _ = queue_memory_event(
            db,
            entity_type="audit_finding",
            entity_id=779,
            action="validated",
            content="Process restart recovery test event.",
        )
        log_id = log.id
        document_id = log.document_id

    startup_script = """
import json
import sys
from sqlalchemy import create_engine
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

@compiles(LONGTEXT, "sqlite")
def compile_longtext_sqlite(_type, _compiler, **_kw):
    return "TEXT"

from app.database import Base
import app.main as main
from app.services.hindsight_service import hindsight_service

engine = create_engine(sys.argv[1], connect_args={"check_same_thread": False})
Base.metadata.create_all(bind=engine)
main.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
type(hindsight_service).is_configured = property(lambda _self: True)
hindsight_service.document_exists = lambda document_id: document_id == sys.argv[2]
print(json.dumps(main.reconcile_pending_memories_on_startup()))
"""
    result = subprocess.run(
        [sys.executable, "-c", startup_script, database_url, document_id],
        cwd=PROJECT_ROOT / "backend",
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == {
        "processed": 1,
        "reconciled": 1,
        "synced": 0,
        "failed": 0,
        "skipped": 0,
    }

    with SessionFactory() as db:
        recovered = db.get(HindsightMemoryLog, log_id)
        assert recovered is not None
        assert recovered.sync_status == MemorySyncStatus.SYNCED

    engine.dispose()


def test_async_retry_reuses_operation_id_when_cloud_document_is_not_visible(monkeypatch):
    _engine, SessionFactory = _make_sqlite_session_factory()
    store = _FakeCloudStore()
    store.initial_operation_status = "processing"
    store.hide_documents = True
    _install_fake_cloud(monkeypatch, store)

    with SessionFactory() as db:
        log, _ = queue_memory_event(
            db,
            entity_type="audit_finding",
            entity_id=78,
            action="validated",
            content="Validated finding FND-078.",
        )
        log, outcome = sync_memory_log(db, log)
        assert outcome == "pending_operation"
        assert log.sync_status == MemorySyncStatus.PENDING
        operation_id = log.operation_id
        doc_id = log.document_id
        assert len(store.retain_calls) == 1

        # A retry cannot discover the Cloud document yet, so it resubmits the same
        # async operation ID; Hindsight deduplicates it instead of creating a memory.
        store.operation_statuses[operation_id] = "completed"
        log, outcome = sync_memory_log(db, log, check_cloud_first=True)
        assert outcome == "synced"
        assert log.sync_status == MemorySyncStatus.SYNCED

        assert len(store.retain_calls) == 2
        assert [call["operation_id"] for call in store.retain_calls] == [
            operation_id,
            operation_id,
        ]
        assert all(call["retain_async"] for call in store.retain_calls)
        assert len(store.documents[doc_id]) == 1


def test_concurrent_outbox_workers_reuse_operation_id_without_duplicate_memories(
    monkeypatch, tmp_path
):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'concurrent-outbox.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    store = _FakeCloudStore()
    _install_fake_cloud(monkeypatch, store)

    original_document_exists = store.document_exists
    document_check_barrier = threading.Barrier(2)

    def synchronized_document_exists(document_id: str) -> bool:
        exists = original_document_exists(document_id)
        document_check_barrier.wait(timeout=5)
        return exists

    original_retain = store.retain_memory
    retain_lock = threading.Lock()
    retain_barrier = threading.Barrier(2)

    def synchronized_retain(*args, **kwargs):
        retain_barrier.wait(timeout=5)
        with retain_lock:
            return original_retain(*args, **kwargs)

    monkeypatch.setattr(hindsight_service, "document_exists", synchronized_document_exists)
    monkeypatch.setattr(hindsight_service, "retain_memory", synchronized_retain)

    with SessionFactory() as db:
        log, _ = queue_memory_event(
            db,
            entity_type="audit_finding",
            entity_id=780,
            action="validated",
            content="Concurrent validation test event.",
        )
        log_id = log.id
        document_id = log.document_id

    def process_in_separate_session():
        with SessionFactory() as db:
            return memory_sync_service.process_pending_memory_logs(
                db, limit=1, include_future_backoff=True
            )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _index: process_in_separate_session(), range(2)))

    assert all(result["processed"] == 1 for result in results)
    assert len(store.retain_calls) == 2
    operation_ids = {call["operation_id"] for call in store.retain_calls}
    assert operation_ids == {build_operation_id(log.bank_id, log.event_key)}
    assert all(call["retain_async"] for call in store.retain_calls)
    assert len(store.documents[document_id]) == 1

    with SessionFactory() as db:
        logs = list(db.scalars(select(HindsightMemoryLog)).all())
        assert len(logs) == 1
        assert logs[0].id == log_id
        assert logs[0].sync_status == MemorySyncStatus.SYNCED

    engine.dispose()


def test_failed_async_operation_uses_cloud_retry_endpoint(monkeypatch):
    _engine, SessionFactory = _make_sqlite_session_factory()
    store = _FakeCloudStore()
    store.initial_operation_status = "failed"
    store.hide_documents = True
    _install_fake_cloud(monkeypatch, store)

    with SessionFactory() as db:
        log, _ = queue_memory_event(
            db,
            entity_type="audit_finding",
            entity_id=79,
            action="validated",
            content="Validated finding FND-079.",
        )
        log, outcome = sync_memory_log(db, log)
        operation_id = log.operation_id
        doc_id = log.document_id

        assert outcome == "pending_operation"
        assert store.operation_retry_calls == [operation_id]
        assert store.operation_statuses[operation_id] == "pending"

        store.operation_statuses[operation_id] = "completed"
        log, outcome = sync_memory_log(db, log, check_cloud_first=True)
        assert outcome == "synced"
        assert log.sync_status == MemorySyncStatus.SYNCED
        assert len(store.retain_calls) == 2
        assert all(call["operation_id"] == operation_id for call in store.retain_calls)
        assert len(store.documents[doc_id]) == 1


def test_hindsight_outage_never_blocks_compliance_and_recovers_after_restart(monkeypatch):
    _engine, SessionFactory = _make_sqlite_session_factory()
    store = _FakeCloudStore()
    store.fail_retain = True
    _install_fake_cloud(monkeypatch, store)

    with SessionFactory() as db:
        report = AuditReport(title="Outage Audit", auditor_name="QA", audit_date=date(2026, 12, 2))
        db.add(report)
        db.flush()
        finding = AuditFinding(
            audit_report_id=report.id,
            finding_code="FND-OUTAGE",
            title="Unencrypted backup",
            description="Backup lacked KMS encryption.",
            severity=FindingSeverity.CRITICAL,
            extracted_by_ai=True,
            review_status=FindingReviewStatus.PENDING_REVIEW,
        )
        control = Control(
            control_code="CTRL-ENC-01",
            name="Backup Encryption",
            description="Encrypt backups.",
            owner="Infra",
        )
        db.add_all([finding, control])
        db.commit()
        finding_id = finding.id
        control_id = control.id

    def override_db():
        db = SessionFactory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)

        # Compliance workflows must succeed even while Hindsight Cloud is down
        decide_resp = client.post(
            f"/api/review/findings/{finding_id}/decision",
            json={"decision": "VALIDATED", "validated_by": "Compliance Officer"},
        )
        assert decide_resp.status_code == 200
        assert decide_resp.json()["review_status"] == FindingReviewStatus.VALIDATED.value

        test_resp = client.post(
            f"/api/controls/{control_id}/tests",
            json={
                "tested_by": "SecOps",
                "test_date": "2026-12-02",
                "result": "FAIL",
                "notes": "Key check failed",
            },
        )
        assert test_resp.status_code == 201

        logs_resp = client.get("/api/memory/logs", params={"sync_status": "FAILED"})
        assert logs_resp.status_code == 200
        failed_logs = logs_resp.json()
        assert len(failed_logs) == 2
        for entry in failed_logs:
            assert entry["retry_count"] == 1
            assert entry["next_retry_at"] is not None
            assert "gsk_FAKE_SECRET_123456" not in (entry["last_error"] or "")
            assert REDACTED_PLACEHOLDER in (entry["last_error"] or "")

        # Cloud recovers; simulate restart retry via /api/memory/retry-pending
        store.fail_retain = False
        retry_resp = client.post("/api/memory/retry-pending", params={"include_future_backoff": True})
        assert retry_resp.status_code == 200
        assert retry_resp.json() == {
            "processed": 2,
            "reconciled": 0,
            "synced": 2,
            "failed": 0,
            "skipped": 0,
        }

        # Verify Recall & Reflect work and respect redaction
        recall_resp = client.post(
            "/api/memory/recall",
            json={"query": "Unencrypted backup PASSWORD=mysecret"},
        )
        assert recall_resp.status_code == 200
        assert len(recall_resp.json()["results"]) == 2
        assert "mysecret" not in store.recall_calls[0]["query"]

        reflect_resp = client.post(
            "/api/memory/reflect",
            json={"query": "Summarize recurring encryption findings"},
        )
        assert reflect_resp.status_code == 200
        assert "2 memory document(s)" in reflect_resp.json()["text"]
    finally:
        app.dependency_overrides.clear()


def test_rejected_finding_is_not_retained_to_hindsight(monkeypatch):
    _engine, SessionFactory = _make_sqlite_session_factory()
    store = _FakeCloudStore()
    _install_fake_cloud(monkeypatch, store)

    with SessionFactory() as db:
        report = AuditReport(title="Reject Audit", auditor_name="QA", audit_date=date(2026, 12, 3))
        db.add(report)
        db.flush()
        finding = AuditFinding(
            audit_report_id=report.id,
            finding_code="FND-REJECT",
            title="False positive",
            description="Not an actual gap.",
            severity=FindingSeverity.LOW,
            extracted_by_ai=True,
            review_status=FindingReviewStatus.PENDING_REVIEW,
        )
        db.add(finding)
        db.commit()
        finding_id = finding.id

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
            f"/api/review/findings/{finding_id}/decision",
            json={"decision": "REJECTED", "validated_by": "Reviewer"},
        )
        assert resp.status_code == 200
        assert resp.json()["review_status"] == FindingReviewStatus.REJECTED.value
        assert len(store.retain_calls) == 0
        assert client.get("/api/memory/logs").json() == []
    finally:
        app.dependency_overrides.clear()


def test_hindsight_service_enforces_redaction_and_replace_mode(monkeypatch):
    captured: list[dict] = []

    class _FakeClient:
        def retain(self, **kwargs):
            captured.append(("retain", kwargs))
            return {"success": True}

        def recall(self, **kwargs):
            captured.append(("recall", kwargs))
            return {"results": []}

        def reflect(self, **kwargs):
            captured.append(("reflect", kwargs))
            return {"text": "ok", "based_on": []}

        def close(self):
            pass

    monkeypatch.setattr(type(hindsight_service), "is_configured", property(lambda _self: True))
    monkeypatch.setattr(hindsight_service, "_get_client", lambda: _FakeClient())

    hindsight_service.retain_memory(
        content="Control note with HINDSIGHT_API_KEY=hsk_secret_abcdef",
        context="ctx MYSQL_PASSWORD=pw123",
        metadata={"api_key": "secret_xyz", "control": "CTRL-1"},
        document_id="caa-test-doc-1",
        update_mode="replace",
    )
    hindsight_service.recall_memory(query="Find Bearer my_jwt_token_value")
    hindsight_service.reflect_memory(query="Reflect", context="token=gsk_test_123456")

    assert len(captured) == 3
    _, retain_kw = captured[0]
    assert "hsk_secret_abcdef" not in retain_kw["content"]
    assert "pw123" not in retain_kw["context"]
    assert retain_kw["metadata"]["api_key"] == REDACTED_PLACEHOLDER
    assert retain_kw["document_id"] == "caa-test-doc-1"
    assert retain_kw["update_mode"] == "replace"

    _, recall_kw = captured[1]
    assert "my_jwt_token_value" not in recall_kw["query"]

    _, reflect_kw = captured[2]
    assert "gsk_test_123456" not in reflect_kw["context"]
