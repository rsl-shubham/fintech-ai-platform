from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class AlertmanagerAlert(BaseModel):
    """Single alert entry inside an Alertmanager webhook payload."""

    status: str = "firing"
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    startsAt: Optional[str] = None
    endsAt: Optional[str] = None
    fingerprint: Optional[str] = None
    generatorURL: Optional[str] = None


class AlertmanagerWebhookPayload(BaseModel):
    """Alertmanager v0.27 webhook JSON payload."""

    status: str = "firing"
    receiver: Optional[str] = None
    groupKey: Optional[str] = None
    commonLabels: dict[str, str] = Field(default_factory=dict)
    commonAnnotations: dict[str, str] = Field(default_factory=dict)
    alerts: list[AlertmanagerAlert] = Field(default_factory=list)


class IncidentInput(BaseModel):
    """Normalized incident request passed into the Boss LangGraph workflow."""

    thread_id: str
    source: Literal["alertmanager", "cli", "api"] = "api"
    alert_name: Optional[str] = None
    service: Optional[str] = None
    severity: Optional[str] = None
    query_hint: str = ""
    fingerprint: Optional[str] = None
    annotations: dict[str, str] = Field(default_factory=dict)
    raw_alert: dict[str, Any] = Field(default_factory=dict)


class InvestigatorResult(BaseModel):
    """Normalized output contract returned by InvestigatorPort implementations."""

    agent_name: str = "investigator"
    investigated_at: str = ""
    mode: str = "placeholder"
    alert_name: Optional[str] = None
    service: Optional[str] = None
    query_hint: str = ""
    findings: list[str] = Field(default_factory=list)
    summary: str = ""
    metrics: dict[str, Any] = Field(default_factory=dict)
    logs: dict[str, Any] = Field(default_factory=dict)
    database: dict[str, Any] = Field(default_factory=dict)
    containers: dict[str, Any] = Field(default_factory=dict)
    errors: dict[str, str] = Field(default_factory=dict)


class KnowledgeChunk(BaseModel):
    """Single retrieved runbook or compliance chunk returned by KnowledgePort."""

    chunk_id: str
    doc_path: str
    section_title: str
    content: str
    score: float = 0.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class KnowledgeResult(BaseModel):
    """Normalized output contract returned by KnowledgePort implementations."""

    agent_name: str = "knowledge"
    query: str = ""
    chunks: list[KnowledgeChunk] = Field(default_factory=list)
    recommended_steps: list[str] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)
    errors: dict[str, str] = Field(default_factory=dict)


class DiagnosisDraft(BaseModel):
    """Structured diagnosis produced by the Boss synthesis LLM."""

    root_cause: str
    summary: str
    financial_impact: str = "None detected"
    recommended_steps: list[str] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)
    evidence_gaps: list[str] = Field(default_factory=list)
    llm_confidence: float = Field(default=0.75, ge=0.0, le=1.0)


class CriticEvaluation(BaseModel):
    """Structured Critic evaluation used to refine incomplete or contradictory findings."""

    has_gaps: bool
    contradictions: list[str] = Field(default_factory=list)
    missing_signals: list[str] = Field(default_factory=list)
    follow_up_investigator_hint: Optional[str] = None
    follow_up_knowledge_query: Optional[str] = None
    rationale: str = ""


class HumanDecision(BaseModel):
    """Human-in-the-loop decision resuming a paused Boss LangGraph thread."""

    decision: Literal["approve", "reject", "follow_up"]
    comment: str = ""
    follow_up_query: str = ""
    decided_by: str = "sre-engineer"


class BossReport(BaseModel):
    """Complete Boss Agent incident report returned by CLI, graph, and FastAPI."""

    thread_id: str
    status: Literal["awaiting_approval", "approved", "rejected", "completed", "ignored"]
    incident: IncidentInput
    investigator_result: Optional[InvestigatorResult] = None
    knowledge_result: Optional[KnowledgeResult] = None
    diagnosis: Optional[DiagnosisDraft] = None
    confidence_score: float = Field(default=0.0, ge=0.0, le=1.0)
    confidence_band: Literal["high", "medium", "low"] = "low"
    routing_action: Literal["present_fix", "critic_loop", "escalate_to_human"] = "escalate_to_human"
    critic_rounds: int = 0
    critic_history: list[dict[str, Any]] = Field(default_factory=list)
    human_decision: Optional[HumanDecision] = None
    errors: dict[str, str] = Field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""
