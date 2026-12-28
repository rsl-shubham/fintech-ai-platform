from __future__ import annotations

import argparse
from contextvars import copy_context
import hashlib
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Literal, Optional, TypedDict

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from langsmith import traceable

from boss.adapters import (
    InvestigatorPort,
    KnowledgePort,
    create_default_adapters,
    resolve_service,
)
from boss.audit import AuditStore, InMemoryAuditStore, PostgresAuditStore
from boss.confidence import compute_confidence
from boss.config import BossConfig, load_boss_config
from boss.critic import evaluate_with_critic
from boss.llm import create_boss_llm, invoke_structured_llm
from boss.models import (
    BossReport,
    DiagnosisDraft,
    HumanDecision,
    IncidentInput,
    InvestigatorResult,
    KnowledgeResult,
)

_SYNTHESIS_SYSTEM_PROMPT = """You are the Boss Agent (SRE Incident Coordinator) for a fintech payment platform.
Synthesize the Investigator Agent's live evidence and the Knowledge Agent's runbook chunks into a clear DiagnosisDraft.
Rules:
1. Ground root_cause, recommended_steps, and citations strictly in the provided InvestigatorResult and KnowledgeResult.
2. Highlight any missing signals or contradictions in evidence_gaps.
3. For LedgerImbalanceDetected or payment anomalies, describe financial_impact clearly.
4. Set llm_confidence between 0.00 and 1.00 reflecting actual evidence strength."""


def _trace_config(
    *,
    cfg: BossConfig,
    thread_id: str,
    operation: str,
    incident: Optional[IncidentInput] = None,
    trace_metadata: Optional[dict[str, str | int | float | bool]] = None,
) -> dict[str, Any]:
    """Attach stable run labels without copying free-form incident text to metadata."""
    metadata: dict[str, str | int | float | bool] = {
        "agent": "boss",
        "workflow": "incident",
        "operation": operation,
        "prompt_hash": hashlib.sha256(_SYNTHESIS_SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:12],
    }
    if cfg.llm_provider:
        metadata["model_provider"] = cfg.llm_provider
    if cfg.llm_model:
        metadata["model"] = cfg.llm_model
    if incident is not None:
        for key, value in (
            ("incident_source", incident.source),
            ("alert_family", incident.alert_name),
            ("service", incident.service),
            ("severity", incident.severity),
            ("investigator_mode", cfg.investigator_mode),
        ):
            if value:
                metadata[key] = value
    if trace_metadata:
        metadata.update(trace_metadata)
    return {
        "configurable": {"thread_id": thread_id},
        "tags": ["agent:boss", "workflow:incident", f"operation:{operation}"],
        "metadata": metadata,
    }


class BossState(TypedDict):
    """LangGraph state persisted across Critic rounds and HITL interrupt/resume."""

    thread_id: str
    incident: dict[str, Any]
    round_number: int
    max_critic_rounds: int
    follow_up_rounds: int
    max_follow_up_rounds: int
    investigator_query_hint: str
    knowledge_query: str
    investigator_result: Optional[dict[str, Any]]
    knowledge_result: Optional[dict[str, Any]]
    diagnosis: Optional[dict[str, Any]]
    confidence_score: float
    confidence_band: str
    routing_action: str
    critic_history: list[dict[str, Any]]
    critic_should_retry: bool
    human_decision: Optional[dict[str, Any]]
    errors: dict[str, str]
    status: str
    created_at: str
    updated_at: str


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_checkpointer(
    cfg: Optional[BossConfig] = None,
    use_memory: bool = False,
) -> BaseCheckpointSaver:
    """Create a Redis LangGraph checkpointer, or MemorySaver for tests/local runs."""
    if use_memory:
        return MemorySaver()

    config = cfg or load_boss_config()
    try:
        from langgraph.checkpoint.redis import RedisSaver

        saver = RedisSaver(redis_url=config.redis_url)
        if hasattr(saver, "setup"):
            saver.setup()
        return saver
    except Exception as exc:
        raise RuntimeError(f"Failed to initialize Redis checkpointer at {config.redis_url}: {exc}") from exc


def _safe_audit_write(
    audit_store: Optional[AuditStore],
    report: BossReport,
    event_type: str,
    actor: str,
    payload: Optional[dict[str, Any]] = None,
) -> Optional[str]:
    """Persist BossReport and audit event without crashing the incident workflow."""
    if audit_store is None:
        return None
    try:
        audit_store.save_incident_run(report)
        audit_store.append_incident_event(
            thread_id=report.thread_id,
            event_type=event_type,
            actor=actor,
            payload=payload,
        )
        return None
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"


def state_to_report(state: dict[str, Any], status_override: Optional[str] = None) -> BossReport:
    """Convert raw LangGraph BossState into a typed BossReport."""
    investigator_data = state.get("investigator_result")
    knowledge_data = state.get("knowledge_result")
    diagnosis_data = state.get("diagnosis")
    decision_data = state.get("human_decision")
    band = state.get("confidence_band") or "low"
    routing = state.get("routing_action") or "escalate_to_human"
    status = status_override or state.get("status") or "awaiting_approval"

    return BossReport(
        thread_id=state["thread_id"],
        status=status,  # type: ignore[arg-type]
        incident=IncidentInput.model_validate(state["incident"]),
        investigator_result=InvestigatorResult.model_validate(investigator_data) if investigator_data else None,
        knowledge_result=KnowledgeResult.model_validate(knowledge_data) if knowledge_data else None,
        diagnosis=DiagnosisDraft.model_validate(diagnosis_data) if diagnosis_data else None,
        confidence_score=float(state.get("confidence_score") or 0.0),
        confidence_band=band,  # type: ignore[arg-type]
        routing_action=routing,  # type: ignore[arg-type]
        critic_rounds=int(state.get("round_number") or 0),
        critic_history=list(state.get("critic_history") or []),
        human_decision=HumanDecision.model_validate(decision_data) if decision_data else None,
        errors=dict(state.get("errors") or {}),
        created_at=state.get("created_at") or _now_iso(),
        updated_at=state.get("updated_at") or _now_iso(),
    )


def build_boss_graph(
    cfg: Optional[BossConfig] = None,
    llm: Optional[BaseChatModel] = None,
    investigator: Optional[InvestigatorPort] = None,
    knowledge: Optional[KnowledgePort] = None,
    audit_store: Optional[AuditStore] = None,
    checkpointer: Optional[BaseCheckpointSaver] = None,
) -> Any:
    """Build the compiled LangGraph Boss coordinator state machine."""
    config = cfg or load_boss_config()
    model = llm or create_boss_llm(config)
    default_inv, default_know = (
        create_default_adapters(config) if (investigator is None or knowledge is None) else (None, None)
    )
    inv_port: InvestigatorPort = investigator or default_inv  # type: ignore[assignment]
    know_port: KnowledgePort = knowledge or default_know  # type: ignore[assignment]
    saver = checkpointer or MemorySaver()

    def normalize_incident(state: BossState) -> dict[str, Any]:
        incident = IncidentInput.model_validate(state["incident"])
        if not incident.service:
            incident.service = resolve_service(
                alert_name=incident.alert_name,
                labels=incident.raw_alert.get("labels", {}) if isinstance(incident.raw_alert, dict) else {},
                text_hint=incident.query_hint,
            )
        investigator_hint = state.get("investigator_query_hint") or incident.query_hint or (incident.alert_name or "")
        knowledge_query = state.get("knowledge_query") or " ".join(
            part for part in (incident.alert_name or "", incident.service or "", incident.query_hint) if part
        ).strip()
        return {
            "incident": incident.model_dump(),
            "investigator_query_hint": investigator_hint,
            "knowledge_query": knowledge_query or "fintech incident triage",
            "updated_at": _now_iso(),
        }

    def dispatch_agents(state: BossState) -> dict[str, Any]:
        incident = IncidentInput.model_validate(state["incident"])
        errors = dict(state.get("errors") or {})
        errors.pop("investigator", None)
        errors.pop("knowledge", None)

        @traceable(name="Investigator Agent", run_type="chain")
        def _call_investigator(
            alert_name: Optional[str],
            service: Optional[str],
            query_hint: str,
        ) -> Optional[InvestigatorResult]:
            return inv_port.investigate(
                alert_name=alert_name,
                service=service,
                query_hint=query_hint,
            )

        @traceable(name="Knowledge Agent", run_type="chain")
        def _call_knowledge(
            query: str,
            alert_name: Optional[str],
            service: Optional[str],
        ) -> Optional[KnowledgeResult]:
            return know_port.search(
                query=query,
                alert_name=alert_name,
                service=service,
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            # Context variables carry LangGraph's tracing parent. Each worker
            # needs its own copied context so the agent spans remain children
            # of dispatch_agents while both agents run concurrently.
            investigator_context = copy_context()
            knowledge_context = copy_context()
            investigator_future = pool.submit(
                investigator_context.run,
                _call_investigator,
                incident.alert_name,
                incident.service,
                state["investigator_query_hint"],
            )
            knowledge_future = pool.submit(
                knowledge_context.run,
                _call_knowledge,
                state["knowledge_query"],
                incident.alert_name,
                incident.service,
            )

            investigator_result: Optional[InvestigatorResult] = None
            knowledge_result: Optional[KnowledgeResult] = None

            try:
                investigator_result = investigator_future.result()
                if investigator_result and investigator_result.errors:
                    errors["investigator"] = json.dumps(investigator_result.errors, default=str)
            except Exception as exc:
                errors["investigator"] = f"{type(exc).__name__}: {exc}"

            try:
                knowledge_result = knowledge_future.result()
                if knowledge_result and knowledge_result.errors:
                    errors["knowledge"] = json.dumps(knowledge_result.errors, default=str)
            except Exception as exc:
                errors["knowledge"] = f"{type(exc).__name__}: {exc}"

        return {
            "investigator_result": investigator_result.model_dump() if investigator_result else None,
            "knowledge_result": knowledge_result.model_dump() if knowledge_result else None,
            "errors": errors,
            "updated_at": _now_iso(),
        }

    def synthesize_and_score(state: BossState) -> dict[str, Any]:
        incident = IncidentInput.model_validate(state["incident"])
        investigator_result = InvestigatorResult.model_validate(state["investigator_result"]) if state.get("investigator_result") else None
        knowledge_result = KnowledgeResult.model_validate(state["knowledge_result"]) if state.get("knowledge_result") else None
        errors = dict(state.get("errors") or {})

        payload = {
            "incident": incident.model_dump(exclude={"raw_alert"}),
            "round_number": state["round_number"],
            "investigator_result": investigator_result.model_dump() if investigator_result else None,
            "knowledge_result": knowledge_result.model_dump() if knowledge_result else None,
            "critic_history": state.get("critic_history") or [],
            "agent_errors": errors,
        }
        messages = [
            SystemMessage(content=_SYNTHESIS_SYSTEM_PROMPT),
            HumanMessage(
                content=(
                    "Synthesize this incident and return DiagnosisDraft JSON:\n"
                    f"{json.dumps(payload, default=str)}"
                )
            ),
        ]
        diagnosis = invoke_structured_llm(model, messages, DiagnosisDraft)
        score, band, routing = compute_confidence(
            investigator_result=investigator_result,
            knowledge_result=knowledge_result,
            diagnosis=diagnosis,
            agent_errors=errors,
            cfg=config,
        )
        return {
            "diagnosis": diagnosis.model_dump(),
            "confidence_score": score,
            "confidence_band": band,
            "routing_action": routing,
            "updated_at": _now_iso(),
        }

    def _route_after_score(state: BossState) -> Literal["critic_review", "prepare_approval"]:
        if (
            state.get("routing_action") == "critic_loop"
            and state["round_number"] < state["max_critic_rounds"]
        ):
            return "critic_review"
        return "prepare_approval"

    def critic_review(state: BossState) -> dict[str, Any]:
        incident = IncidentInput.model_validate(state["incident"])
        investigator_result = InvestigatorResult.model_validate(state["investigator_result"]) if state.get("investigator_result") else None
        knowledge_result = KnowledgeResult.model_validate(state["knowledge_result"]) if state.get("knowledge_result") else None
        diagnosis = DiagnosisDraft.model_validate(state["diagnosis"])

        evaluation = evaluate_with_critic(
            llm=model,
            incident=incident,
            investigator_result=investigator_result,
            knowledge_result=knowledge_result,
            diagnosis=diagnosis,
            current_investigator_hint=state["investigator_query_hint"],
            current_knowledge_query=state["knowledge_query"],
        )

        new_inv_hint = (evaluation.follow_up_investigator_hint or "").strip()
        new_know_query = (evaluation.follow_up_knowledge_query or "").strip()
        has_new_inv = bool(new_inv_hint and new_inv_hint != state["investigator_query_hint"])
        has_new_know = bool(new_know_query and new_know_query != state["knowledge_query"])
        should_retry = bool(evaluation.has_gaps and (has_new_inv or has_new_know))

        next_round = state["round_number"] + 1
        history = list(state.get("critic_history") or [])
        history.append({"round": next_round, **evaluation.model_dump(), "retrying": should_retry})

        return {
            "round_number": next_round,
            "critic_history": history,
            "critic_should_retry": should_retry,
            "investigator_query_hint": new_inv_hint if has_new_inv else state["investigator_query_hint"],
            "knowledge_query": new_know_query if has_new_know else state["knowledge_query"],
            "updated_at": _now_iso(),
        }

    def _route_after_critic(state: BossState) -> Literal["dispatch_agents", "prepare_approval"]:
        if state.get("critic_should_retry"):
            return "dispatch_agents"
        return "prepare_approval"

    def prepare_approval(state: BossState) -> dict[str, Any]:
        now = _now_iso()
        errors = dict(state.get("errors") or {})
        pending_state = {**state, "status": "awaiting_approval", "updated_at": now}
        pending_report = state_to_report(pending_state, status_override="awaiting_approval")
        audit_err = _safe_audit_write(
            audit_store,
            pending_report,
            event_type="awaiting_approval",
            actor="boss",
            payload={
                "confidence_score": pending_report.confidence_score,
                "confidence_band": pending_report.confidence_band,
                "critic_rounds": pending_report.critic_rounds,
            },
        )
        if audit_err:
            errors["audit"] = audit_err
        return {"status": "awaiting_approval", "errors": errors, "updated_at": now}

    def human_approval_gate(state: BossState) -> dict[str, Any]:
        pending_report = state_to_report(state, status_override="awaiting_approval")
        knowledge_steps = (
            pending_report.knowledge_result.recommended_steps
            if pending_report.knowledge_result
            else []
        )
        raw_decision = interrupt(
            {
                "thread_id": state["thread_id"],
                "alert_name": pending_report.incident.alert_name,
                "service": pending_report.incident.service,
                "confidence_score": pending_report.confidence_score,
                "confidence_band": pending_report.confidence_band,
                "routing_action": pending_report.routing_action,
                "diagnosis": state.get("diagnosis"),
                "needs_approval_steps": [s.instruction for s in knowledge_steps if s.needs_approval],
                "unverified_commands": [
                    s.command for s in knowledge_steps if s.command and s.command_verified is False
                ],
            }
        )
        decision = HumanDecision.model_validate(raw_decision)

        if decision.decision == "follow_up" and state["follow_up_rounds"] < state["max_follow_up_rounds"]:
            follow_text = (decision.follow_up_query or decision.comment or "").strip()
            _safe_audit_write(
                audit_store,
                pending_report,
                event_type="human_follow_up",
                actor=decision.decided_by,
                payload={"follow_up_query": follow_text},
            )
            return {
                "follow_up_rounds": state["follow_up_rounds"] + 1,
                "investigator_query_hint": follow_text or state["investigator_query_hint"],
                "knowledge_query": follow_text or state["knowledge_query"],
                "human_decision": decision.model_dump(),
                "status": "follow_up",
                "updated_at": _now_iso(),
            }

        final_status = "approved" if decision.decision == "approve" else "rejected"
        return {
            "human_decision": decision.model_dump(),
            "status": final_status,
            "updated_at": _now_iso(),
        }

    def _route_after_human(state: BossState) -> Literal["dispatch_agents", "finalize_and_audit"]:
        if state.get("status") == "follow_up":
            return "dispatch_agents"
        return "finalize_and_audit"

    def finalize_and_audit(state: BossState) -> dict[str, Any]:
        errors = dict(state.get("errors") or {})
        now = _now_iso()
        final_state = {**state, "updated_at": now}
        final_report = state_to_report(final_state)
        audit_err = _safe_audit_write(
            audit_store,
            final_report,
            event_type=f"human_{final_report.status}",
            actor=final_report.human_decision.decided_by if final_report.human_decision else "boss",
            payload=final_report.human_decision.model_dump() if final_report.human_decision else {},
        )
        if audit_err:
            errors["audit"] = audit_err
        return {"errors": errors, "updated_at": now}

    graph = StateGraph(BossState)
    graph.add_node("normalize_incident", normalize_incident)
    graph.add_node("dispatch_agents", dispatch_agents)
    graph.add_node("synthesize_and_score", synthesize_and_score)
    graph.add_node("critic_review", critic_review)
    graph.add_node("prepare_approval", prepare_approval)
    graph.add_node("human_approval_gate", human_approval_gate)
    graph.add_node("finalize_and_audit", finalize_and_audit)

    graph.add_edge(START, "normalize_incident")
    graph.add_edge("normalize_incident", "dispatch_agents")
    graph.add_edge("dispatch_agents", "synthesize_and_score")
    graph.add_conditional_edges("synthesize_and_score", _route_after_score)
    graph.add_conditional_edges("critic_review", _route_after_critic)
    graph.add_edge("prepare_approval", "human_approval_gate")
    graph.add_conditional_edges("human_approval_gate", _route_after_human)
    graph.add_edge("finalize_and_audit", END)

    return graph.compile(checkpointer=saver)


class BossCoordinator:
    """Stateful coordinator managing Boss graph execution, HITL resume, and audit lookup."""

    def __init__(
        self,
        cfg: Optional[BossConfig] = None,
        llm: Optional[BaseChatModel] = None,
        investigator: Optional[InvestigatorPort] = None,
        knowledge: Optional[KnowledgePort] = None,
        audit_store: Optional[AuditStore] = None,
        checkpointer: Optional[BaseCheckpointSaver] = None,
        use_memory_checkpointer: bool = False,
        use_placeholders: Optional[bool] = None,
    ) -> None:
        self.cfg = cfg or load_boss_config()
        if investigator is None or knowledge is None:
            default_inv, default_know = create_default_adapters(
                self.cfg, use_placeholders=use_placeholders
            )
            investigator = investigator or default_inv
            knowledge = knowledge or default_know
        self.audit_store: AuditStore = audit_store or (
            InMemoryAuditStore() if use_memory_checkpointer else PostgresAuditStore(self.cfg)
        )
        self.checkpointer = checkpointer or create_checkpointer(
            self.cfg, use_memory=use_memory_checkpointer
        )
        self.graph = build_boss_graph(
            cfg=self.cfg,
            llm=llm,
            investigator=investigator,
            knowledge=knowledge,
            audit_store=self.audit_store,
            checkpointer=self.checkpointer,
        )

    def run_incident(
        self,
        incident: IncidentInput,
        *,
        trace_metadata: Optional[dict[str, str | int | float | bool]] = None,
    ) -> BossReport:
        """Start an incident triage run, pausing at the HITL approval gate."""
        now = _now_iso()
        initial_state: BossState = {
            "thread_id": incident.thread_id,
            "incident": incident.model_dump(),
            "round_number": 0,
            "max_critic_rounds": self.cfg.max_critic_rounds,
            "follow_up_rounds": 0,
            "max_follow_up_rounds": self.cfg.max_follow_up_rounds,
            "investigator_query_hint": incident.query_hint,
            "knowledge_query": "",
            "investigator_result": None,
            "knowledge_result": None,
            "diagnosis": None,
            "confidence_score": 0.0,
            "confidence_band": "low",
            "routing_action": "escalate_to_human",
            "critic_history": [],
            "critic_should_retry": False,
            "human_decision": None,
            "errors": {},
            "status": "awaiting_approval",
            "created_at": now,
            "updated_at": now,
        }
        result = self.graph.invoke(
            initial_state,
            config=_trace_config(
                cfg=self.cfg,
                thread_id=incident.thread_id,
                operation="start",
                incident=incident,
                trace_metadata=trace_metadata,
            ),
        )
        status = "awaiting_approval" if "__interrupt__" in result else result.get("status", "completed")
        return state_to_report(result, status_override=status)

    def resume_incident(self, thread_id: str, decision: HumanDecision) -> BossReport:
        """Resume a paused Boss incident with an approve, reject, or follow_up decision."""
        result = self.graph.invoke(
            Command(resume=decision.model_dump()),
            config=_trace_config(
                cfg=self.cfg,
                thread_id=thread_id,
                operation="resume",
            ),
        )
        status = "awaiting_approval" if "__interrupt__" in result else result.get("status", "completed")
        return state_to_report(result, status_override=status)

    def get_incident(self, thread_id: str) -> Optional[BossReport]:
        """Look up an incident report from the audit store or checkpointer state."""
        existing = self.audit_store.get_incident_by_thread(thread_id)
        if existing is not None:
            return existing
        snapshot = self.graph.get_state(config={"configurable": {"thread_id": thread_id}})
        values = getattr(snapshot, "values", None)
        if not values:
            return None
        status = "awaiting_approval" if getattr(snapshot, "tasks", None) else values.get("status", "completed")
        return state_to_report(values, status_override=status)

    def list_incidents(self, limit: int = 20) -> list[BossReport]:
        """List recent incident runs from the audit store."""
        return self.audit_store.list_incidents(limit=limit)


def run_incident(
    alert_name: Optional[str] = None,
    service: Optional[str] = None,
    query_hint: str = "",
    thread_id: Optional[str] = None,
    cfg: Optional[BossConfig] = None,
    llm: Optional[BaseChatModel] = None,
    investigator: Optional[InvestigatorPort] = None,
    knowledge: Optional[KnowledgePort] = None,
    audit_store: Optional[AuditStore] = None,
    use_memory_checkpointer: bool = False,
    use_placeholders: Optional[bool] = None,
) -> BossReport:
    """Convenience function to run one incident through BossCoordinator."""
    coordinator = BossCoordinator(
        cfg=cfg,
        llm=llm,
        investigator=investigator,
        knowledge=knowledge,
        audit_store=audit_store,
        use_memory_checkpointer=use_memory_checkpointer,
        use_placeholders=use_placeholders,
    )
    incident = IncidentInput(
        thread_id=thread_id or f"inc-{uuid.uuid4().hex[:12]}",
        source="cli",
        alert_name=alert_name,
        service=service,
        query_hint=query_hint,
    )
    return coordinator.run_incident(incident)


def _main() -> None:
    parser = argparse.ArgumentParser(description="Run the Boss Agent coordinator (LLM mode).")
    parser.add_argument("--alert", dest="alert_name", default=None, help="Prometheus alert name")
    parser.add_argument("--service", default=None, help="Target microservice")
    parser.add_argument("--hint", default="", help="Log snippet or incident hint")
    parser.add_argument("--thread-id", default=None, help="Explicit thread ID")
    parser.add_argument(
        "--memory",
        action="store_true",
        help="Use in-memory checkpointer & audit store instead of Redis/PostgreSQL",
    )
    parser.add_argument(
        "--placeholders",
        action="store_true",
        help="Use static placeholder Investigator and Knowledge outputs instead of live agents",
    )
    args = parser.parse_args()

    report = run_incident(
        alert_name=args.alert_name,
        service=args.service,
        query_hint=args.hint,
        thread_id=args.thread_id,
        use_memory_checkpointer=args.memory,
        use_placeholders=args.placeholders,
    )
    print(report.model_dump_json(indent=2))


if __name__ == "__main__":
    _main()
