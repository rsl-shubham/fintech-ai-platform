from __future__ import annotations

import json
from unittest.mock import patch

from langchain_core.tools import BaseTool

from investigator.config import InvestigatorConfig
from investigator.tools import _to_tool_json, build_investigator_tools


def _make_cfg() -> InvestigatorConfig:
    return InvestigatorConfig(
        prometheus_url="http://localhost:9090",
        loki_url="http://localhost:3100",
        pg_host="localhost",
        pg_port=5433,
        pg_db="fintech",
        pg_user="sre_readonly",
        pg_password="sre_readonly_pass",
        pg_readonly_dsn="postgresql://sre_readonly:sre_readonly_pass@localhost:5433/fintech",
        request_timeout_seconds=3.0,
    )


def test_build_investigator_tools_exposes_all_readonly_tools() -> None:
    tools = build_investigator_tools(_make_cfg())
    names = {t.name for t in tools}

    assert all(isinstance(t, BaseTool) for t in tools)
    assert names == {
        "check_prometheus_metrics",
        "query_prometheus_promql",
        "query_prometheus_trend",
        "check_service_error_logs",
        "check_recent_service_logs",
        "check_db_connections",
        "check_ledger_balance",
        "check_clearing_dlq",
        "check_outbox_and_payments",
        "run_readonly_sql",
        "check_docker_container",
        "check_container_crash_logs",
    }
    assert all(t.description for t in tools)


def test_run_readonly_sql_tool_returns_json_error_on_mutation() -> None:
    tools = {t.name: t for t in build_investigator_tools(_make_cfg())}
    raw = tools["run_readonly_sql"].invoke({"sql": "DELETE FROM payment.payments"})
    parsed = json.loads(raw)

    assert "error" in parsed
    assert "ReadOnlyQueryError" in parsed["error"]


def test_tools_delegate_to_underlying_modules() -> None:
    tools = {t.name: t for t in build_investigator_tools(_make_cfg())}

    with patch(
        "investigator.tools.prometheus.get_service_metrics_snapshot",
        return_value={"firing_alerts": [], "metrics": {"targets_up": []}},
    ) as mock_prom, patch(
        "investigator.tools.database.get_ledger_balance_summary",
        return_value={"is_balanced": True},
    ) as mock_db, patch(
        "investigator.tools.docker_tool.get_container_status",
        return_value={"found": True, "running": True},
    ) as mock_docker:
        prom_out = json.loads(tools["check_prometheus_metrics"].invoke({"service": "payment-service"}))
        db_out = json.loads(tools["check_ledger_balance"].invoke({}))
        docker_out = json.loads(tools["check_docker_container"].invoke({"service_or_container": "payment-service"}))

    assert prom_out["firing_alerts"] == []
    assert db_out["is_balanced"] is True
    assert docker_out["running"] is True
    mock_prom.assert_called_once()
    mock_db.assert_called_once()
    mock_docker.assert_called_once()


def test_to_tool_json_truncates_large_payloads() -> None:
    huge = {"data": "x" * 10000}
    text = _to_tool_json(huge)
    assert "[truncated]" in text
    assert len(text) < 8100
