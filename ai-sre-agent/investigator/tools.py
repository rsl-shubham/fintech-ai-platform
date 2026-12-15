from __future__ import annotations

import json
from typing import Any, Callable, Optional

from langchain_core.tools import BaseTool, tool

from investigator import database, docker as docker_tool, loki, prometheus
from investigator.config import InvestigatorConfig, load_investigator_config

_MAX_TOOL_OUTPUT_CHARS = 8000


def _to_tool_json(payload: Any) -> str:
    """Serialize tool output safely and cap size for LLM context budgets."""
    text = json.dumps(payload, default=str)
    if len(text) > _MAX_TOOL_OUTPUT_CHARS:
        return text[:_MAX_TOOL_OUTPUT_CHARS] + '... [truncated]"}'
    return text


def _safe_tool_call(fn: Callable[[], Any]) -> str:
    """Run a read-only tool and return structured JSON, surfacing errors gracefully."""
    try:
        return _to_tool_json(fn())
    except Exception as exc:
        return _to_tool_json({"error": f"{type(exc).__name__}: {exc}"})


def build_investigator_tools(cfg: Optional[InvestigatorConfig] = None) -> list[BaseTool]:
    """Create @tool-decorated read-only Investigator tools bound to `cfg`."""
    config = cfg or load_investigator_config()

    @tool
    def check_prometheus_metrics(service: Optional[str] = None) -> str:
        """Fetch live Prometheus firing alerts, target health (up), HTTP 5xx rate, HikariCP pool stats, JVM heap ratio, and fintech counters.

        Args:
            service: Optional microservice name such as 'payment-service', 'ledger-service', or 'clearing-service'.
        """
        return _safe_tool_call(lambda: prometheus.get_service_metrics_snapshot(service=service, cfg=config))

    @tool
    def query_prometheus_promql(promql: str) -> str:
        """Run an instant read-only PromQL query against Prometheus for deeper metric details.

        Args:
            promql: A valid PromQL expression, e.g. 'hikaricp_connections_active{application="payment-service"}'.
        """
        return _safe_tool_call(lambda: prometheus.query_instant(promql=promql, cfg=config))

    @tool
    def query_prometheus_trend(promql: str, minutes: int = 15, step: str = "60s") -> str:
        """Run a range PromQL query over the last N minutes to inspect how a metric changed over time.

        Args:
            promql: A valid PromQL expression.
            minutes: Lookback window in minutes (default 15).
            step: Prometheus step interval (default '60s').
        """
        return _safe_tool_call(
            lambda: prometheus.query_range(promql=promql, minutes=minutes, step=step, cfg=config)
        )

    @tool
    def check_service_error_logs(service: str, minutes: int = 15, limit: int = 25) -> str:
        """Fetch recent WARN/ERROR/exception logs for a fintech microservice from Loki (INFO heartbeats excluded).

        Args:
            service: Microservice name ('payment-service', 'ledger-service', or 'clearing-service').
            minutes: Lookback window in minutes (default 15).
            limit: Maximum number of log entries to return (default 25).
        """
        return _safe_tool_call(
            lambda: loki.get_service_error_logs(service=service, minutes=minutes, limit=limit, cfg=config)
        )

    @tool
    def check_recent_service_logs(
        service: str,
        minutes: int = 15,
        limit: int = 25,
        search_regex: Optional[str] = None,
    ) -> str:
        """Fetch recent logs (including INFO) for a microservice from Loki, optionally filtered by regex.

        Args:
            service: Microservice name ('payment-service', 'ledger-service', or 'clearing-service').
            minutes: Lookback window in minutes (default 15).
            limit: Maximum number of log entries to return (default 25).
            search_regex: Optional case-insensitive regex to filter log lines.
        """
        return _safe_tool_call(
            lambda: loki.get_recent_service_logs(
                service=service,
                minutes=minutes,
                limit=limit,
                search_regex=search_regex,
                cfg=config,
            )
        )

    @tool
    def check_db_connections(limit: int = 20) -> str:
        """Inspect PostgreSQL pg_stat_activity for connection state counts and active/stuck SQL queries."""
        return _safe_tool_call(lambda: database.get_db_connection_activity(cfg=config, limit=limit))

    @tool
    def check_ledger_balance() -> str:
        """Check PostgreSQL ledger.ledger_entries DEBIT vs CREDIT totals and list any imbalanced transactions."""
        return _safe_tool_call(lambda: database.get_ledger_balance_summary(cfg=config))

    @tool
    def check_clearing_dlq(limit: int = 10) -> str:
        """Inspect clearing.dlq_records (Kafka Dead Letter Queue) and rejected ISO 20022 clearing batches."""
        return _safe_tool_call(lambda: database.get_clearing_dlq_summary(cfg=config, limit=limit))

    @tool
    def check_outbox_and_payments() -> str:
        """Check payment statuses, unpublished Kafka outbox backlogs, and recent PCI PAN scan violations."""
        return _safe_tool_call(lambda: database.get_outbox_and_payment_summary(cfg=config))

    @tool
    def run_readonly_sql(sql: str) -> str:
        """Execute a single read-only SELECT or WITH SQL query against PostgreSQL via the sre_readonly role.

        Args:
            sql: A single SELECT or WITH query (mutations and multiple statements are blocked).
        """
        return _safe_tool_call(lambda: database.run_readonly_query(sql=sql, cfg=config))

    @tool
    def check_docker_container(service_or_container: str) -> str:
        """Inspect a fintech Docker container's status, health, OOMKilled flag, exit code, restart count, and image.

        Args:
            service_or_container: Service or container name (e.g. 'payment-service' or 'fintech-payment-service').
        """
        return _safe_tool_call(lambda: docker_tool.get_container_status(service_or_container, cfg=config))

    @tool
    def check_container_crash_logs(service_or_container: str, tail: int = 40) -> str:
        """Read the last N stdout/stderr lines directly from a Docker container (useful if it crashed before shipping logs).

        Args:
            service_or_container: Service or container name (e.g. 'payment-service').
            tail: Number of trailing lines to read (default 40).
        """
        return _safe_tool_call(
            lambda: docker_tool.get_recent_container_logs(service_or_container, tail=tail, cfg=config)
        )

    return [
        check_prometheus_metrics,
        query_prometheus_promql,
        query_prometheus_trend,
        check_service_error_logs,
        check_recent_service_logs,
        check_db_connections,
        check_ledger_balance,
        check_clearing_dlq,
        check_outbox_and_payments,
        run_readonly_sql,
        check_docker_container,
        check_container_crash_logs,
    ]
