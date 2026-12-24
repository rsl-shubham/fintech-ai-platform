from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional, Protocol

import psycopg
from psycopg.rows import dict_row

from boss.config import BossConfig
from boss.models import (
    BossReport,
    DiagnosisDraft,
    HumanDecision,
    IncidentInput,
    InvestigatorResult,
    KnowledgeResult,
)

_AUDIT_DDL = """
CREATE SCHEMA IF NOT EXISTS audit;

CREATE TABLE IF NOT EXISTS audit.incident_runs (
    thread_id           TEXT PRIMARY KEY,
    fingerprint         TEXT,
    alert_name          TEXT,
    service             TEXT,
    severity            TEXT,
    status              TEXT NOT NULL,
    confidence_score    DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    confidence_band     TEXT NOT NULL DEFAULT 'low',
    critic_rounds       INTEGER NOT NULL DEFAULT 0,
    incident_json       JSONB NOT NULL,
    investigator_json   JSONB,
    knowledge_json      JSONB,
    diagnosis_json      JSONB,
    critic_history_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    human_decision_json JSONB,
    errors_json         JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_audit_incident_runs_fingerprint_status
    ON audit.incident_runs (fingerprint, status)
    WHERE fingerprint IS NOT NULL;

CREATE TABLE IF NOT EXISTS audit.incident_events (
    id           BIGSERIAL PRIMARY KEY,
    thread_id    TEXT NOT NULL,
    event_type   TEXT NOT NULL,
    actor        TEXT NOT NULL,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_audit_incident_events_thread_id
    ON audit.incident_events (thread_id, created_at);
"""


class AuditStore(Protocol):
    """Persistence contract for Boss incident runs and audit events."""

    def save_incident_run(self, report: BossReport) -> None: ...

    def append_incident_event(
        self,
        thread_id: str,
        event_type: str,
        actor: str,
        payload: Optional[dict[str, Any]] = None,
    ) -> None: ...

    def get_incident_by_thread(self, thread_id: str) -> Optional[BossReport]: ...

    def list_incidents(self, limit: int = 20) -> list[BossReport]: ...

    def find_active_by_fingerprint(self, fingerprint: str) -> Optional[BossReport]: ...


def _row_to_report(row: dict[str, Any]) -> BossReport:
    return BossReport(
        thread_id=row["thread_id"],
        status=row["status"],
        incident=IncidentInput.model_validate(row["incident_json"]),
        investigator_result=(
            InvestigatorResult.model_validate(row["investigator_json"])
            if row.get("investigator_json")
            else None
        ),
        knowledge_result=(
            KnowledgeResult.model_validate(row["knowledge_json"])
            if row.get("knowledge_json")
            else None
        ),
        diagnosis=(
            DiagnosisDraft.model_validate(row["diagnosis_json"])
            if row.get("diagnosis_json")
            else None
        ),
        confidence_score=float(row["confidence_score"]),
        confidence_band=row["confidence_band"],
        routing_action=_band_to_routing(row["confidence_band"]),
        critic_rounds=int(row["critic_rounds"]),
        critic_history=list(row.get("critic_history_json") or []),
        human_decision=(
            HumanDecision.model_validate(row["human_decision_json"])
            if row.get("human_decision_json")
            else None
        ),
        errors=dict(row.get("errors_json") or {}),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _band_to_routing(band: str) -> str:
    if band == "high":
        return "present_fix"
    if band == "medium":
        return "critic_loop"
    return "escalate_to_human"


class PostgresAuditStore:
    """PostgreSQL implementation writing to the `audit` schema."""

    def __init__(self, cfg: BossConfig) -> None:
        self._cfg = cfg
        self._schema_ready = False

    def _connect(self) -> psycopg.Connection[Any]:
        timeout = int(max(1, self._cfg.request_timeout_seconds))
        return psycopg.connect(
            self._cfg.pg_audit_dsn,
            connect_timeout=timeout,
            row_factory=dict_row,
            autocommit=True,
        )

    def ensure_audit_schema(self) -> None:
        """Create audit.incident_runs and audit.incident_events if absent."""
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(_AUDIT_DDL)
        self._schema_ready = True

    def _ensure_ready(self) -> None:
        if not self._schema_ready:
            self.ensure_audit_schema()

    def save_incident_run(self, report: BossReport) -> None:
        self._ensure_ready()
        now_iso = datetime.now(timezone.utc).isoformat()
        created_at = report.created_at or now_iso
        updated_at = report.updated_at or now_iso
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO audit.incident_runs (
                        thread_id, fingerprint, alert_name, service, severity, status,
                        confidence_score, confidence_band, critic_rounds,
                        incident_json, investigator_json, knowledge_json, diagnosis_json,
                        critic_history_json, human_decision_json, errors_json,
                        created_at, updated_at
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s,
                        %s, %s, %s,
                        %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb,
                        %s::jsonb, %s::jsonb, %s::jsonb,
                        %s::timestamptz, %s::timestamptz
                    )
                    ON CONFLICT (thread_id) DO UPDATE SET
                        status = EXCLUDED.status,
                        confidence_score = EXCLUDED.confidence_score,
                        confidence_band = EXCLUDED.confidence_band,
                        critic_rounds = EXCLUDED.critic_rounds,
                        investigator_json = EXCLUDED.investigator_json,
                        knowledge_json = EXCLUDED.knowledge_json,
                        diagnosis_json = EXCLUDED.diagnosis_json,
                        critic_history_json = EXCLUDED.critic_history_json,
                        human_decision_json = EXCLUDED.human_decision_json,
                        errors_json = EXCLUDED.errors_json,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (
                        report.thread_id,
                        report.incident.fingerprint,
                        report.incident.alert_name,
                        report.incident.service,
                        report.incident.severity,
                        report.status,
                        report.confidence_score,
                        report.confidence_band,
                        report.critic_rounds,
                        report.incident.model_dump_json(),
                        report.investigator_result.model_dump_json() if report.investigator_result else None,
                        report.knowledge_result.model_dump_json() if report.knowledge_result else None,
                        report.diagnosis.model_dump_json() if report.diagnosis else None,
                        json.dumps(report.critic_history, default=str),
                        report.human_decision.model_dump_json() if report.human_decision else None,
                        json.dumps(report.errors, default=str),
                        created_at,
                        updated_at,
                    ),
                )

    def append_incident_event(
        self,
        thread_id: str,
        event_type: str,
        actor: str,
        payload: Optional[dict[str, Any]] = None,
    ) -> None:
        self._ensure_ready()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO audit.incident_events (thread_id, event_type, actor, payload_json)
                    VALUES (%s, %s, %s, %s::jsonb)
                    """,
                    (thread_id, event_type, actor, json.dumps(payload or {}, default=str)),
                )

    def get_incident_by_thread(self, thread_id: str) -> Optional[BossReport]:
        self._ensure_ready()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT * FROM audit.incident_runs WHERE thread_id = %s",
                    (thread_id,),
                )
                row = cursor.fetchone()
                return _row_to_report(row) if row else None

    def list_incidents(self, limit: int = 20) -> list[BossReport]:
        self._ensure_ready()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT * FROM audit.incident_runs
                    ORDER BY updated_at DESC
                    LIMIT %s
                    """,
                    (max(1, limit),),
                )
                return [_row_to_report(row) for row in cursor.fetchall()]

    def find_active_by_fingerprint(self, fingerprint: str) -> Optional[BossReport]:
        if not fingerprint:
            return None
        self._ensure_ready()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT * FROM audit.incident_runs
                    WHERE fingerprint = %s AND status = 'awaiting_approval'
                    ORDER BY updated_at DESC
                    LIMIT 1
                    """,
                    (fingerprint,),
                )
                row = cursor.fetchone()
                return _row_to_report(row) if row else None


class InMemoryAuditStore:
    """In-memory AuditStore fallback for unit tests and offline local runs."""

    def __init__(self) -> None:
        self.runs: dict[str, BossReport] = {}
        self.events: list[dict[str, Any]] = []

    def save_incident_run(self, report: BossReport) -> None:
        self.runs[report.thread_id] = report.model_copy(deep=True)

    def append_incident_event(
        self,
        thread_id: str,
        event_type: str,
        actor: str,
        payload: Optional[dict[str, Any]] = None,
    ) -> None:
        self.events.append(
            {
                "thread_id": thread_id,
                "event_type": event_type,
                "actor": actor,
                "payload": dict(payload or {}),
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )

    def get_incident_by_thread(self, thread_id: str) -> Optional[BossReport]:
        found = self.runs.get(thread_id)
        return found.model_copy(deep=True) if found else None

    def list_incidents(self, limit: int = 20) -> list[BossReport]:
        items = list(reversed(list(self.runs.values())))[: max(1, limit)]
        return [item.model_copy(deep=True) for item in items]

    def find_active_by_fingerprint(self, fingerprint: str) -> Optional[BossReport]:
        if not fingerprint:
            return None
        for report in reversed(list(self.runs.values())):
            if report.incident.fingerprint == fingerprint and report.status == "awaiting_approval":
                return report.model_copy(deep=True)
        return None
