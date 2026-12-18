from __future__ import annotations

from unittest.mock import MagicMock, patch

from boss.audit import InMemoryAuditStore, PostgresAuditStore
from boss.config import BossConfig
from boss.models import BossReport, IncidentInput


def _cfg() -> BossConfig:
    return BossConfig(
        pg_host="localhost",
        pg_port=5433,
        pg_db="fintech",
        pg_user="fintech",
        pg_password="fintech_dev_pass",
        pg_audit_dsn="postgresql://fintech:fintech_dev_pass@localhost:5433/fintech",
        redis_host="localhost",
        redis_port=6379,
        redis_url="redis://localhost:6379/0",
    )


def _sample_report(thread_id: str = "inc-1", fingerprint: str = "fp-1", status: str = "awaiting_approval") -> BossReport:
    return BossReport(
        thread_id=thread_id,
        status=status,  # type: ignore[arg-type]
        incident=IncidentInput(
            thread_id=thread_id,
            source="alertmanager",
            alert_name="ServiceDown",
            service="payment-service",
            fingerprint=fingerprint,
            query_hint="OOM kill",
        ),
        confidence_score=0.91,
        confidence_band="high",
        routing_action="present_fix",
        created_at="2026-12-16T10:00:00+00:00",
        updated_at="2026-12-16T10:00:00+00:00",
    )


def test_in_memory_audit_store_crud_and_fingerprint_lookup() -> None:
    store = InMemoryAuditStore()
    report = _sample_report()

    store.save_incident_run(report)
    store.append_incident_event("inc-1", "awaiting_approval", "boss", {"score": 0.91})

    loaded = store.get_incident_by_thread("inc-1")
    active = store.find_active_by_fingerprint("fp-1")

    assert loaded is not None
    assert loaded.thread_id == "inc-1"
    assert active is not None
    assert active.thread_id == "inc-1"
    assert len(store.events) == 1

    store.save_incident_run(_sample_report(status="approved"))
    assert store.find_active_by_fingerprint("fp-1") is None


def test_postgres_audit_store_executes_ddl_upsert_and_queries() -> None:
    fake_cursor = MagicMock()
    fake_cursor.fetchone.return_value = {
        "thread_id": "inc-1",
        "status": "awaiting_approval",
        "incident_json": _sample_report().incident.model_dump(),
        "investigator_json": None,
        "knowledge_json": None,
        "diagnosis_json": None,
        "confidence_score": 0.91,
        "confidence_band": "high",
        "critic_rounds": 0,
        "critic_history_json": [],
        "human_decision_json": None,
        "errors_json": {},
        "created_at": "2026-12-16T10:00:00+00:00",
        "updated_at": "2026-12-16T10:00:00+00:00",
    }
    fake_conn = MagicMock()
    fake_conn.__enter__.return_value = fake_conn
    fake_conn.cursor.return_value.__enter__.return_value = fake_cursor

    store = PostgresAuditStore(_cfg())
    with patch("boss.audit.psycopg.connect", return_value=fake_conn):
        store.save_incident_run(_sample_report())
        store.append_incident_event("inc-1", "incident_created", "boss", {"ok": True})
        loaded = store.get_incident_by_thread("inc-1")
        active = store.find_active_by_fingerprint("fp-1")

    assert loaded is not None and loaded.thread_id == "inc-1"
    assert active is not None and active.confidence_band == "high"
    # DDL + save_incident_run + append_incident_event + get_incident + find_active
    assert fake_cursor.execute.call_count == 5
