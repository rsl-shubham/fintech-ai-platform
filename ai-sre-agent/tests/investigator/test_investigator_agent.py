from __future__ import annotations

from typing import Any, Optional, Sequence
from unittest.mock import patch

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from investigator import agent
from investigator.config import InvestigatorConfig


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


def test_infer_service_from_alert_and_hint() -> None:
    assert agent._infer_service("LedgerImbalanceDetected", None, "") == "ledger-service"
    assert agent._infer_service(None, None, "HikariPool timeout on payment-service") == "payment-service"
    assert agent._infer_service("ServiceDown", "clearing-service", "") == "clearing-service"


def _container_findings(**container: Any) -> list[str]:
    item = {"found": True, "name": "fintech-ledger-service", "running": False, "restart_count": 0, **container}
    findings, _ = agent._summarize_findings({}, {}, {}, {"items": [item]}, {})
    return findings


def test_exit_code_137_is_an_oom_kill_only_when_docker_says_so() -> None:
    oom = _container_findings(oom_killed=True, exit_code=137)
    assert any("OOM kill" in f and "OOMKilled=true" in f for f in oom)

    killed = _container_findings(oom_killed=False, exit_code=137)
    assert any("SIGKILL" in f and "not an OOM kill" in f for f in killed)
    assert not any("suffered an OOM kill" in f for f in killed)


def test_dlq_reason_is_read_from_the_clearing_logs() -> None:
    logs = {
        "error_logs": {
            "clearing-service": [
                {"message": "Routing poison message to clearing.dlq key=abc reason=Ledger reconciliation failed"},
                {"message": "Routing poison message to clearing.dlq key=def reason=Ledger reconciliation failed"},
                {"message": "java.net.SocketTimeoutException: Read timed out"},
            ]
        }
    }
    db_evidence = {"clearing_dlq": {"dlq_by_status": [{"status": "PENDING_REVIEW", "count": 2}]}}
    findings, _ = agent._summarize_findings({}, logs, db_evidence, {}, {})

    assert any("always 'Routed to clearing.dlq'" in f for f in findings)
    assert "Reasons for DLQ messages in the clearing-service logs: Ledger reconciliation failed." in findings


def test_default_groq_model_is_not_shut_down() -> None:
    from boss import llm as boss_llm

    assert agent.DEFAULT_GROQ_MODEL == boss_llm.DEFAULT_GROQ_MODEL == "openai/gpt-oss-120b"


def test_investigate_detects_oom_kill_and_combines_sources() -> None:
    metrics_snapshot = {
        "service_filter": "payment-service",
        "firing_alerts": [{"name": "ServiceDown", "state": "firing"}],
        "metrics": {
            "targets_up": [
                {"metric": {"instance": "host.docker.internal:8081"}, "value": 0.0},
            ],
            "hikari_pending": [],
            "jvm_heap_ratio": [{"metric": {"application": "payment-service"}, "value": 0.92}],
            "http_5xx_rate": [],
        },
    }
    container_status = {
        "found": True,
        "name": "fintech-payment-service",
        "service": "payment-service",
        "status": "exited",
        "running": False,
        "oom_killed": True,
        "exit_code": 137,
        "restart_count": 4,
    }

    with patch("investigator.agent.prometheus.get_service_metrics_snapshot", return_value=metrics_snapshot), patch(
        "investigator.agent.loki.get_service_error_logs",
        return_value=[{"level": "ERROR", "message": "java.lang.OutOfMemoryError: Java heap space"}],
    ), patch(
        "investigator.agent.loki.get_recent_service_logs",
        return_value=[{"level": "INFO", "message": "Shutting down"}],
    ), patch(
        "investigator.agent.docker_tool.get_container_status",
        return_value=container_status,
    ), patch(
        "investigator.agent.docker_tool.get_recent_container_logs",
        return_value=["OutOfMemoryError"],
    ):
        report = agent.investigate(alert_name="ServiceDown", service="payment-service", cfg=_make_cfg())

    assert report.agent_name == "investigator"
    assert report.service == "payment-service"
    assert report.errors == {}
    assert any("OOM kill" in f for f in report.findings)
    assert any("DOWN (up == 0)" in f for f in report.findings)
    assert any("JVM heap usage is high (92.0%)" in f for f in report.findings)
    assert "payment-service" in report.containers["crash_tail_logs"]


def test_investigate_detects_ledger_imbalance_and_survives_partial_failure() -> None:
    with patch(
        "investigator.agent.prometheus.get_service_metrics_snapshot",
        side_effect=RuntimeError("prometheus unreachable"),
    ), patch(
        "investigator.agent.loki.get_service_error_logs",
        return_value=[],
    ), patch(
        "investigator.agent.loki.get_recent_service_logs",
        return_value=[],
    ), patch(
        "investigator.agent.database.get_ledger_balance_summary",
        return_value={
            "totals_by_currency_and_type": [],
            "imbalanced_transactions": [{"transaction_id": "tx-99", "debit_minor": 500, "credit_minor": 0}],
            "is_balanced": False,
        },
    ), patch(
        "investigator.agent.docker_tool.get_container_status",
        return_value={"found": True, "name": "fintech-ledger-service", "running": True, "exit_code": 0},
    ):
        report = agent.investigate(alert_name="LedgerImbalanceDetected", cfg=_make_cfg())

    assert report.service == "ledger-service"
    assert "prometheus" in report.errors
    assert any("Ledger imbalance detected" in f for f in report.findings)
    assert any("Partial probe failures" in f for f in report.findings)


def test_investigate_reports_clean_healthy_state() -> None:
    with patch(
        "investigator.agent.prometheus.get_service_metrics_snapshot",
        return_value={"firing_alerts": [], "metrics": {"targets_up": [{"metric": {"instance": "8081"}, "value": 1.0}]}},
    ), patch("investigator.agent.loki.get_service_error_logs", return_value=[]), patch(
        "investigator.agent.loki.get_recent_service_logs", return_value=[]
    ), patch(
        "investigator.agent.database.get_db_connection_activity",
        return_value={"state_counts": [{"state": "idle", "count": 9}], "active_queries": []},
    ), patch(
        "investigator.agent.database.get_ledger_balance_summary",
        return_value={"totals_by_currency_and_type": [], "imbalanced_transactions": [], "is_balanced": True},
    ), patch(
        "investigator.agent.database.get_clearing_dlq_summary",
        return_value={"dlq_by_status": [], "recent_dlq_records": [], "rejected_clearing_batches": []},
    ), patch(
        "investigator.agent.database.get_outbox_and_payment_summary",
        return_value={
            "payment_statuses": [],
            "payment_outbox_pending": {"unpublished_count": 0},
            "ledger_outbox_pending": {"unpublished_count": 0},
            "recent_pci_violations": [],
        },
    ), patch(
        "investigator.agent.docker_tool.list_fintech_containers",
        return_value=[{"found": True, "name": "fintech-payment-service", "running": True, "exit_code": 0}],
    ):
        report = agent.investigate(cfg=_make_cfg())

    assert report.errors == {}
    assert report.findings == []
    assert "No anomalies detected" in report.summary


def test_investigate_detects_hikari_dlq_5xx_and_pci_findings() -> None:
    metrics_snapshot = {
        "service_filter": "clearing-service",
        "firing_alerts": [],
        "metrics": {
            "targets_up": [],
            "hikari_pending": [{"metric": {"application": "payment-service"}, "value": 6.0}],
            "jvm_heap_ratio": [],
            "http_5xx_rate": [{"metric": {"application": "payment-service"}, "value": 0.12}],
            "clearing_dlq_routed_5m": [{"metric": {}, "value": 4.0}],
            "pci_violations_5m": [{"metric": {}, "value": 2.0}],
        },
    }
    with patch(
        "investigator.agent.prometheus.get_service_metrics_snapshot",
        return_value=metrics_snapshot,
    ), patch("investigator.agent.loki.get_service_error_logs", return_value=[]), patch(
        "investigator.agent.loki.get_recent_service_logs", return_value=[]
    ), patch(
        "investigator.agent.database.get_clearing_dlq_summary",
        return_value={
            "dlq_by_status": [{"status": "FAILED", "count": 4}],
            "recent_dlq_records": [],
            "rejected_clearing_batches": [{"msg_id": "msg-1", "rejection_code": "AM17"}],
        },
    ), patch(
        "investigator.agent.database.get_outbox_and_payment_summary",
        return_value={
            "payment_statuses": [],
            "payment_outbox_pending": {"unpublished_count": 2},
            "ledger_outbox_pending": {"unpublished_count": 0},
            "recent_pci_violations": [{"scanned_target": "smoke", "findings_count": 1}],
        },
    ), patch(
        "investigator.agent.docker_tool.get_container_status",
        return_value={"found": True, "name": "fintech-clearing-service", "running": True, "exit_code": 0},
    ):
        report = agent.investigate(alert_name="ClearingDlqPileup", cfg=_make_cfg())

    assert any("6 pending HikariCP DB connection" in f for f in report.findings)
    assert any("HTTP 5xx error rate is 12.0%" in f for f in report.findings)
    assert any("Messages routed to clearing.dlq in last 5m: 4" in f for f in report.findings)
    assert any("PCI PAN violations detected in last 5m: 2" in f for f in report.findings)
    assert any("Clearing DLQ contains 4 record(s)" in f for f in report.findings)
    assert any("rejected ISO 20022 clearing batch(es)" in f for f in report.findings)
    assert any("Unpublished outbox backlog detected" in f for f in report.findings)
    assert any("recent PCI PAN scan violation(s)" in f for f in report.findings)


class _ScriptedToolChatModel(BaseChatModel):
    """Minimal scripted ChatModel to test real LangGraph @tool loops without network calls."""

    responses: list[AIMessage]
    bound_tool_names: list[str] = []
    call_log: list[bool] = []

    @property
    def _llm_type(self) -> str:
        return "scripted-test"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> "_ScriptedToolChatModel":
        # Share `responses` and `call_log` references across bound/unbound invocations.
        bound = self.model_copy(
            update={"bound_tool_names": [getattr(t, "name", str(t)) for t in tools]}
        )
        bound.responses = self.responses
        bound.call_log = self.call_log
        return bound

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: Optional[list[str]] = None,
        run_manager: Optional[Any] = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.call_log.append(bool(self.bound_tool_names))
        next_msg = self.responses.pop(0)
        return ChatResult(generations=[ChatGeneration(message=next_msg)])


def test_create_investigator_llm_requires_api_key() -> None:
    with pytest.raises(RuntimeError, match="No LLM provider configured"):
        agent.create_investigator_llm(_make_cfg())


def test_create_investigator_llm_instantiates_gemini_provider() -> None:
    cfg = InvestigatorConfig(
        prometheus_url="http://localhost:9090",
        loki_url="http://localhost:3100",
        pg_host="localhost",
        pg_port=5433,
        pg_db="fintech",
        pg_user="sre_readonly",
        pg_password="sre_readonly_pass",
        pg_readonly_dsn="postgresql://sre_readonly:sre_readonly_pass@localhost:5433/fintech",
        request_timeout_seconds=3.0,
        llm_provider="gemini",
        llm_model="gemini-3.5-flash-lite",
        gemini_api_key="dummy-gemini-key",
    )
    with patch("langchain_google_genai.ChatGoogleGenerativeAI") as mock_gemini:
        agent.create_investigator_llm(cfg)

    mock_gemini.assert_called_once_with(
        model="gemini-3.5-flash-lite",
        google_api_key="dummy-gemini-key",
    )


def test_investigate_with_llm_calls_followup_tools_when_needed() -> None:
    scripted = _ScriptedToolChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call-1",
                        "name": "check_prometheus_metrics",
                        "args": {"service": "payment-service"},
                    }
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {"id": "call-2", "name": "check_db_connections", "args": {"limit": 10}},
                    {
                        "id": "call-3",
                        "name": "check_service_error_logs",
                        "args": {"service": "payment-service", "minutes": 15, "limit": 10},
                    },
                ],
            ),
            AIMessage(
                content=(
                    "HikariCP pool is exhausted on payment-service.\n"
                    "- Prometheus shows 8 pending HikariCP connections on payment-service.\n"
                    "- PostgreSQL pg_stat_activity shows an active query locked for 42s.\n"
                    "- Loki logged SQLTransientConnectionException timeouts."
                )
            ),
        ]
    )

    with patch(
        "investigator.tools.prometheus.get_service_metrics_snapshot",
        return_value={"metrics": {"hikari_pending": [{"value": 8.0}]}},
    ), patch(
        "investigator.tools.database.get_db_connection_activity",
        return_value={"state_counts": [{"state": "active", "count": 10}], "active_queries": [{"pid": 123}]},
    ), patch(
        "investigator.tools.loki.get_service_error_logs",
        return_value=[{"level": "ERROR", "message": "SQLTransientConnectionException"}],
    ):
        report = agent.investigate_with_llm(
            alert_name="HikariPoolExhaustionPending",
            service="payment-service",
            cfg=_make_cfg(),
            llm=scripted,
        )

    assert report.agent_name == "investigator"
    assert report.mode == "llm"
    assert report.errors == {}
    assert [t["tool"] for t in report.tool_trace] == [
        "check_prometheus_metrics",
        "check_db_connections",
        "check_service_error_logs",
    ]
    assert len(report.findings) == 3
    assert "tool_results" in report.metrics
    assert "tool_results" in report.database
    assert "tool_results" in report.logs


def test_investigate_with_llm_respects_max_tool_iterations_circuit_breaker() -> None:
    cfg = InvestigatorConfig(
        prometheus_url="http://localhost:9090",
        loki_url="http://localhost:3100",
        pg_host="localhost",
        pg_port=5433,
        pg_db="fintech",
        pg_user="sre_readonly",
        pg_password="sre_readonly_pass",
        pg_readonly_dsn="postgresql://sre_readonly:sre_readonly_pass@localhost:5433/fintech",
        request_timeout_seconds=3.0,
        max_tool_iterations=1,
    )
    scripted = _ScriptedToolChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {"id": "call-1", "name": "check_ledger_balance", "args": {}},
                ],
            ),
            AIMessage(content="- Ledger balance checked within 1 tool-call budget."),
        ]
    )

    with patch(
        "investigator.tools.database.get_ledger_balance_summary",
        return_value={"is_balanced": True},
    ):
        report = agent.investigate_with_llm(
            alert_name="LedgerImbalanceDetected",
            cfg=cfg,
            llm=scripted,
        )

    assert len(report.tool_trace) == 1
    assert report.findings == ["Ledger balance checked within 1 tool-call budget."]
    assert scripted.call_log == [True, False]
