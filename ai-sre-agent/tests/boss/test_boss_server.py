from __future__ import annotations

from typing import Any, Optional

from fastapi.testclient import TestClient
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from boss.agent import BossCoordinator
from boss.audit import InMemoryAuditStore
from boss.config import BossConfig
from boss.models import DiagnosisDraft
from boss.placeholders import StaticMockInvestigator, StaticMockKnowledge
from boss.server import create_boss_app


class _FixedDiagLLM(BaseChatModel):
    payload: DiagnosisDraft

    @property
    def _llm_type(self) -> str:
        return "fixed-diag"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: Optional[list[str]] = None,
        run_manager: Optional[Any] = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=self.payload.model_dump_json()))])


def _make_client() -> TestClient:
    cfg = BossConfig(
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
    diag = DiagnosisDraft(
        root_cause="OOM kill in payment-service",
        summary="Container exited with code 137.",
        recommended_steps=["Increase container memory limit."],
        citations=["runbooks/oom-kill.md#Mitigation & Heap Tuning"],
        llm_confidence=0.95,
    )
    coord = BossCoordinator(
        cfg=cfg,
        llm=_FixedDiagLLM(payload=diag),
        investigator=StaticMockInvestigator(),
        knowledge=StaticMockKnowledge(),
        audit_store=InMemoryAuditStore(),
        use_memory_checkpointer=True,
    )
    return TestClient(create_boss_app(coordinator=coord, cfg=cfg))


def test_health_and_alertmanager_webhook_deduplication() -> None:
    client = _make_client()

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    alert_body = {
        "status": "firing",
        "alerts": [
            {
                "status": "firing",
                "fingerprint": "fp-oom-8081",
                "labels": {"alertname": "ServiceDown", "instance": "host.docker.internal:8081"},
                "annotations": {"summary": "payment-service down"},
            },
            {
                "status": "resolved",
                "fingerprint": "fp-resolved",
                "labels": {"alertname": "HighHttp5xxRate", "application": "ledger-service"},
            },
        ],
    }

    first = client.post("/alerts", json=alert_body)
    assert first.status_code == 200
    first_json = first.json()
    assert first_json["received"] == 2
    assert first_json["triggered"] == 1
    assert first_json["deduplicated"] == 0
    assert first_json["ignored_resolved"] == 1
    thread_id = first_json["incidents"][0]["thread_id"]

    # Repeat notification via alias endpoint deduplicates to existing awaiting_approval thread
    second = client.post("/webhooks/alertmanager", json=alert_body)
    assert second.status_code == 200
    second_json = second.json()
    assert second_json["triggered"] == 0
    assert second_json["deduplicated"] == 1
    assert second_json["incidents"][0]["thread_id"] == thread_id


def test_adhoc_incident_lookup_and_decision_lifecycle() -> None:
    client = _make_client()

    created = client.post(
        "/incidents",
        json={"alert_name": "ServiceDown", "service": "payment-service", "query_hint": "exit code 137"},
    )
    assert created.status_code == 200
    thread_id = created.json()["thread_id"]
    assert created.json()["status"] == "awaiting_approval"

    fetched = client.get(f"/incidents/{thread_id}")
    assert fetched.status_code == 200
    assert fetched.json()["thread_id"] == thread_id

    approved = client.post(
        f"/incidents/{thread_id}/decision",
        json={"decision": "approve", "comment": "Proceeding", "decided_by": "shubham"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    # Re-submitting decision on finalized incident returns 409 Conflict
    duplicate = client.post(
        f"/incidents/{thread_id}/decision",
        json={"decision": "reject", "comment": "Too late"},
    )
    assert duplicate.status_code == 409

    missing = client.get("/incidents/does-not-exist")
    assert missing.status_code == 404
