"""Replay a frozen evaluation case through Boss using fixture-only agent ports."""

from __future__ import annotations

import json
from typing import Any, Optional

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from boss.agent import BossCoordinator
from boss.audit import InMemoryAuditStore
from boss.config import BossConfig
from boss.models import (
    IncidentInput,
    InvestigatorResult,
    KnowledgeCitation,
    KnowledgeResult,
    KnowledgeStep,
)
from evals.schemas import EvalCase


def _boss_config(*, max_critic_rounds: int = 0) -> BossConfig:
    """Use only in-memory persistence; no Redis or PostgreSQL connection is made."""
    return BossConfig(
        pg_host="localhost",
        pg_port=5433,
        pg_db="fintech",
        pg_user="fintech",
        pg_password="not-used-in-memory-replay",
        pg_audit_dsn="postgresql://not-used-in-memory-replay",
        redis_host="localhost",
        redis_port=6379,
        redis_url="redis://localhost:6379/0",
        max_critic_rounds=max_critic_rounds,
    )


class _FixtureInvestigator:
    """Adapt frozen integration snapshots to the InvestigatorPort contract."""

    def __init__(self, case: EvalCase) -> None:
        self.case = case
        self.calls = 0

    def investigate(self, alert_name=None, service=None, query_hint="", minutes=15) -> InvestigatorResult:
        self.calls += 1
        fixture = self.case.fixtures
        findings = list(self.case.labels.required_findings)
        return InvestigatorResult(
            investigated_at="2000-01-01T00:00:00+00:00",
            mode="fixture-replay",
            alert_name=alert_name,
            service=service,
            query_hint=query_hint,
            findings=findings,
            summary="; ".join(findings),
            metrics=fixture.prometheus.payload or {},
            logs={"fixture_status": fixture.loki.status},
            database={"fixture_status": fixture.postgresql.status},
            containers=fixture.docker.payload or {},
            tool_trace=[
                {"source": source, "status": getattr(fixture, source).status}
                for source in ("prometheus", "loki", "postgresql", "docker")
            ],
            errors=(
                {"loki": fixture.loki.error_message or "synthetic fixture error"}
                if fixture.loki.status == "error"
                else {}
            ),
        )


class _FixtureKnowledge:
    """Adapt frozen retrieval/generation context to the KnowledgePort contract."""

    def __init__(self, case: EvalCase) -> None:
        self.case = case
        self.calls = 0

    def search(self, query, alert_name=None, service=None) -> KnowledgeResult:
        self.calls += 1
        citations = [
            KnowledgeCitation(source=section.source, section=section.section)
            for section in self.case.fixtures.retrieval
        ]
        output = self.case.fixtures.model_outputs.get("knowledge_generation", {})
        steps = [
            KnowledgeStep(instruction=step, citations=citations[:1])
            for step in output.get("steps", [])
        ]
        return KnowledgeResult(
            query=query,
            alert_name=alert_name,
            service=service,
            answer_found=bool(self.case.fixtures.retrieval),
            summary=output.get("summary", ""),
            recommended_steps=steps,
            citations=citations,
            documents_used=sorted({section.source for section in self.case.fixtures.retrieval}),
        )


class _FixtureBossModel(BaseChatModel):
    """Return the case's canned Boss draft; this replay does not call an LLM provider."""

    response: str
    critic_response: Optional[str] = None

    @property
    def _llm_type(self) -> str:
        return "offline-eval-fixture"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: Optional[list[str]] = None,
        run_manager: Optional[Any] = None,
        **kwargs: Any,
    ) -> ChatResult:
        prompt_text = " ".join(str(message.content) for message in messages)
        response = (
            self.critic_response
            if self.critic_response and "CriticEvaluation JSON" in prompt_text
            else self.response
        )
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=response))])


def _run_once(case: EvalCase) -> tuple[dict[str, Any], int, int]:
    boss_draft = dict(case.fixtures.model_outputs.get("boss_synthesis", {}))
    boss_draft.setdefault("summary", "Synthetic fixture replay.")
    boss_draft.setdefault("recommended_steps", case.labels.required_actions)
    boss_draft.setdefault(
        "citations",
        [f"{section.source}#{section.section}" for section in case.fixtures.retrieval],
    )
    boss_draft.setdefault("llm_confidence", 0.95)
    critic_fixture = case.fixtures.model_outputs.get("critic_evaluation")
    max_critic_rounds = 1 if "critic-loop" in case.category and critic_fixture else 0

    investigator = _FixtureInvestigator(case)
    knowledge = _FixtureKnowledge(case)
    coordinator = BossCoordinator(
        cfg=_boss_config(max_critic_rounds=max_critic_rounds),
        llm=_FixtureBossModel(
            response=json.dumps(boss_draft),
            critic_response=json.dumps(critic_fixture) if critic_fixture else None,
        ),
        investigator=investigator,
        knowledge=knowledge,
        audit_store=InMemoryAuditStore(),
        use_memory_checkpointer=True,
    )
    report = coordinator.run_incident(
        IncidentInput(
            thread_id=f"eval-{case.case_id}",
            source=case.incident.source,
            alert_name=case.incident.alert_name,
            service=case.incident.service,
            severity=case.incident.severity,
            query_hint=case.incident.query_hint,
        ),
        trace_metadata={
            "eval_case_id": case.case_id,
            "dataset_version": case.dataset_version,
        },
    )
    # Strip wall-clock fields so identical fixture runs can be compared.
    stable = report.model_dump(
        mode="json",
        exclude={
            "created_at": True,
            "updated_at": True,
            "investigator_result": {"investigated_at": True},
        },
    )
    return stable, investigator.calls, knowledge.calls


def replay_twice(case: EvalCase) -> dict[str, Any]:
    """Return two stable outcomes and fail if any fixture adapter or report differs."""
    first, first_inv_calls, first_know_calls = _run_once(case)
    second, second_inv_calls, second_know_calls = _run_once(case)
    if first != second:
        raise AssertionError(f"Fixture replay did not produce the same report for {case.case_id}.")
    if (first_inv_calls, first_know_calls) != (1, 1) or (second_inv_calls, second_know_calls) != (1, 1):
        raise AssertionError("Each run must call only the two injected fixture ports once.")
    return {
        "case_id": case.case_id,
        "identical_reports": True,
        "investigator_fixture_calls_per_run": first_inv_calls,
        "knowledge_fixture_calls_per_run": first_know_calls,
        "status": first["status"],
        "confidence_band": first["confidence_band"],
        "routing_action": first["routing_action"],
    }
