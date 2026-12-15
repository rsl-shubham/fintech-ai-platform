from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from docker.errors import DockerException, NotFound

from investigator import docker as docker_tool
from investigator.docker import DockerInspectionError


def _fake_container(
    name: str,
    service: str,
    status: str = "running",
    running: bool = True,
    oom_killed: bool = False,
    exit_code: int = 0,
    restart_count: int = 0,
    memory_bytes: int = 268435456,
    health: str = "healthy",
    image: str = "fintech-ai-platform-payment-service:latest",
    project: str = "fintech-ai-platform",
    log_bytes: bytes = b"line 1\nline 2\n",
) -> MagicMock:
    c = MagicMock()
    c.name = name
    c.short_id = "abc123def456"
    c.status = status
    c.logs.return_value = log_bytes
    c.attrs = {
        "Created": "2026-12-10T10:00:00Z",
        "RestartCount": restart_count,
        "Image": "sha256:1111",
        "State": {
            "Status": status,
            "Running": running,
            "OOMKilled": oom_killed,
            "ExitCode": exit_code,
            "Error": "Killed" if oom_killed else "",
            "StartedAt": "2026-12-10T10:00:01Z",
            "FinishedAt": "2026-12-10T10:05:00Z" if not running else "0001-01-01T00:00:00Z",
            "Health": {"Status": health},
        },
        "Config": {
            "Image": image,
            "Labels": {
                "com.docker.compose.service": service,
                "com.docker.compose.project": project,
            },
        },
        "HostConfig": {
            "Memory": memory_bytes,
        },
    }
    return c


def test_list_fintech_containers_filters_non_fintech_and_service() -> None:
    c1 = _fake_container("fintech-payment-service", "payment-service")
    c2 = _fake_container(
        "fintech-ledger-service",
        "ledger-service",
        status="exited",
        running=False,
        oom_killed=True,
        exit_code=137,
        restart_count=3,
    )
    c_other = _fake_container("unrelated-app", "other", project="other-proj")

    mock_client = MagicMock()
    mock_client.containers.list.return_value = [c2, c_other, c1]

    with patch.object(docker_tool, "_get_client", return_value=mock_client):
        all_fintech = docker_tool.list_fintech_containers()
        ledger_only = docker_tool.list_fintech_containers(service="ledger-service")

    assert [c["name"] for c in all_fintech] == ["fintech-ledger-service", "fintech-payment-service"]
    assert len(ledger_only) == 1
    assert ledger_only[0]["oom_killed"] is True
    assert ledger_only[0]["exit_code"] == 137
    assert ledger_only[0]["restart_count"] == 3
    assert ledger_only[0]["memory_limit_mb"] == 256.0
    assert mock_client.close.call_count == 2


def test_get_container_status_handles_missing_container_gracefully() -> None:
    with patch.object(docker_tool, "list_fintech_containers", return_value=[]):
        status = docker_tool.get_container_status("payment-service")

    assert status["found"] is False
    assert status["target"] == "payment-service"


def test_get_recent_container_logs_resolves_fintech_prefix_and_decodes_lines() -> None:
    c1 = _fake_container(
        "fintech-payment-service",
        "payment-service",
        log_bytes=b'{"message":"started"}\n{"message":"OutOfMemoryError"}\n',
    )
    mock_client = MagicMock()
    mock_client.containers.get.side_effect = [c1]

    with patch.object(docker_tool, "_get_client", return_value=mock_client):
        lines = docker_tool.get_recent_container_logs("payment-service", tail=10)

    mock_client.containers.get.assert_called_once_with("fintech-payment-service")
    assert lines == ['{"message":"started"}', '{"message":"OutOfMemoryError"}']
    mock_client.close.assert_called_once()


def test_get_recent_container_logs_returns_empty_when_not_found() -> None:
    mock_client = MagicMock()
    mock_client.containers.get.side_effect = NotFound("missing")

    with patch.object(docker_tool, "_get_client", return_value=mock_client):
        lines = docker_tool.get_recent_container_logs("payment-service", tail=10)

    assert lines == []
    mock_client.close.assert_called_once()


def test_list_fintech_containers_raises_on_docker_exception() -> None:
    mock_client = MagicMock()
    mock_client.containers.list.side_effect = DockerException("socket error")

    with patch.object(docker_tool, "_get_client", return_value=mock_client):
        with pytest.raises(DockerInspectionError, match="socket error"):
            docker_tool.list_fintech_containers()

    mock_client.close.assert_called_once()
