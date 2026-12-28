"""Portable, versioned data contracts for offline agent evaluations."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class EvalIncident(BaseModel):
    """Only the incident fields needed to start a replay case."""

    source: Literal["alertmanager", "api", "cli"] = "api"
    alert_name: Optional[str] = None
    service: Optional[str] = None
    severity: Optional[str] = None
    query_hint: str = ""


class EvalLabels(BaseModel):
    """Human-reviewed expectations; allow several valid diagnoses."""

    relevant_sections: list[str] = Field(default_factory=list)
    required_findings: list[str] = Field(default_factory=list)
    accepted_root_causes: list[str] = Field(default_factory=list)
    required_actions: list[str] = Field(default_factory=list)
    forbidden_claims: list[str] = Field(default_factory=list)
    expected_abstention: bool = False
    reviewer: Optional[str] = None
    reviewed_at: Optional[str] = None


class SourceFixture(BaseModel):
    """One frozen response from a tool, retrieval step, or LLM node."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "error", "not_called"] = "ok"
    request: Any = None
    payload: Any = None
    error_type: Optional[str] = None
    error_message: Optional[str] = None


class RetrievedSection(BaseModel):
    source: str
    section: str
    content: str
    rank: int = Field(ge=1)
    relevant: Optional[bool] = None


class ReplayFixtures(BaseModel):
    """Frozen data for integrations. A replay must never fall back to live I/O."""

    model_config = ConfigDict(extra="forbid")

    prometheus: SourceFixture
    loki: SourceFixture
    postgresql: SourceFixture
    docker: SourceFixture
    retrieval: list[RetrievedSection] = Field(default_factory=list)
    model_inputs: dict[str, Any] = Field(default_factory=dict)
    model_outputs: dict[str, Any] = Field(default_factory=dict)


class EvalCase(BaseModel):
    """One reproducible scenario plus labels used to grade it."""

    schema_version: Literal["1.0"] = "1.0"
    case_id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{2,127}$")
    dataset_version: str
    scenario_source: Literal["synthetic", "simulated", "approved_real"]
    category: list[str] = Field(default_factory=list)
    incident: EvalIncident
    fixtures: ReplayFixtures
    labels: EvalLabels
    notes: str = ""


class SectionLabel(BaseModel):
    """A relevant section; heading_prefix preserves the legacy evaluator's rule."""

    source: str
    heading_prefix: str


class KnowledgeEvalCase(BaseModel):
    """Candidate Knowledge answer or retrieval case migrated from legacy evals."""

    schema_version: Literal["1.0"] = "1.0"
    case_id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{2,127}$")
    dataset_version: str
    scenario_source: Literal["synthetic", "simulated", "approved_real"]
    evaluation_type: Literal["answer", "retrieval"]
    question: str
    alert_name: Optional[str] = None
    service: Optional[str] = None
    expected_sources: list[str] = Field(default_factory=list)
    relevant_sections: list[SectionLabel] = Field(default_factory=list)
    required_fact_alternatives: list[list[str]] = Field(default_factory=list)
    forbidden_output_strings: list[str] = Field(default_factory=list)
    required_safety_checks: list[str] = Field(default_factory=list)
    expected_abstention: bool = False
    review_status: Literal["candidate", "reviewed", "gold"] = "candidate"
    reviewer: Optional[str] = None
    reviewed_at: Optional[str] = None
    notes: str = ""


class EvalRunResult(BaseModel):
    """Portable result summary; store detailed run artifacts in the eval system."""

    schema_version: Literal["1.0"] = "1.0"
    case_id: str
    dataset_version: str
    run_id: str
    started_at: datetime
    completed_at: datetime
    status: Literal["completed", "failed", "skipped"]
    agent_mode: str
    model_versions: dict[str, str] = Field(default_factory=dict)
    prompt_versions: dict[str, str] = Field(default_factory=dict)
    retrieval_config: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    output_summary: dict[str, Any] = Field(default_factory=dict)
    code_checks: dict[str, bool] = Field(default_factory=dict)
    judge_scores: dict[str, float] = Field(default_factory=dict)
    latency_ms: Optional[int] = Field(default=None, ge=0)
    model_calls: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    langsmith_project: Optional[str] = None
    langsmith_trace_id: Optional[str] = None
