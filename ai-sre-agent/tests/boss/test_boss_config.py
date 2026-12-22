from __future__ import annotations

from pathlib import Path

from boss.config import load_boss_config


_ENV_KEYS = (
    "PG_HOST",
    "POSTGRES_HOST_PORT",
    "POSTGRES_DB",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "PG_AUDIT_DSN",
    "REDIS_HOST",
    "REDIS_PORT",
    "REDIS_URL",
    "BOSS_HOST",
    "BOSS_PORT",
    "BOSS_TIMEOUT_SECONDS",
    "BOSS_HIGH_CONFIDENCE_THRESHOLD",
    "BOSS_MEDIUM_CONFIDENCE_THRESHOLD",
    "BOSS_MAX_CRITIC_ROUNDS",
    "BOSS_MAX_FOLLOW_UP_ROUNDS",
    "BOSS_INVESTIGATOR_MODE",
    "BOSS_USE_PLACEHOLDERS",
    "BOSS_LLM_PROVIDER",
    "BOSS_LLM_MODEL",
    "GROQ_API_KEY",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
)


def test_load_boss_config_defaults(monkeypatch, tmp_path: Path) -> None:
    """Defaults align with docker-compose Postgres, Redis, and Boss :8090 settings."""
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)

    cfg = load_boss_config(env_file=tmp_path / "missing.env")

    assert cfg.pg_host == "localhost"
    assert cfg.pg_port == 5433
    assert cfg.pg_db == "fintech"
    assert cfg.pg_user == "fintech"
    assert cfg.pg_audit_dsn == "postgresql://fintech:fintech_dev_pass@localhost:5433/fintech"
    assert cfg.redis_url == "redis://localhost:6379/0"
    assert cfg.server_port == 8090
    assert cfg.high_confidence_threshold == 0.85
    assert cfg.medium_confidence_threshold == 0.60
    assert cfg.max_critic_rounds == 3
    assert cfg.investigator_mode == "deterministic"
    assert cfg.use_placeholders is False
    assert cfg.llm_provider is None


def test_load_boss_config_from_env_file(monkeypatch, tmp_path: Path) -> None:
    """Reads custom database, Redis, threshold, and LLM settings from .env."""
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)

    env_file = tmp_path / ".env"
    env_file.write_text(
        "POSTGRES_DB=fintech_boss\n"
        "POSTGRES_HOST_PORT=5544\n"
        "POSTGRES_USER=boss_writer\n"
        "POSTGRES_PASSWORD=secret_rw\n"
        "REDIS_HOST=redis\n"
        "REDIS_PORT=6380\n"
        "BOSS_PORT=8099\n"
        "BOSS_MAX_CRITIC_ROUNDS=2\n"
        "OPENAI_API_KEY=sk-test-123\n"
        "BOSS_LLM_MODEL=gpt-4o-mini\n",
        encoding="utf-8",
    )

    cfg = load_boss_config(env_file=env_file)

    assert cfg.pg_audit_dsn == "postgresql://boss_writer:secret_rw@localhost:5544/fintech_boss"
    assert cfg.redis_url == "redis://redis:6380/0"
    assert cfg.server_port == 8099
    assert cfg.max_critic_rounds == 2
    assert cfg.llm_provider == "openai"
    assert cfg.llm_model == "gpt-4o-mini"


def test_load_boss_config_explicit_provider_overrides_auto(monkeypatch, tmp_path: Path) -> None:
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)

    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
    monkeypatch.setenv("BOSS_LLM_PROVIDER", "gemini")

    cfg = load_boss_config(env_file=tmp_path / "missing.env")

    assert cfg.llm_provider == "gemini"
    assert cfg.gemini_api_key == "gemini-key"
