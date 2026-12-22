from __future__ import annotations

import threading
import uuid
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


def create_boss_app(
    coordinator: Optional[BossCoordinator] = None,
    cfg: Optional[BossConfig] = None,
    use_memory_checkpointer: bool = False,
) -> FastAPI:
    """Create the FastAPI application exposing Boss webhooks and HITL endpoints."""
    config = cfg or load_boss_config()
    coord = coordinator or BossCoordinator(
        cfg=config,
        use_memory_checkpointer=use_memory_checkpointer,
    )

    app = FastAPI(title="Fintech AI SRE Boss Agent", version="0.1.0")
    app.state.coordinator = coord
    fp_lock = threading.Lock()
    in_flight: dict[str, tuple[threading.Event, list[BossReport]]] = {}

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "agent": "boss",
            "port": coord.cfg.server_port,
        }

    def _run_or_deduplicate(inc: IncidentInput) -> tuple[BossReport, bool]:
        """Run an incident or wait/reuse an active or in-flight run with the same fingerprint.

        Returns (report, was_deduplicated).
        """
        fp = inc.fingerprint
        if not fp:
            return coord.run_incident(inc), False

        wait_entry: Optional[tuple[threading.Event, list[BossReport]]] = None
        own_entry: Optional[tuple[threading.Event, list[BossReport]]] = None

        with fp_lock:
            existing = coord.audit_store.find_active_by_fingerprint(fp)
            if existing is not None:
                return existing, True
            if fp in in_flight:
                wait_entry = in_flight[fp]
            else:
                own_entry = (threading.Event(), [])
                in_flight[fp] = own_entry

        if wait_entry is not None:
            event, holder = wait_entry
            event.wait(timeout=max(10.0, coord.cfg.request_timeout_seconds * 6))
            if holder:
                return holder[0], True
            existing = coord.audit_store.find_active_by_fingerprint(fp)
            if existing is not None:
                return existing, True
            return coord.run_incident(inc), False

        assert own_entry is not None
        event, holder = own_entry
        try:
            report = coord.run_incident(inc)
            holder.append(report)
            return report, False
        finally:
            with fp_lock:
                in_flight.pop(fp, None)
            event.set()

    def _handle_alertmanager(payload: AlertmanagerWebhookPayload) -> WebhookDispatchResponse:
        firing, resolved = alertmanager_to_incidents(payload)
        for alert in resolved:
            if alert.fingerprint:
                existing = coord.audit_store.find_active_by_fingerprint(alert.fingerprint)
                if existing is not None:
                    coord.audit_store.append_incident_event(
                        existing.thread_id,
                        event_type="alert_resolved_notification",
                        actor="alertmanager",
                        payload={"fingerprint": alert.fingerprint},
                    )

        reports: list[BossReport] = []
        triggered = 0
        deduplicated = 0

        for inc in firing:
            report, was_dedup = _run_or_deduplicate(inc)
            reports.append(report)
            if was_dedup:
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
    def create_incident(req: AdHocIncidentRequest) -> BossReport:
        inc = IncidentInput(
            thread_id=req.thread_id or f"inc-{uuid.uuid4().hex[:12]}",
            source="api",
            alert_name=req.alert_name,
            service=req.service,
            severity=req.severity,
            query_hint=req.query_hint,
        )
        return coord.run_incident(inc)

    @app.get("/incidents", response_model=list[BossReport])
    def list_incidents(limit: int = 20) -> list[BossReport]:
        return coord.list_incidents(limit=limit)

    @app.get("/incidents/{thread_id}", response_model=BossReport)
    def get_incident(thread_id: str) -> BossReport:
        report = coord.get_incident(thread_id)
        if report is None:
            raise HTTPException(status_code=404, detail=f"Incident '{thread_id}' not found.")
        return report

    @app.post("/incidents/{thread_id}/decision", response_model=BossReport)
    def submit_decision(thread_id: str, decision: HumanDecision) -> BossReport:
        existing = coord.get_incident(thread_id)
        if existing is None:
            raise HTTPException(status_code=404, detail=f"Incident '{thread_id}' not found.")
        if existing.status in {"approved", "rejected", "completed"}:
            raise HTTPException(
                status_code=409,
                detail=f"Incident '{thread_id}' is already finalized with status '{existing.status}'.",
            )
        return coord.resume_incident(thread_id, decision)

    return app


def _main() -> None:
    cfg = load_boss_config()
    app = create_boss_app(cfg=cfg)
    uvicorn.run(app, host=cfg.server_host, port=cfg.server_port)


if __name__ == "__main__":
    _main()
