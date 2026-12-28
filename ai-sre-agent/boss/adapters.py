from __future__ import annotations

import threading
import uuid
from typing import Any, Optional, Protocol, runtime_checkable

from boss.config import BossConfig
from boss.models import (
    AlertmanagerAlert,
    AlertmanagerWebhookPayload,
    IncidentInput,
    InvestigatorResult,
    KnowledgeCitation,
    KnowledgeResult,
    KnowledgeStep,
)
from boss.sanitize import clean_evidence

CORE_SERVICES = ("payment-service", "ledger-service", "clearing-service")

_PORT_TO_SERVICE = {
    "8081": "payment-service",
    "8082": "ledger-service",
    "8083": "clearing-service",
}

_ALERT_DEFAULT_SERVICE = {
    "LedgerImbalanceDetected": "ledger-service",
    "ClearingDlqPileup": "clearing-service",
    "Iso20022RejectionSpike": "clearing-service",
    "PciPanViolationDetected": "payment-service",
}


@runtime_checkable
class InvestigatorPort(Protocol):
    """In-process interface for the Investigator Agent (or its placeholder)."""

    def investigate(
        self,
        alert_name: Optional[str] = None,
        service: Optional[str] = None,
        query_hint: str = "",
        minutes: int = 15,
    ) -> InvestigatorResult:
        """Gather live diagnostic evidence for an incident."""
        ...


@runtime_checkable
class KnowledgePort(Protocol):
    """In-process interface for the Knowledge Agent (or its placeholder)."""

    def search(
        self,
        query: str,
        alert_name: Optional[str] = None,
        service: Optional[str] = None,
    ) -> KnowledgeResult:
        """Search runbooks and compliance docs for relevant mitigation steps."""
        ...


class RealInvestigatorAdapter:
    """Adapter wrapping ai-sre-agent/investigator/agent.py."""

    def __init__(self, mode: str = "deterministic", secrets: Optional[list[str]] = None) -> None:
        self._mode = mode if mode in {"deterministic", "llm"} else "deterministic"
        self._secrets = secrets

    def _get_secrets(self) -> list[str]:
        """Passwords and API keys of the Investigator, so they never reach Boss or its LLM."""
        if self._secrets is None:
            try:
                from investigator.config import load_investigator_config

                cfg = load_investigator_config()
                self._secrets = [
                    value
                    for value in (cfg.pg_password, cfg.groq_api_key, cfg.openai_api_key, cfg.gemini_api_key)
                    if value
                ]
            except Exception:
                self._secrets = []
        return self._secrets

    def investigate(
        self,
        alert_name: Optional[str] = None,
        service: Optional[str] = None,
        query_hint: str = "",
        minutes: int = 15,
    ) -> InvestigatorResult:
        from investigator.agent import investigate as run_deterministic
        from investigator.agent import investigate_with_llm

        if self._mode == "llm":
            report = investigate_with_llm(
                alert_name=alert_name,
                service=service,
                query_hint=query_hint,
                minutes=minutes,
            )
        else:
            report = run_deterministic(
                alert_name=alert_name,
                service=service,
                query_hint=query_hint,
                minutes=minutes,
            )
        # Real logs and rows can hold card numbers, passwords or a lot of text: clean them first
        cleaned = clean_evidence(report.model_dump(), self._get_secrets())
        return InvestigatorResult.model_validate(cleaned)


class RealKnowledgeAdapter:
    """Thread-safe singleton adapter wrapping ai-sre-agent/knowledge/agent.py."""

    def __init__(self, knowledge_agent: Optional[Any] = None) -> None:
        self._agent = knowledge_agent
        self._lock = threading.Lock()

    def _get_agent(self) -> Any:
        if self._agent is None:
            with self._lock:
                if self._agent is None:
                    from knowledge.agent import KnowledgeAgent

                    self._agent = KnowledgeAgent()
        return self._agent

    def search(
        self,
        query: str,
        alert_name: Optional[str] = None,
        service: Optional[str] = None,
    ) -> KnowledgeResult:
        report = self._get_agent().answer(
            question=query,
            alert_name=alert_name,
            service=service,
        )
        return KnowledgeResult(
            agent_name=report.agent_name,
            answered_at=report.answered_at,
            query=report.question,
            alert_name=report.alert_name,
            service=report.service,
            answer_found=report.answer_found,
            summary=report.summary,
            recommended_steps=[
                KnowledgeStep(
                    instruction=step.instruction,
                    command=step.command,
                    command_verified=step.command_verified,
                    command_adapted=step.command_adapted,
                    needs_approval=step.needs_approval,
                    citations=[
                        KnowledgeCitation(source=c.source, section=c.section)
                        for c in step.citations
                    ],
                )
                for step in report.recommended_steps
            ],
            citations=[
                KnowledgeCitation(source=c.source, section=c.section)
                for c in report.citations
            ],
            missing_information=report.missing_information,
            documents_used=list(report.documents_used),
            warnings=list(report.warnings),
            errors=dict(report.errors),
            llm_model=report.llm_model,
        )


def create_default_adapters(
    cfg: BossConfig,
    use_placeholders: Optional[bool] = None,
) -> tuple[InvestigatorPort, KnowledgePort]:
    """Create either static placeholder adapters or real Investigator + Knowledge adapters."""
    from boss.placeholders import StaticMockInvestigator, StaticMockKnowledge

    placeholders = cfg.use_placeholders if use_placeholders is None else use_placeholders
    if placeholders:
        return StaticMockInvestigator(), StaticMockKnowledge()
    return (
        RealInvestigatorAdapter(mode=cfg.investigator_mode),
        RealKnowledgeAdapter(),
    )


def resolve_service(
    alert_name: Optional[str] = None,
    labels: Optional[dict[str, str]] = None,
    text_hint: str = "",
) -> Optional[str]:
    """Resolve microservice name from alert labels, instance ports, text hints, or alert defaults."""
    lbls = labels or {}
    for key in ("application", "service"):
        val = (lbls.get(key) or "").strip()
        if val:
            return val

    instance = (lbls.get("instance") or "").strip()
    if instance:
        for port, svc in _PORT_TO_SERVICE.items():
            if instance.endswith(f":{port}") or f":{port}" in instance:
                return svc
        for svc in CORE_SERVICES:
            if svc in instance:
                return svc

    lowered = (text_hint or "").lower()
    for svc in CORE_SERVICES:
        if svc in lowered:
            return svc

    if alert_name and alert_name in _ALERT_DEFAULT_SERVICE:
        return _ALERT_DEFAULT_SERVICE[alert_name]

    return None


def alertmanager_to_incidents(
    payload: AlertmanagerWebhookPayload,
) -> tuple[list[IncidentInput], list[AlertmanagerAlert]]:
    """Split an Alertmanager webhook into firing IncidentInputs and resolved alerts."""
    firing: list[IncidentInput] = []
    resolved: list[AlertmanagerAlert] = []

    for alert in payload.alerts:
        merged_labels = {**payload.commonLabels, **alert.labels}
        merged_annotations = {**payload.commonAnnotations, **alert.annotations}
        status = (alert.status or payload.status or "firing").strip().lower()
        if status == "resolved":
            resolved.append(alert)
            continue

        alert_name = merged_labels.get("alertname")
        summary = merged_annotations.get("summary", "")
        description = merged_annotations.get("description", "")
        hint = " ".join(part for part in (summary, description) if part).strip()
        service = resolve_service(
            alert_name=alert_name,
            labels=merged_labels,
            text_hint=hint,
        )

        firing.append(
            IncidentInput(
                thread_id=f"inc-{uuid.uuid4().hex[:12]}",
                source="alertmanager",
                alert_name=alert_name,
                service=service,
                severity=merged_labels.get("severity"),
                query_hint=hint,
                fingerprint=alert.fingerprint,
                annotations=merged_annotations,
                raw_alert=alert.model_dump(),
            )
        )

    return firing, resolved
