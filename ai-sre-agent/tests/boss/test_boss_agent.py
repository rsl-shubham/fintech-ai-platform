from __future__ import annotations

from dataclasses import replace
from typing import Any, Optional

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from boss.agent import BossCoordinator, create_checkpointer
from boss.audit import InMemoryAuditStore
from boss.config import BossConfig
from boss.models import (
    CriticEvaluation,
    DiagnosisDraft,
    HumanDecision,
    IncidentInput,
    InvestigatorResult,
    KnowledgeResult,
)
from boss.placeholders import StaticMockInvestigator, StaticMockKnowledge


def _cfg(max_critic_rounds: int = 3) -> BossConfig:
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
        max_critic_rounds=max_critic_rounds,
    )


class _ScriptedBossLLM(BaseChatModel):
    responses: list[str]
    calls: list[int] = []

    @property
    def _llm_type(self) -> str:
        return "scripted-boss"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: Optional[list[str]] = None,
        run_manager: Optional[Any] = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.calls.append(len(messages))
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=self.responses.pop(0)))])


def test_boss_high_confidence_pauses_then_approves() -> None:
    diag = DiagnosisDraft(
        root_cause="JVM heap exhausted container limit (exit_code=137).",
        summary="payment-service OOM killed.",
        recommended_steps=["Increase container memory limit and tune -Xmx."],
        citations=["runbooks/oom-kill.md#Mitigation & Heap Tuning"],
        llm_confidence=0.95,
    )
    llm = _ScriptedBossLLM(responses=[diag.model_dump_json()])
    audit = InMemoryAuditStore()
    coord = BossCoordinator(
        cfg=_cfg(),
        llm=llm,
        investigator=StaticMockInvestigator(),
        knowledge=StaticMockKnowledge(),
        audit_store=audit,
        use_memory_checkpointer=True,
    )

    paused = coord.run_incident(
        IncidentInput(thread_id="inc-high-1", alert_name="ServiceDown", service="payment-service")
    )

    assert paused.status == "awaiting_approval"
    assert paused.confidence_band == "high"
    assert paused.routing_action == "present_fix"
    assert paused.critic_rounds == 0
    assert paused.diagnosis is not None
    assert "exit_code=137" in paused.diagnosis.root_cause

    approved = coord.resume_incident(
        "inc-high-1",
        HumanDecision(decision="approve", comment="Applying memory bump", decided_by="oncall"),
    )
    assert approved.status == "approved"
    assert approved.human_decision is not None
    assert approved.human_decision.decided_by == "oncall"
    assert audit.get_incident_by_thread("inc-high-1") is not None
    assert [e["event_type"] for e in audit.events] == ["awaiting_approval", "human_approved"]


def test_boss_medium_confidence_runs_critic_loop_and_refines() -> None:
    first_diag = DiagnosisDraft(
        root_cause="Possible DB pool saturation.",
        summary="Investigator had partial failure.",
        evidence_gaps=["Missing live pg_stat_activity check"],
        llm_confidence=0.80,
    )
    critic_eval = CriticEvaluation(
        has_gaps=True,
        missing_signals=["pg_stat_activity query details"],
        follow_up_investigator_hint="inspect pg_stat_activity locks",
        follow_up_knowledge_query="hikaricp pool exhaustion pg_stat_activity",
        rationale="Need live query details.",
    )
    second_diag = DiagnosisDraft(
        root_cause="HikariCP exhausted by blocked row-lock queries.",
        summary="Confirmed HikariCP pending=12 and pg_stat_activity blocked PID 412.",
        recommended_steps=["Inspect PID 412 in pg_stat_activity."],
        citations=["runbooks/db-pool-exhaustion.md#Resolving HikariCP Saturation"],
        llm_confidence=0.92,
    )

    class _RetryingInvestigator:
        def __init__(self) -> None:
            self.hints: list[str] = []

        def investigate(self, alert_name=None, service=None, query_hint="", minutes=15):
            self.hints.append(query_hint)
            if len(self.hints) == 1:
                return InvestigatorResult(
                    service="payment-service",
                    findings=["Hikari pending=12"],
                    errors={"db": "timeout"},
                )
            return StaticMockInvestigator().investigate(alert_name="HikariPoolExhaustionPending")

    inv = _RetryingInvestigator()
    llm = _ScriptedBossLLM(
        responses=[
            first_diag.model_dump_json(),
            critic_eval.model_dump_json(),
            second_diag.model_dump_json(),
        ]
    )
    coord = BossCoordinator(
        cfg=_cfg(max_critic_rounds=3),
        llm=llm,
        investigator=inv,
        knowledge=StaticMockKnowledge(),
        audit_store=InMemoryAuditStore(),
        use_memory_checkpointer=True,
    )

    paused = coord.run_incident(
        IncidentInput(
            thread_id="inc-critic-1",
            alert_name="HikariPoolExhaustionPending",
            service="payment-service",
            query_hint="hikari pending",
        )
    )

    assert paused.status == "awaiting_approval"
    assert paused.critic_rounds == 1
    assert paused.confidence_band == "high"
    assert len(inv.hints) == 2
    assert inv.hints[1] == "inspect pg_stat_activity locks"


def test_boss_low_confidence_escalates_and_supports_follow_up_then_reject() -> None:
    empty_inv = InvestigatorResult(service="ledger-service", findings=[], summary="")
    empty_know = KnowledgeResult(query="unknown")
    low_diag = DiagnosisDraft(
        root_cause="Insufficient evidence.",
        summary="No anomalies or matching runbooks returned.",
        evidence_gaps=["Empty metrics", "No runbooks"],
        llm_confidence=0.80,
    )
    follow_diag = DiagnosisDraft(
        root_cause="Still no anomalies after follow-up.",
        summary="Escalating to on-call engineer.",
        evidence_gaps=["Manual inspection required"],
        llm_confidence=0.40,
    )
    llm = _ScriptedBossLLM(responses=[low_diag.model_dump_json(), follow_diag.model_dump_json()])
    coord = BossCoordinator(
        cfg=_cfg(),
        llm=llm,
        investigator=StaticMockInvestigator(override_result=empty_inv),
        knowledge=StaticMockKnowledge(override_result=empty_know),
        audit_store=InMemoryAuditStore(),
        use_memory_checkpointer=True,
    )

    paused = coord.run_incident(
        IncidentInput(thread_id="inc-low-1", alert_name="LedgerImbalanceDetected", service="ledger-service")
    )
    assert paused.status == "awaiting_approval"
    assert paused.confidence_band == "low"
    assert paused.routing_action == "escalate_to_human"
    assert paused.critic_rounds == 0

    re_paused = coord.resume_incident(
        "inc-low-1",
        HumanDecision(decision="follow_up", follow_up_query="check ledger_entries directly", decided_by="oncall"),
    )
    assert re_paused.status == "awaiting_approval"

    rejected = coord.resume_incident(
        "inc-low-1",
        HumanDecision(decision="reject", comment="False alarm", decided_by="oncall"),
    )
    assert rejected.status == "rejected"


def test_boss_survives_single_agent_exception() -> None:
    diag = DiagnosisDraft(
        root_cause="Runbook suggests clearing DLQ triage.",
        summary="Investigator failed; relying on runbook context.",
        evidence_gaps=["Investigator unavailable"],
        llm_confidence=0.55,
    )
    llm = _ScriptedBossLLM(responses=[diag.model_dump_json()])
    coord = BossCoordinator(
        cfg=_cfg(),
        llm=llm,
        investigator=StaticMockInvestigator(raise_error=RuntimeError("investigator crashed")),
        knowledge=StaticMockKnowledge(),
        audit_store=InMemoryAuditStore(),
        use_memory_checkpointer=True,
    )

    report = coord.run_incident(
        IncidentInput(thread_id="inc-err-1", alert_name="ClearingDlqPileup", service="clearing-service")
    )

    assert report.status == "awaiting_approval"
    assert "investigator" in report.errors
    assert report.confidence_band == "low"


def test_create_checkpointer_requires_reachable_redis_when_not_memory() -> None:
    # Port 1 is never a Redis server, so this test does not depend on a local fintech-redis container
    unreachable = replace(_cfg(), redis_port=1, redis_url="redis://localhost:1/0")
    with pytest.raises(RuntimeError, match="Failed to initialize Redis checkpointer"):
        create_checkpointer(unreachable, use_memory=False)
