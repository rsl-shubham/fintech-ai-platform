from __future__ import annotations

from typing import Any, Optional

import docker
from docker.errors import DockerException, NotFound

from investigator.config import InvestigatorConfig, load_investigator_config


class DockerInspectionError(RuntimeError):
    """Raised when the Docker daemon cannot be queried."""


def _get_client(cfg: Optional[InvestigatorConfig] = None) -> docker.DockerClient:
    """Create a Docker client using the local environment / Docker socket."""
    config = cfg or load_investigator_config()
    try:
        return docker.from_env(timeout=int(max(1, config.request_timeout_seconds)))
    except DockerException as exc:
        raise DockerInspectionError(f"Failed to connect to Docker daemon: {exc}") from exc


def _summarize_container(container: Any) -> dict[str, Any]:
    """Extract read-only health, exit code, OOM, restart, and image metadata."""
    attrs = getattr(container, "attrs", None) or {}
    state = attrs.get("State") or {}
    config = attrs.get("Config") or {}
    host_config = attrs.get("HostConfig") or {}
    labels = config.get("Labels") or {}
    health = state.get("Health") or {}

    mem_bytes = host_config.get("Memory") or 0
    return {
        "name": getattr(container, "name", None),
        "id": getattr(container, "short_id", None),
        "service": labels.get("com.docker.compose.service"),
        "status": state.get("Status") or getattr(container, "status", None),
        "running": bool(state.get("Running", False)),
        "oom_killed": bool(state.get("OOMKilled", False)),
        "exit_code": state.get("ExitCode"),
        "error": state.get("Error") or None,
        "health_status": health.get("Status"),
        "restart_count": attrs.get("RestartCount", 0),
        "started_at": state.get("StartedAt"),
        "finished_at": state.get("FinishedAt"),
        "created_at": attrs.get("Created"),
        "image": config.get("Image"),
        "image_id": attrs.get("Image"),
        "memory_limit_bytes": mem_bytes,
        "memory_limit_mb": round(mem_bytes / (1024 * 1024), 2) if mem_bytes > 0 else None,
    }


def _matches_target(summary: dict[str, Any], target: str) -> bool:
    """Match either compose service name (payment-service) or container name (fintech-payment-service)."""
    normalized = target.strip().lstrip("/")
    return (
        summary.get("name") == normalized
        or summary.get("service") == normalized
        or summary.get("name") == f"fintech-{normalized}"
    )


def list_fintech_containers(
    service: Optional[str] = None,
    cfg: Optional[InvestigatorConfig] = None,
) -> list[dict[str, Any]]:
    """List all fintech containers (including exited/crashed ones), optionally filtered by service."""
    client = _get_client(cfg)
    try:
        containers = client.containers.list(all=True)
        summaries: list[dict[str, Any]] = []
        for container in containers:
            summary = _summarize_container(container)
            name = summary.get("name") or ""
            compose_project = (
                ((getattr(container, "attrs", None) or {}).get("Config") or {}).get("Labels") or {}
            ).get("com.docker.compose.project")
            is_fintech = name.startswith("fintech-") or compose_project in {
                "fintech-ai-platform",
                "fintech-ai-sre",
            }
            if not is_fintech:
                continue
            if service and not _matches_target(summary, service):
                continue
            summaries.append(summary)
        summaries.sort(key=lambda item: item.get("name") or "")
        return summaries
    except DockerException as exc:
        raise DockerInspectionError(f"Failed to list Docker containers: {exc}") from exc
    finally:
        client.close()


def get_container_status(
    service_or_container: str,
    cfg: Optional[InvestigatorConfig] = None,
) -> dict[str, Any]:
    """Inspect a specific fintech service/container, returning found=False if absent."""
    if not service_or_container or not service_or_container.strip():
        raise ValueError("service_or_container must not be empty.")

    matches = list_fintech_containers(service=service_or_container, cfg=cfg)
    if not matches:
        return {
            "found": False,
            "target": service_or_container.strip(),
            "message": "Container not found (service may be running outside Docker).",
        }

    return {"found": True, **matches[0]}


def get_recent_container_logs(
    service_or_container: str,
    tail: int = 50,
    cfg: Optional[InvestigatorConfig] = None,
) -> list[str]:
    """Read the last `tail` stdout/stderr lines directly from a container (useful after crashes)."""
    if not service_or_container or not service_or_container.strip():
        raise ValueError("service_or_container must not be empty.")
    if tail <= 0:
        raise ValueError("tail must be positive.")

    target = service_or_container.strip().lstrip("/")
    candidates = [target] if target.startswith("fintech-") else [f"fintech-{target}", target]

    client = _get_client(cfg)
    try:
        container = None
        for name in candidates:
            try:
                container = client.containers.get(name)
                break
            except NotFound:
                continue

        if container is None:
            return []

        raw = container.logs(tail=tail)
        if isinstance(raw, bytes):
            text = raw.decode("utf-8", errors="replace")
        else:
            text = str(raw)
        return text.splitlines()
    except DockerException as exc:
        raise DockerInspectionError(f"Failed to read logs for {target}: {exc}") from exc
    finally:
        client.close()
