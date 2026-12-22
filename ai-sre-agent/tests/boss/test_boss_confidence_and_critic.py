from __future__ import annotations

import json
from typing import Any, Optional

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from boss.confidence import compute_confidence
from boss.config import BossConfig
from boss.critic import evaluate_with_critic
from boss.models import (
    CriticEvaluation,
    DiagnosisDraft,
    IncidentInput,
    InvestigatorResult,
    KnowledgeCitation,
    KnowledgeResult,
    KnowledgeStep,
)


def _cfg(high: float = 0.85, medium: float = 0.60) -> BossConfig:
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
        high_confidence_threshold=high,
        medium_confidence_threshold=medium,
    )


class _ScriptedJsonChatModel(BaseChatModel):
    responses: list[str]

    @property
    def _llm_type(self) -> str:
        return "scripted-json"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: Optional[list[str]] = None,
        run_manager: Optional[Any] = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=self.responses.pop(0)))])


def test_confidence_high_when_both_agents_corroborate() -> None:
    inv = InvestigatorResult(
        service="payment-service",
        findings=["OOM kill exit_code=137"],
        summary="payment-service OOM killed.",
    )
    cit = KnowledgeCitation(source="runbooks/oom-kill.md", section="Fix")
    know = KnowledgeResult(
        query="OOM kill",
        answer_found=True,
        summary="Increase memory limit.",
        recommended_steps=[KnowledgeStep(instruction="Increase memory limit", citations=[cit])],
        citations=[cit],
        documents_used=["runbooks/oom-kill.md"],
    )
    diag = DiagnosisDraft(
        root_cause="JVM heap exceeded container RAM limit.",
        summary="payment-service OOM killed.",
        recommended_steps=["Increase memory limit"],
        citations=["runbooks/oom-kill.md#Fix"],
        llm_confidence=0.92,
    )

    score, band, action = compute_confidence(inv, know, diag, {}, _cfg())

    assert score >= 0.85
    assert band == "high"
    assert action == "present_fix"


def test_confidence_penalizes_knowledge_warnings_and_missing_info() -> None:
    inv = InvestigatorResult(
        service="payment-service",
        findings=["HTTP 5xx rate 14%"],
        summary="5xx spike",
    )
    cit = KnowledgeCitation(source="runbooks/bad-deploy-error-spike.md", section="Fix")
    know = KnowledgeResult(
        query="5xx spike",
        answer_found=True,
        recommended_steps=[KnowledgeStep(instruction="Check deploy", command_verified=False, citations=[cit])],
        citations=[cit],
        missing_information="Missing deployment commit hash.",
        warnings=["This command is not in the documents"],
    )
    diag = DiagnosisDraft(
        root_cause="Possible bad deploy",
        summary="5xx spike",
        llm_confidence=0.80,
    )

    score, band, action = compute_confidence(inv, know, diag, {}, _cfg())

    assert 0.60 <= score < 0.85
    assert band == "medium"
    assert action == "critic_loop"


def test_confidence_medium_triggers_critic_when_one_agent_lacks_hits() -> None:
    inv = InvestigatorResult(
        service="payment-service",
        findings=["12 pending Hikari connections"],
        summary="Pool saturation",
    )
    know = KnowledgeResult(query="hikari")
    diag = DiagnosisDraft(
        root_cause="Hikari pool pressure",
        summary="Pool pressure without runbook confirmation",
        evidence_gaps=["Missing runbook match"],
        llm_confidence=0.82,
    )

    score, band, action = compute_confidence(inv, know, diag, {}, _cfg())

    assert 0.60 <= score < 0.85
    assert band == "medium"
    assert action == "critic_loop"


def test_confidence_low_when_both_agents_empty() -> None:
    inv = InvestigatorResult(service="payment-service", findings=[], summary="")
    know = KnowledgeResult(query="unknown")
    diag = DiagnosisDraft(
        root_cause="Unknown",
        summary="No evidence",
        evidence_gaps=["No findings", "No runbooks"],
        llm_confidence=0.90,
    )

    score, band, action = compute_confidence(inv, know, diag, {}, _cfg())

    assert score < 0.60
    assert band == "low"
    assert action == "escalate_to_human"


def test_evaluate_with_critic_parses_structured_json_fallback() -> None:
    critic_payload = CriticEvaluation(
        has_gaps=True,
        missing_signals=["pg_stat_activity query list"],
        follow_up_investigator_hint="check pg_stat_activity for blocked transactions",
        follow_up_knowledge_query="hikaricp pool exhaustion pg_stat_activity",
        rationale="Need SQL lock holder details.",
    )
    llm = _ScriptedJsonChatModel(responses=[f"```json\n{critic_payload.model_dump_json()}\n```"])
    incident = IncidentInput(thread_id="t-1", alert_name="HikariPoolExhaustionPending", service="payment-service")
    diag = DiagnosisDraft(root_cause="Pool pressure", summary="Pending connections > 3", llm_confidence=0.7)

    result = evaluate_with_critic(
        llm=llm,
        incident=incident,
        investigator_result=InvestigatorResult(findings=["hikari_pending=12"]),
        knowledge_result=KnowledgeResult(query="hikari"),
        diagnosis=diag,
        current_investigator_hint="hikari pending",
        current_knowledge_query="hikari",
    )

    assert result.has_gaps is True
    assert result.follow_up_investigator_hint == "check pg_stat_activity for blocked transactions"
    assert "pg_stat_activity" in (result.follow_up_knowledge_query or "")
