from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from boss.adapters import alertmanager_to_incidents
from boss.agent import BossCoordinator
from boss.config import BossConfig, load_boss_config
from boss.models import (
    AlertmanagerWebhookPayload,
    BossReport,
    HumanDecision,
    IncidentInput,
)


class AdHocIncidentRequest(BaseModel):
    """Request body for POST /incidents (manual log snippet or query)."""

    alert_name: Optional[str] = None
    service: Optional[str] = None
    query_hint: str = Field(default="", description="Error log snippet or triage hint")
    severity: Optional[str] = None
    thread_id: Optional[str] = None


class WebhookDispatchResponse(BaseModel):
    """Response returned by POST /alerts and POST /webhooks/alertmanager."""

    received: int
    triggered: int
    deduplicated: int
    ignored_resolved: int
    incidents: list[BossReport] = Field(default_factory=list)


@dataclass
class _PendingInvestigation:
    """Share the first webhook request's result with requests for the same alert."""

    finished: threading.Event = field(default_factory=threading.Event)
    report: Optional[BossReport] = None


def create_boss_app(
    coordinator: Optional[BossCoordinator] = None,
    cfg: Optional[BossConfig] = None,
    use_memory_checkpointer: bool = False,
) -> FastAPI:
    """Create the FastAPI application exposing Boss webhooks and HITL endpoints."""
    config = cfg or load_boss_config()
    incident_coordinator = coordinator or BossCoordinator(
        cfg=config,
        use_memory_checkpointer=use_memory_checkpointer,
    )

    app = FastAPI(title="Fintech AI SRE Boss Agent", version="0.1.0")
    app.state.coordinator = incident_coordinator
    fingerprint_lock = threading.Lock()
    in_flight: dict[str, _PendingInvestigation] = {}

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "agent": "boss",
            "port": incident_coordinator.cfg.server_port,
        }

    def _run_or_deduplicate(incident: IncidentInput) -> tuple[BossReport, bool]:
        """Run an incident or wait/reuse an active or in-flight run with the same fingerprint.

        Returns (report, was_deduplicated).
        """
        fingerprint = incident.fingerprint
        if not fingerprint:
            return incident_coordinator.run_incident(incident), False

        with fingerprint_lock:
            existing = incident_coordinator.audit_store.find_active_by_fingerprint(fingerprint)
            if existing is not None:
                return existing, True
            pending = in_flight.get(fingerprint)
            is_first_request = pending is None
            if pending is None:
                pending = _PendingInvestigation()
                in_flight[fingerprint] = pending

        if not is_first_request:
            timeout = max(10.0, incident_coordinator.cfg.request_timeout_seconds * 6)
            pending.finished.wait(timeout=timeout)
            if pending.report is not None:
                return pending.report, True
            existing = incident_coordinator.audit_store.find_active_by_fingerprint(fingerprint)
            if existing is not None:
                return existing, True
            return incident_coordinator.run_incident(incident), False

        try:
            report = incident_coordinator.run_incident(incident)
            pending.report = report
            return report, False
        finally:
            with fingerprint_lock:
                in_flight.pop(fingerprint, None)
            pending.finished.set()

    def _handle_alertmanager(payload: AlertmanagerWebhookPayload) -> WebhookDispatchResponse:
        firing, resolved = alertmanager_to_incidents(payload)
        for alert in resolved:
            if alert.fingerprint:
                existing = incident_coordinator.audit_store.find_active_by_fingerprint(alert.fingerprint)
                if existing is not None:
                    incident_coordinator.audit_store.append_incident_event(
                        existing.thread_id,
                        event_type="alert_resolved_notification",
                        actor="alertmanager",
                        payload={"fingerprint": alert.fingerprint},
                    )

        reports: list[BossReport] = []
        triggered = 0
        deduplicated = 0

        for incident in firing:
            report, was_deduplicated = _run_or_deduplicate(incident)
            reports.append(report)
            if was_deduplicated:
                deduplicated += 1
            else:
                triggered += 1

        return WebhookDispatchResponse(
            received=len(payload.alerts),
            triggered=triggered,
            deduplicated=deduplicated,
            ignored_resolved=len(resolved),
            incidents=reports,
        )

    @app.post("/alerts", response_model=WebhookDispatchResponse)
    def receive_alerts(payload: AlertmanagerWebhookPayload) -> WebhookDispatchResponse:
        return _handle_alertmanager(payload)

    @app.post("/webhooks/alertmanager", response_model=WebhookDispatchResponse)
    def receive_alertmanager_webhook(payload: AlertmanagerWebhookPayload) -> WebhookDispatchResponse:
        return _handle_alertmanager(payload)

    @app.post("/incidents", response_model=BossReport)
    def create_incident(request: AdHocIncidentRequest) -> BossReport:
        incident = IncidentInput(
            thread_id=request.thread_id or f"inc-{uuid.uuid4().hex[:12]}",
            source="api",
            alert_name=request.alert_name,
            service=request.service,
            severity=request.severity,
            query_hint=request.query_hint,
        )
        return incident_coordinator.run_incident(incident)

    @app.get("/incidents", response_model=list[BossReport])
    def list_incidents(limit: int = 20) -> list[BossReport]:
        return incident_coordinator.list_incidents(limit=limit)

    @app.get("/incidents/{thread_id}", response_model=BossReport)
    def get_incident(thread_id: str) -> BossReport:
        report = incident_coordinator.get_incident(thread_id)
        if report is None:
            raise HTTPException(status_code=404, detail=f"Incident '{thread_id}' not found.")
        return report

    @app.post("/incidents/{thread_id}/decision", response_model=BossReport)
    def submit_decision(thread_id: str, decision: HumanDecision) -> BossReport:
        existing = incident_coordinator.get_incident(thread_id)
        if existing is None:
            raise HTTPException(status_code=404, detail=f"Incident '{thread_id}' not found.")
        if existing.status in {"approved", "rejected", "completed"}:
            raise HTTPException(
                status_code=409,
                detail=f"Incident '{thread_id}' is already finalized with status '{existing.status}'.",
            )
        return incident_coordinator.resume_incident(thread_id, decision)

    return app


def _main() -> None:
    cfg = load_boss_config()
    app = create_boss_app(cfg=cfg)
    uvicorn.run(app, host=cfg.server_host, port=cfg.server_port)


if __name__ == "__main__":
    _main()
