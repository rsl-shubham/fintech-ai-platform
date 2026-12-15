from __future__ import annotations

from pathlib import Path

from investigator.config import load_investigator_config


def test_load_config_defaults(monkeypatch, tmp_path: Path) -> None:
    """Defaults match the local Phase 1 docker-compose ports and sre_readonly role."""
    for key in (
        "PROMETHEUS_URL",
        "LOKI_URL",
        "PG_HOST",
        "POSTGRES_HOST_PORT",
        "POSTGRES_DB",
        "SRE_READONLY_USER",
        "SRE_READONLY_PASSWORD",
        "PG_READONLY_DSN",
        "INVESTIGATOR_TIMEOUT_SECONDS",
        "GROQ_API_KEY",
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "INVESTIGATOR_LLM_PROVIDER",
        "INVESTIGATOR_LLM_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)

    cfg = load_investigator_config(env_file=tmp_path / "missing.env")

    assert cfg.prometheus_url == "http://localhost:9090"
    assert cfg.loki_url == "http://localhost:3100"
    assert cfg.pg_user == "sre_readonly"
    assert cfg.pg_port == 5433
    assert cfg.pg_db == "fintech"
    assert cfg.pg_readonly_dsn == "postgresql://sre_readonly:sre_readonly_pass@localhost:5433/fintech"
    assert cfg.request_timeout_seconds == 5.0


def test_load_config_from_env_file(monkeypatch, tmp_path: Path) -> None:
    """Reads custom values from an explicit .env file."""
    for key in (
        "PROMETHEUS_URL",
        "LOKI_URL",
        "POSTGRES_HOST_PORT",
        "POSTGRES_DB",
        "SRE_READONLY_PASSWORD",
        "PG_READONLY_DSN",
    ):
        monkeypatch.delenv(key, raising=False)

    env_file = tmp_path / ".env"
    env_file.write_text(
        "POSTGRES_DB=fintech_test\n"
        "POSTGRES_HOST_PORT=5544\n"
        "SRE_READONLY_PASSWORD=secret_ro\n"
        "PROMETHEUS_URL=http://prometheus:9090/\n",
        encoding="utf-8",
    )

    cfg = load_investigator_config(env_file=env_file)

    assert cfg.prometheus_url == "http://prometheus:9090"
    assert cfg.pg_readonly_dsn == "postgresql://sre_readonly:secret_ro@localhost:5544/fintech_test"


def test_load_config_auto_detects_gemini(monkeypatch, tmp_path: Path) -> None:
    for key in ("GROQ_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "INVESTIGATOR_LLM_PROVIDER"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-gemini-key")

    cfg = load_investigator_config(env_file=tmp_path / "missing.env")

    assert cfg.llm_provider == "gemini"
    assert cfg.gemini_api_key == "dummy-gemini-key"
