from __future__ import annotations

import uuid
from typing import Optional, Protocol, runtime_checkable

from boss.models import (
    AlertmanagerAlert,
    AlertmanagerWebhookPayload,
    IncidentInput,
    InvestigatorResult,
    KnowledgeResult,
)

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
        top_k: int = 5,
    ) -> KnowledgeResult:
        """Search runbooks and compliance docs for relevant mitigation steps."""
        ...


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
