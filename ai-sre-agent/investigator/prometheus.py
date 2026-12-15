from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx

from investigator.config import InvestigatorConfig, load_investigator_config


class PrometheusQueryError(RuntimeError):
    """Raised when a Prometheus HTTP API request fails or returns an error status."""


def _parse_float(raw: Any) -> Optional[float]:
    """Convert Prometheus string sample values to finite floats when possible."""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _get_json(
    path: str,
    params: Optional[dict[str, Any]] = None,
    cfg: Optional[InvestigatorConfig] = None,
) -> dict[str, Any]:
    """Execute a read-only GET request against the Prometheus HTTP API."""
    config = cfg or load_investigator_config()
    url = f"{config.prometheus_url}{path}"
    try:
        with httpx.Client(timeout=config.request_timeout_seconds) as client:
            response = client.get(url, params=params)
            response.raise_for_status()
            payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise PrometheusQueryError(f"Prometheus request to {url} failed: {exc}") from exc

    if payload.get("status") != "success":
        error_msg = payload.get("error") or payload.get("errorType") or "unknown error"
        raise PrometheusQueryError(f"Prometheus query error: {error_msg}")

    return payload.get("data", {})


def query_instant(
    promql: str,
    cfg: Optional[InvestigatorConfig] = None,
) -> list[dict[str, Any]]:
    """Run an instant PromQL query and return normalized metric samples."""
    if not promql or not promql.strip():
        raise ValueError("PromQL query must not be empty.")

    data = _get_json("/api/v1/query", params={"query": promql.strip()}, cfg=cfg)
    results: list[dict[str, Any]] = []
    for item in data.get("result", []):
        sample = item.get("value") or []
        timestamp = float(sample[0]) if len(sample) >= 1 else None
        value = _parse_float(sample[1]) if len(sample) >= 2 else None
        results.append(
            {
                "metric": item.get("metric", {}),
                "timestamp": timestamp,
                "value": value,
            }
        )
    return results


def query_range(
    promql: str,
    minutes: int = 15,
    step: str = "30s",
    cfg: Optional[InvestigatorConfig] = None,
) -> list[dict[str, Any]]:
    """Run a range PromQL query over the last `minutes` and return time series."""
    if not promql or not promql.strip():
        raise ValueError("PromQL query must not be empty.")
    if minutes <= 0:
        raise ValueError("minutes must be positive.")

    end_time = datetime.now(timezone.utc)
    start_time = end_time - timedelta(minutes=minutes)
    params = {
        "query": promql.strip(),
        "start": start_time.isoformat(),
        "end": end_time.isoformat(),
        "step": step,
    }
    data = _get_json("/api/v1/query_range", params=params, cfg=cfg)

    series: list[dict[str, Any]] = []
    for item in data.get("result", []):
        samples = [
            {
                "timestamp": float(pair[0]),
                "value": _parse_float(pair[1]),
            }
            for pair in item.get("values", [])
            if len(pair) >= 2
        ]
        series.append(
            {
                "metric": item.get("metric", {}),
                "samples": samples,
            }
        )
    return series


def get_firing_alerts(cfg: Optional[InvestigatorConfig] = None) -> list[dict[str, Any]]:
    """Fetch currently firing or pending alerts from Prometheus."""
    data = _get_json("/api/v1/alerts", cfg=cfg)
    active: list[dict[str, Any]] = []
    for alert in data.get("alerts", []):
        if alert.get("state") in {"firing", "pending"}:
            active.append(
                {
                    "name": alert.get("labels", {}).get("alertname"),
                    "state": alert.get("state"),
                    "severity": alert.get("labels", {}).get("severity"),
                    "labels": alert.get("labels", {}),
                    "annotations": alert.get("annotations", {}),
                    "active_at": alert.get("activeAt"),
                }
            )
    return active


def get_service_metrics_snapshot(
    service: Optional[str] = None,
    cfg: Optional[InvestigatorConfig] = None,
) -> dict[str, Any]:
    """Collect key SRE health, pool, heap, 5xx, and fintech business metrics."""
    app_filter = f'application="{service}"' if service else ""
    app_selector = f"{{{app_filter}}}" if app_filter else ""
    status_selector = f'{{status=~"5..",{app_filter}}}' if app_filter else '{status=~"5.."}'
    heap_selector = f'{{area="heap",{app_filter}}}' if app_filter else '{area="heap"}'

    queries = {
        "targets_up": 'up{job="fintech-microservices"}',
        "http_5xx_rate": (
            f"sum(rate(http_server_requests_seconds_count{status_selector}[1m])) by (application) "
            f"/ clamp_min(sum(rate(http_server_requests_seconds_count{app_selector}[1m])) by (application), 0.001)"
        ),
        "hikari_pending": f"hikaricp_connections_pending{app_selector}",
        "hikari_active": f"hikaricp_connections_active{app_selector}",
        "hikari_max": f"hikaricp_connections_max{app_selector}",
        "jvm_heap_ratio": (
            f"sum(jvm_memory_used_bytes{heap_selector}) by (application) "
            f"/ clamp_min(sum(jvm_memory_max_bytes{heap_selector}) by (application), 1)"
        ),
        "ledger_imbalance_rejected_5m": "increase(fintech_ledger_imbalance_rejected_total[5m])",
        "clearing_rejections_5m": "increase(fintech_clearing_rejections_total[5m])",
        "clearing_dlq_routed_5m": "increase(fintech_clearing_dlq_routed_total[5m])",
        "pci_violations_5m": "increase(fintech_compliance_pci_violations_total[5m])",
    }

    metrics: dict[str, Any] = {}
    for name, promql in queries.items():
        metrics[name] = query_instant(promql, cfg=cfg)

    return {
        "service_filter": service,
        "firing_alerts": get_firing_alerts(cfg=cfg),
        "metrics": metrics,
    }
