from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from boss.models import InvestigatorResult, KnowledgeCitation, KnowledgeResult, KnowledgeStep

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
            "Loki logged LEDGER_IMBALANCE: ledger-service rejected 3 unbalanced entries with HTTP 422.",
            "PostgreSQL shows the stored ledger is still balanced (DEBIT == CREDIT).",
        ],
        "summary": "ledger-service rejected 3 unbalanced ledger entries (HTTP 422). Nothing was saved, so the ledger is balanced.",
        "metrics": {"ledger_imbalance_rejected_5m": 3},
        "database": {"is_balanced": True},
    },
    "ClearingDlqPileup": {
        "service": "clearing-service",
        "findings": [
            "Messages routed to clearing.dlq in last 5m: 14.",
            "Clearing DLQ contains 14 PENDING_REVIEW records in clearing.dlq_records (error_reason='Routed to clearing.dlq').",
            "clearing-service logged 'Routing poison message to clearing.dlq' because the ledger-service call failed.",
        ],
        "summary": "Settlement messages are piling up on clearing.dlq because clearing-service could not reach ledger-service.",
        "metrics": {"clearing_dlq_routed_5m": 14},
        "database": {"dlq_count": 14, "error_reason": "Routed to clearing.dlq"},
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
        "section_title": "Fix",
        "summary": "Verify OOMKilled=true (exit code 137), raise container memory limits, and tune -Xmx.",
        "steps": [
            ("Confirm OOMKilled=true and exit code 137 in Docker inspect output.", "docker inspect fintech-payment-service", False),
            ("Increase container memory limit and set JAVA_TOOL_OPTIONS -Xmx below 75% of container limit.", None, True),
            ("Restart the affected service container and verify /actuator/health and Prometheus up == 1.", "curl -fsS http://localhost:8081/actuator/health", False),
        ],
    },
    "HikariPoolExhaustionPending": {
        "doc_path": "runbooks/db-pool-exhaustion.md",
        "section_title": "Fix",
        "summary": "Inspect pg_stat_activity for blocked transactions and verify Hikari pool sizing vs max_connections.",
        "steps": [
            ("Identify long-running/blocking PIDs in pg_stat_activity.", None, False),
            ("Terminate blocking idle-in-transaction sessions after human approval.", "SELECT pg_terminate_backend(<pid>);", True),
        ],
    },
    "LedgerImbalanceDetected": {
        "doc_path": "runbooks/ledger-imbalance.md",
        "section_title": "Fix",
        "summary": "The unbalanced entry was rejected with HTTP 422 and nothing was saved, so the ledger data needs no repair.",
        "steps": [
            ("Find the LEDGER_IMBALANCE log lines in ledger-service to see which caller sent the entry.", None, False),
            ("Fix the amounts in the caller. Do not change ledger data, because nothing was saved.", None, False),
        ],
    },
    "ClearingDlqPileup": {
        "doc_path": "runbooks/kafka-dlq-pileup.md",
        "section_title": "Fix",
        "summary": "Read the real reason in the clearing-service log, fix the cause, then resend the messages after approval.",
        "steps": [
            ("Read the real reason in Loki.", '{service="clearing-service"} |= "Routing poison message"', False),
            ("Fix the cause first, for example start ledger-service if it is down.", None, False),
            ("Check clearing.clearing_batches for the msg_id, then send the raw_payload to clearing.outbound.",
             "docker exec -it fintech-kafka /opt/kafka/bin/kafka-console-producer.sh --bootstrap-server localhost:9092 --topic clearing.outbound",
             True),
        ],
    },
    "HighHttp5xxRate": {
        "doc_path": "runbooks/bad-deploy-error-spike.md",
        "section_title": "Fix",
        "summary": "Check health of downstream services called synchronously or roll back faulty deployment.",
        "steps": [
            ("Check health of downstream services (ledger-service, payment-service).", "curl -fsS http://localhost:8082/actuator/health", False),
            ("Restore unhealthy downstream service or roll back faulty release.", None, True),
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
    """Static placeholder KnowledgePort implementation matching KnowledgeReport."""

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
    ) -> KnowledgeResult:
        if self._raise_error is not None:
            raise self._raise_error
        if self._override_result is not None:
            return self._override_result

        now = datetime.now(timezone.utc).isoformat()
        fixture = _KNOWLEDGE_FIXTURES.get(alert_name or "")
        if fixture is None:
            citation = KnowledgeCitation(source="runbooks/general-triage.md", section="Overview")
            return KnowledgeResult(
                answered_at=now,
                query=query,
                alert_name=alert_name,
                service=service,
                answer_found=True,
                summary=f"Placeholder guidance for '{query}' on '{service or 'all'}'.",
                recommended_steps=[
                    KnowledgeStep(
                        instruction="Verify service /actuator/health and review recent error logs.",
                        citations=[citation],
                    )
                ],
                citations=[citation],
                documents_used=[citation.source],
            )

        citation = KnowledgeCitation(source=fixture["doc_path"], section=fixture["section_title"])
        steps = [
            KnowledgeStep(
                instruction=instruction,
                command=cmd,
                command_verified=True if cmd else None,
                needs_approval=needs_approval,
                citations=[citation],
            )
            for instruction, cmd, needs_approval in fixture["steps"]
        ]
        return KnowledgeResult(
            answered_at=now,
            query=query,
            alert_name=alert_name,
            service=service,
            answer_found=True,
            summary=fixture["summary"],
            recommended_steps=steps,
            citations=[citation],
            documents_used=[citation.source],
        )
