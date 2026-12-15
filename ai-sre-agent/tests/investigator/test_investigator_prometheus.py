from __future__ import annotations

from unittest.mock import MagicMock, patch

import httpx
import pytest

from investigator import prometheus
from investigator.config import InvestigatorConfig
from investigator.prometheus import PrometheusQueryError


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


def _mock_httpx_response(payload: dict, status_code: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.json.return_value = payload
    if status_code >= 400:
        resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            "error",
            request=httpx.Request("GET", "http://localhost:9090/api/v1/query"),
            response=httpx.Response(status_code),
        )
    else:
        resp.raise_for_status.return_value = None
    return resp


def test_query_instant_parses_vector_samples() -> None:
    payload = {
        "status": "success",
        "data": {
            "resultType": "vector",
            "result": [
                {
                    "metric": {"job": "fintech-microservices", "instance": "host.docker.internal:8081"},
                    "value": [1733820000.0, "1"],
                },
                {
                    "metric": {"job": "fintech-microservices", "instance": "host.docker.internal:8082"},
                    "value": [1733820000.0, "NaN"],
                },
            ],
        },
    }
    mock_client = MagicMock()
    mock_client.get.return_value = _mock_httpx_response(payload)

    with patch("investigator.prometheus.httpx.Client") as mock_cls:
        mock_cls.return_value.__enter__.return_value = mock_client
        results = prometheus.query_instant('up{job="fintech-microservices"}', cfg=_make_cfg())

    assert len(results) == 2
    assert results[0]["value"] == 1.0
    assert results[1]["value"] is None


def test_query_instant_raises_on_prometheus_error_payload() -> None:
    payload = {"status": "error", "errorType": "bad_data", "error": "parse error"}
    mock_client = MagicMock()
    mock_client.get.return_value = _mock_httpx_response(payload)

    with patch("investigator.prometheus.httpx.Client") as mock_cls:
        mock_cls.return_value.__enter__.return_value = mock_client
        with pytest.raises(PrometheusQueryError, match="parse error"):
            prometheus.query_instant("invalid((", cfg=_make_cfg())


def test_query_range_parses_matrix_series() -> None:
    payload = {
        "status": "success",
        "data": {
            "resultType": "matrix",
            "result": [
                {
                    "metric": {"application": "payment-service"},
                    "values": [[1733820000.0, "0.12"], [1733820030.0, "0.85"]],
                }
            ],
        },
    }
    mock_client = MagicMock()
    mock_client.get.return_value = _mock_httpx_response(payload)

    with patch("investigator.prometheus.httpx.Client") as mock_cls:
        mock_cls.return_value.__enter__.return_value = mock_client
        series = prometheus.query_range("jvm_memory_used_bytes", minutes=10, cfg=_make_cfg())

    assert len(series) == 1
    assert series[0]["metric"]["application"] == "payment-service"
    assert [s["value"] for s in series[0]["samples"]] == [0.12, 0.85]


def test_get_firing_alerts_filters_active_only() -> None:
    payload = {
        "status": "success",
        "data": {
            "alerts": [
                {
                    "labels": {"alertname": "HikariPoolExhaustionPending", "severity": "critical"},
                    "annotations": {"summary": "Pool pressure"},
                    "state": "firing",
                    "activeAt": "2026-12-10T10:00:00Z",
                },
                {
                    "labels": {"alertname": "ServiceDown", "severity": "critical"},
                    "annotations": {},
                    "state": "inactive",
                },
            ]
        },
    }
    mock_client = MagicMock()
    mock_client.get.return_value = _mock_httpx_response(payload)

    with patch("investigator.prometheus.httpx.Client") as mock_cls:
        mock_cls.return_value.__enter__.return_value = mock_client
        alerts = prometheus.get_firing_alerts(cfg=_make_cfg())

    assert len(alerts) == 1
    assert alerts[0]["name"] == "HikariPoolExhaustionPending"
    assert alerts[0]["state"] == "firing"


def test_get_service_metrics_snapshot_builds_service_filtered_queries() -> None:
    with patch.object(prometheus, "query_instant", return_value=[]) as mock_q, patch.object(
        prometheus, "get_firing_alerts", return_value=[]
    ):
        snapshot = prometheus.get_service_metrics_snapshot(service="payment-service", cfg=_make_cfg())

    assert snapshot["service_filter"] == "payment-service"
    assert "hikari_pending" in snapshot["metrics"]
    called_promqls = [call.args[0] for call in mock_q.call_args_list]
    assert any('hikaricp_connections_pending{application="payment-service"}' == q for q in called_promqls)
