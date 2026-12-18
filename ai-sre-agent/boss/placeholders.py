from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from boss.models import InvestigatorResult, KnowledgeChunk, KnowledgeResult

_INVESTIGATOR_FIXTURES: dict[str, dict] = {
    "ServiceDown": {
        "service": "payment-service",
        "findings": [
            "Container fintech-payment-service suffered an OOM kill (exit_code=137, restarts=4).",
            "Prometheus target host.docker.internal:8081 is DOWN (up == 0).",
            "payment-service JVM heap usage reached 94.2% prior to termination.",
        ],
        "summary": "payment-service terminated with exit code 137 (OOMKilled) after JVM heap reached 94.2%.",
        "metrics": {"targets_up": [{"instance": "host.docker.internal:8081", "value": 0.0}], "jvm_heap_ratio": 0.942},
        "logs": {"error_logs": [{"level": "ERROR", "message": "java.lang.OutOfMemoryError: Java heap space"}]},
        "containers": {"oom_killed": True, "exit_code": 137, "restart_count": 4, "memory_limit_mb": 256},
    },
    "HikariPoolExhaustionPending": {
        "service": "payment-service",
        "findings": [
            "payment-service has 12 pending HikariCP DB connections (hikaricp_connections_pending=12).",
            "PostgreSQL pg_stat_activity shows 15 active queries waiting on row locks for >35s.",
            "Loki logged SQLTransientConnectionException: Connection is not available after 3000ms.",
        ],
        "summary": "HikariCP connection pool exhausted on payment-service due to long-running blocked DB queries.",
        "metrics": {"hikari_pending": 12, "hikari_active": 15, "hikari_max": 15},
        "logs": {"error_logs": [{"level": "ERROR", "message": "HikariPool-1 - Connection is not available"}]},
        "database": {"active_queries": [{"pid": 412, "duration_seconds": 38.4, "state": "active"}]},
    },
    "LedgerImbalanceDetected": {
        "service": "ledger-service",
        "findings": [
            "Ledger imbalance rejections in last 5m: 3.",
            "Ledger imbalance detected across 1 transaction (DEBIT=10000500 minor, CREDIT=10000000 minor, diff=500 minor).",
            "Loki logged LEDGER_IMBALANCE error in LedgerService.",
        ],
        "summary": "Double-entry ledger imbalance detected in ledger-service (500 minor unit discrepancy).",
        "metrics": {"ledger_imbalance_rejected_5m": 3},
        "database": {"is_balanced": False, "debit_minor": 10000500, "credit_minor": 10000000, "diff_minor": 500},
    },
    "ClearingDlqPileup": {
        "service": "clearing-service",
        "findings": [
            "Messages routed to clearing.dlq in last 5m: 14.",
            "Clearing DLQ contains 14 FAILED records in clearing.dlq_records (error_reason='InvalidISO20022Format').",
        ],
        "summary": "Malformed clearing messages are piling up on clearing.dlq in clearing-service.",
        "metrics": {"clearing_dlq_routed_5m": 14},
        "database": {"dlq_count": 14, "error_reason": "InvalidISO20022Format"},
    },
    "HighHttp5xxRate": {
        "service": "payment-service",
        "findings": [
            "payment-service HTTP 5xx error rate is 14.5% (> 5%).",
            "Loki shows downstream 503 errors calling ledger-service /api/v1/ledger/transactions.",
        ],
        "summary": "payment-service 5xx error rate spiked to 14.5% due to downstream dependency failures.",
        "metrics": {"http_5xx_rate": 0.145},
        "logs": {"error_logs": [{"level": "ERROR", "message": "503 Service Unavailable from ledger-service"}]},
    },
}

_KNOWLEDGE_FIXTURES: dict[str, dict] = {
    "ServiceDown": {
        "doc_path": "runbooks/oom-kill.md",
        "section_title": "Mitigation & Heap Tuning",
        "chunk_id": "oom-kill#mitigation",
        "content": "Verify Docker OOMKilled=true and exit code 137. Increase container memory limit and align -Xmx <= 75% of container RAM, then inspect heap dump before rolling restart.",
        "steps": [
            "Confirm OOMKilled=true and exit code 137 in Docker inspect output.",
            "Increase container memory limit and set JAVA_TOOL_OPTIONS -Xmx below 75% of container limit.",
            "Restart the affected service container and verify /actuator/health and Prometheus up == 1.",
        ],
    },
    "HikariPoolExhaustionPending": {
        "doc_path": "runbooks/db-pool-exhaustion.md",
        "section_title": "Resolving HikariCP Saturation",
        "chunk_id": "db-pool-exhaustion#resolution",
        "content": "Inspect pg_stat_activity for blocked or long-running transactions holding locks. Identify offending query/caller, verify hikari maximum-pool-size vs Postgres max_connections (80), and terminate blocking idle-in-transaction sessions after approval.",
        "steps": [
            "Identify long-running/blocking PIDs in pg_stat_activity.",
            "Verify total Hikari max pool sizes across services remain under Postgres max_connections=80.",
            "Mitigate the blocking transaction/caller and confirm hikaricp_connections_pending drops to 0.",
        ],
    },
    "LedgerImbalanceDetected": {
        "doc_path": "runbooks/ledger-imbalance.md",
        "section_title": "Double-Entry Reconciliation & Freeze Protocol",
        "chunk_id": "ledger-imbalance#reconciliation",
        "content": "Any DEBIT != CREDIT discrepancy violates double-entry accounting rules. Freeze affected settlement batch payouts, inspect ledger.ledger_entries by transaction_id, and post a compensating balanced adjustment journal entry after finance sign-off.",
        "steps": [
            "Hold automated settlement payouts for the affected merchant/transaction.",
            "Inspect imbalanced transaction_id rows in ledger.ledger_entries.",
            "Prepare and approve a balanced compensating journal posting to restore DEBIT == CREDIT.",
        ],
    },
    "ClearingDlqPileup": {
        "doc_path": "runbooks/kafka-dlq-pileup.md",
        "section_title": "Clearing DLQ Triage & Replay",
        "chunk_id": "kafka-dlq-pileup#triage",
        "content": "Inspect clearing.dlq_records error_reason and ISO 20022 pacs.008 schema validation errors. Fix malformed upstream payloads before replaying DLQ messages; never purge DLQ without audit.",
        "steps": [
            "Inspect error_reason and message_key in clearing.dlq_records.",
            "Fix schema/IBAN validation issue in upstream producer or reject invalid batch.",
            "Replay corrected payloads to clearing.outbound and verify DLQ growth stops.",
        ],
    },
    "HighHttp5xxRate": {
        "doc_path": "runbooks/http-5xx-spike.md",
        "section_title": "Error Spike Triage & Rollback",
        "chunk_id": "http-5xx-spike#triage",
        "content": "Correlate 5xx spike start time with downstream service health and recent deployments. Check dependent service /actuator/health (e.g. ledger-service for refunds) or roll back faulty deployment.",
        "steps": [
            "Check health of downstream services called synchronously (ledger-service, payment-service).",
            "Inspect recent error stack traces in Loki and compare with recent deployment changes.",
            "Restore unhealthy downstream service or roll back faulty release.",
        ],
    },
}


class StaticMockInvestigator:
    """Static placeholder InvestigatorPort implementation for standalone Boss development."""

    def __init__(
        self,
        override_result: Optional[InvestigatorResult] = None,
        raise_error: Optional[Exception] = None,
    ) -> None:
        self._override_result = override_result
        self._raise_error = raise_error

    def investigate(
        self,
        alert_name: Optional[str] = None,
        service: Optional[str] = None,
        query_hint: str = "",
        minutes: int = 15,
    ) -> InvestigatorResult:
        if self._raise_error is not None:
            raise self._raise_error
        if self._override_result is not None:
            return self._override_result

        fixture = _INVESTIGATOR_FIXTURES.get(alert_name or "")
        if fixture is None:
            resolved_service = service or "payment-service"
            return InvestigatorResult(
                investigated_at=datetime.now(timezone.utc).isoformat(),
                mode="placeholder",
                alert_name=alert_name,
                service=resolved_service,
                query_hint=query_hint,
                findings=[
                    f"[placeholder] Checked Prometheus, Loki, PostgreSQL, and Docker for {resolved_service}.",
                    f"[placeholder] Observed anomaly matching hint: {query_hint or alert_name or 'ad-hoc check'}.",
                ],
                summary=f"Placeholder live evidence collected for {resolved_service}.",
            )

        return InvestigatorResult(
            investigated_at=datetime.now(timezone.utc).isoformat(),
            mode="placeholder",
            alert_name=alert_name,
            service=service or fixture["service"],
            query_hint=query_hint,
            findings=list(fixture["findings"]),
            summary=fixture["summary"],
            metrics=dict(fixture.get("metrics", {})),
            logs=dict(fixture.get("logs", {})),
            database=dict(fixture.get("database", {})),
            containers=dict(fixture.get("containers", {})),
        )


class StaticMockKnowledge:
    """Static placeholder KnowledgePort implementation for standalone Boss development."""

    def __init__(
        self,
        override_result: Optional[KnowledgeResult] = None,
        raise_error: Optional[Exception] = None,
    ) -> None:
        self._override_result = override_result
        self._raise_error = raise_error

    def search(
        self,
        query: str,
        alert_name: Optional[str] = None,
        service: Optional[str] = None,
        top_k: int = 5,
    ) -> KnowledgeResult:
        if self._raise_error is not None:
            raise self._raise_error
        if self._override_result is not None:
            return self._override_result

        fixture = _KNOWLEDGE_FIXTURES.get(alert_name or "")
        if fixture is None:
            chunk = KnowledgeChunk(
                chunk_id="general-triage#overview",
                doc_path="runbooks/general-triage.md",
                section_title="General Service Triage",
                content=(
                    f"Placeholder runbook guidance for query '{query}' on service '{service or 'all'}': "
                    "check service health, recent logs, and DB connectivity before taking action."
                ),
                score=0.72,
                metadata={"service": service or "general", "doc_type": "runbook", "placeholder": True},
            )
            return KnowledgeResult(
                query=query,
                chunks=[chunk],
                recommended_steps=["Verify service /actuator/health and review recent error logs."],
                citations=[f"{chunk.doc_path}#{chunk.section_title}"],
            )

        chunk = KnowledgeChunk(
            chunk_id=fixture["chunk_id"],
            doc_path=fixture["doc_path"],
            section_title=fixture["section_title"],
            content=fixture["content"],
            score=0.92,
            metadata={"alert_name": alert_name, "service": service or "fintech", "doc_type": "runbook"},
        )
        return KnowledgeResult(
            query=query,
            chunks=[chunk][:top_k],
            recommended_steps=list(fixture["steps"]),
            citations=[f"{chunk.doc_path}#{chunk.section_title}"],
        )
