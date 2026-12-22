from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx

from investigator.config import InvestigatorConfig, load_investigator_config

_DEFAULT_ERROR_REGEX = "(?i)(error|exception|timeout|hikari|sqlstate|outofmemory|rejected)"
_MAX_STACK_TRACE_CHARS = 1500


class LokiQueryError(RuntimeError):
    """Raised when a Loki HTTP API request fails or returns an error status."""


def _get_json(
    path: str,
    params: Optional[dict[str, Any]] = None,
    cfg: Optional[InvestigatorConfig] = None,
) -> dict[str, Any]:
    """Execute a read-only GET request against the Loki HTTP API."""
    config = cfg or load_investigator_config()
    url = f"{config.loki_url}{path}"
    try:
        with httpx.Client(timeout=config.request_timeout_seconds) as client:
            response = client.get(url, params=params)
            response.raise_for_status()
            payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise LokiQueryError(f"Loki request to {url} failed: {exc}") from exc

    if payload.get("status") != "success":
        raise LokiQueryError(f"Loki query error: {payload}")

    return payload


def _format_loki_timestamp(timestamp_ns: str) -> str:
    """Convert a Loki nanosecond epoch string to an ISO-8601 UTC timestamp."""
    try:
        seconds = int(timestamp_ns) / 1_000_000_000
        return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return str(timestamp_ns)


def _parse_log_line(raw_line: str) -> dict[str, Any]:
    """Parse Spring Boot ECS JSON logs into compact fields, falling back to raw text."""
    try:
        parsed = json.loads(raw_line)
    except (TypeError, ValueError):
        return {"message": raw_line}

    if not isinstance(parsed, dict):
        return {"message": raw_line}

    log_fields = parsed.get("log") if isinstance(parsed.get("log"), dict) else {}
    error_fields = parsed.get("error") if isinstance(parsed.get("error"), dict) else {}

    entry: dict[str, Any] = {
        "level": log_fields.get("level") or parsed.get("log.level") or parsed.get("level"),
        "logger": log_fields.get("logger") or parsed.get("log.logger") or parsed.get("logger_name"),
        "message": parsed.get("message") or raw_line,
    }
    if parsed.get("@timestamp"):
        entry["ecs_timestamp"] = parsed["@timestamp"]

    error_type = error_fields.get("type") or parsed.get("error.type")
    error_message = error_fields.get("message") or parsed.get("error.message")
    stack_trace = error_fields.get("stack_trace") or parsed.get("error.stack_trace")
    if error_type:
        entry["error_type"] = error_type
    if error_message:
        entry["error_message"] = error_message
    if isinstance(stack_trace, str) and stack_trace:
        entry["stack_trace"] = stack_trace[:_MAX_STACK_TRACE_CHARS]

    return {k: v for k, v in entry.items() if v is not None}


def get_labels(cfg: Optional[InvestigatorConfig] = None) -> list[str]:
    """Fetch available log label names from Loki."""
    payload = _get_json("/loki/api/v1/labels", cfg=cfg)
    data = payload.get("data", [])
    return list(data) if isinstance(data, list) else []


def query_logs(
    logql: str,
    minutes: int = 15,
    limit: int = 50,
    direction: str = "backward",
    cfg: Optional[InvestigatorConfig] = None,
) -> list[dict[str, Any]]:
    """Run a LogQL range query over the last `minutes` and return parsed log entries."""
    if not logql or not logql.strip():
        raise ValueError("LogQL query must not be empty.")
    if minutes <= 0:
        raise ValueError("minutes must be positive.")
    if limit <= 0:
        raise ValueError("limit must be positive.")
    if direction not in {"forward", "backward"}:
        raise ValueError("direction must be 'forward' or 'backward'.")

    end_time = datetime.now(timezone.utc)
    start_time = end_time - timedelta(minutes=minutes)
    params = {
        "query": logql.strip(),
        "start": str(int(start_time.timestamp() * 1_000_000_000)),
        "end": str(int(end_time.timestamp() * 1_000_000_000)),
        "limit": limit,
        "direction": direction,
    }
    payload = _get_json("/loki/api/v1/query_range", params=params, cfg=cfg)

    entries: list[dict[str, Any]] = []
    streams = payload.get("data", {}).get("result", [])
    for stream in streams:
        labels = stream.get("stream", {})
        for pair in stream.get("values", []):
            if len(pair) < 2:
                continue
            timestamp_ns, raw_line = str(pair[0]), str(pair[1])
            parsed = _parse_log_line(raw_line)
            entries.append(
                {
                    "timestamp_ns": timestamp_ns,
                    "timestamp": _format_loki_timestamp(timestamp_ns),
                    "labels": labels,
                    **parsed,
                }
            )

    entries.sort(key=lambda item: int(item["timestamp_ns"]) if item["timestamp_ns"].isdigit() else 0, reverse=(direction == "backward"))
    return entries[:limit]


def get_recent_service_logs(
    service: str,
    minutes: int = 15,
    limit: int = 50,
    search_regex: Optional[str] = None,
    cfg: Optional[InvestigatorConfig] = None,
) -> list[dict[str, Any]]:
    """Fetch recent logs for a service, optionally filtered by a case-insensitive regex."""
    if not service or not service.strip():
        raise ValueError("service must not be empty.")

    safe_service = service.strip().replace('"', '\\"')
    logql = f'{{service="{safe_service}"}}'
    if search_regex:
        safe_regex = search_regex.replace('"', '\\"')
        logql = f'{logql} |~ "{safe_regex}"'

    return query_logs(logql=logql, minutes=minutes, limit=limit, cfg=cfg)


def get_service_error_logs(
    service: str,
    minutes: int = 15,
    limit: int = 50,
    cfg: Optional[InvestigatorConfig] = None,
) -> list[dict[str, Any]]:
    """Fetch recent error, exception, timeout, or domain-failure logs for a service."""
    if not service or not service.strip():
        raise ValueError("service must not be empty.")

    safe_service = service.strip().replace('"', '\\"')
    # Exclude normal ECS INFO heartbeats (e.g., Kafka consumer group messages) at Loki query time.
    logql = f'{{service="{safe_service}"}} != "\\"level\\":\\"INFO\\"" |~ "{_DEFAULT_ERROR_REGEX}"'
    return query_logs(logql=logql, minutes=minutes, limit=limit, cfg=cfg)
