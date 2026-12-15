from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import httpx
import pytest

from investigator import loki
from investigator.config import InvestigatorConfig
from investigator.loki import LokiQueryError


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


def _mock_response(payload: dict, status_code: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.json.return_value = payload
    if status_code >= 400:
        resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            "error",
            request=httpx.Request("GET", "http://localhost:3100/loki/api/v1/query_range"),
            response=httpx.Response(status_code),
        )
    else:
        resp.raise_for_status.return_value = None
    return resp


def test_query_logs_parses_ecs_json_and_plain_text() -> None:
    ecs_line = json.dumps(
        {
            "@timestamp": "2026-12-14T09:00:00.000Z",
            "log.level": "ERROR",
            "log.logger": "com.fintech.sre.payment.PaymentService",
            "message": "HikariPool-1 - Connection is not available",
            "error.type": "java.sql.SQLTransientConnectionException",
            "error.stack_trace": "trace-line",
        }
    )
    payload = {
        "status": "success",
        "data": {
            "resultType": "streams",
            "result": [
                {
                    "stream": {"service": "payment-service", "container": "fintech-payment-service"},
                    "values": [
                        ["1734166700000000000", "plain startup text"],
                        ["1734166800000000000", ecs_line],
                    ],
                }
            ],
        },
    }
    mock_client = MagicMock()
    mock_client.get.return_value = _mock_response(payload)

    with patch("investigator.loki.httpx.Client") as mock_cls:
        mock_cls.return_value.__enter__.return_value = mock_client
        logs = loki.query_logs('{service="payment-service"}', minutes=15, limit=10, cfg=_make_cfg())

    assert len(logs) == 2
    # Sorted backward (newest first)
    assert logs[0]["level"] == "ERROR"
    assert logs[0]["error_type"] == "java.sql.SQLTransientConnectionException"
    assert "HikariPool-1" in logs[0]["message"]
    assert logs[1]["message"] == "plain startup text"


def test_query_logs_parses_nested_spring_boot_ecs_json() -> None:
    nested_ecs_line = json.dumps(
        {
            "@timestamp": "2026-12-14T09:22:14.570741625Z",
            "log": {
                "level": "ERROR",
                "logger": "com.fintech.sre.ledger.LedgerService",
            },
            "service": {"name": "ledger-service"},
            "message": "Ledger imbalance rejected",
            "error": {
                "type": "com.fintech.sre.ledger.LedgerImbalanceException",
                "message": "Debits != Credits",
                "stack_trace": "at LedgerService.java:42",
            },
        }
    )
    payload = {
        "status": "success",
        "data": {
            "resultType": "streams",
            "result": [
                {
                    "stream": {"service": "ledger-service"},
                    "values": [["1734166800000000000", nested_ecs_line]],
                }
            ],
        },
    }
    mock_client = MagicMock()
    mock_client.get.return_value = _mock_response(payload)

    with patch("investigator.loki.httpx.Client") as mock_cls:
        mock_cls.return_value.__enter__.return_value = mock_client
        logs = loki.query_logs('{service="ledger-service"}', cfg=_make_cfg())

    assert len(logs) == 1
    assert logs[0]["level"] == "ERROR"
    assert logs[0]["logger"] == "com.fintech.sre.ledger.LedgerService"
    assert logs[0]["error_type"] == "com.fintech.sre.ledger.LedgerImbalanceException"
    assert logs[0]["error_message"] == "Debits != Credits"
    assert logs[0]["stack_trace"] == "at LedgerService.java:42"


def test_get_service_error_logs_builds_logql_regex_query() -> None:
    with patch.object(loki, "query_logs", return_value=[]) as mock_q:
        loki.get_service_error_logs("clearing-service", minutes=30, limit=25, cfg=_make_cfg())

    mock_q.assert_called_once()
    kwargs = mock_q.call_args.kwargs
    assert '{service="clearing-service"}' in kwargs["logql"]
    assert '!= "\\"level\\":\\"INFO\\""' in kwargs["logql"]
    assert '|~' in kwargs["logql"]
    assert kwargs["minutes"] == 30
    assert kwargs["limit"] == 25


def test_get_labels_returns_list() -> None:
    mock_client = MagicMock()
    mock_client.get.return_value = _mock_response({"status": "success", "data": ["container", "service"]})

    with patch("investigator.loki.httpx.Client") as mock_cls:
        mock_cls.return_value.__enter__.return_value = mock_client
        labels = loki.get_labels(cfg=_make_cfg())

    assert labels == ["container", "service"]


def test_query_logs_raises_on_http_error() -> None:
    mock_client = MagicMock()
    mock_client.get.return_value = _mock_response({}, status_code=500)

    with patch("investigator.loki.httpx.Client") as mock_cls:
        mock_cls.return_value.__enter__.return_value = mock_client
        with pytest.raises(LokiQueryError):
            loki.query_logs('{service="payment-service"}', cfg=_make_cfg())
