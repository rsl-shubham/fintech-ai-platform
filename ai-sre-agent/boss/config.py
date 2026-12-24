from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

# Resolve repo-root .env relative to this file (ai-sre-agent/boss/config.py)
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_ENV_FILE = _PROJECT_ROOT / ".env"


@dataclass(frozen=True)
class BossConfig:
    """Configuration for the Boss Agent coordinator, persistence, and HTTP server."""

    pg_host: str
    pg_port: int
    pg_db: str
    pg_user: str
    pg_password: str
    pg_audit_dsn: str
    redis_host: str
    redis_port: int
    redis_url: str
    server_host: str = "0.0.0.0"
    server_port: int = 8090
    request_timeout_seconds: float = 10.0
    high_confidence_threshold: float = 0.85
    medium_confidence_threshold: float = 0.60
    max_critic_rounds: int = 3
    max_follow_up_rounds: int = 3
    investigator_mode: str = "deterministic"
    use_placeholders: bool = False
    llm_provider: Optional[str] = None
    llm_model: Optional[str] = None
    groq_api_key: Optional[str] = None
    openai_api_key: Optional[str] = None
    gemini_api_key: Optional[str] = None


def _resolve_llm_provider(
    raw_provider: str,
    groq_api_key: Optional[str],
    gemini_api_key: Optional[str],
    openai_api_key: Optional[str],
) -> Optional[str]:
    """Resolve LLM provider explicitly or auto-detect from available API keys."""
    normalized = raw_provider.strip().lower()
    if normalized != "auto":
        return normalized or None
    if groq_api_key:
        return "groq"
    if gemini_api_key:
        return "gemini"
    if openai_api_key:
        return "openai"
    return None


def load_boss_config(env_file: Optional[Path] = None) -> BossConfig:
    """Load Boss settings from environment variables and the repo-root .env."""
    target_env = env_file if env_file is not None else _DEFAULT_ENV_FILE
    if target_env.exists():
        load_dotenv(dotenv_path=target_env, override=False)

    pg_host = os.getenv("PG_HOST", "localhost")
    pg_port = int(os.getenv("POSTGRES_HOST_PORT", "5433"))
    pg_db = os.getenv("POSTGRES_DB", "fintech")
    pg_user = os.getenv("POSTGRES_USER", "fintech")
    pg_password = os.getenv("POSTGRES_PASSWORD", "fintech_dev_pass")
    pg_audit_dsn = os.getenv(
        "PG_AUDIT_DSN",
        f"postgresql://{pg_user}:{pg_password}@{pg_host}:{pg_port}/{pg_db}",
    )

    redis_host = os.getenv("REDIS_HOST", "localhost")
    redis_port = int(os.getenv("REDIS_PORT", "6379"))
    redis_url = os.getenv("REDIS_URL", f"redis://{redis_host}:{redis_port}/0")

    groq_api_key = os.getenv("GROQ_API_KEY") or None
    openai_api_key = os.getenv("OPENAI_API_KEY") or None
    gemini_api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or None
    llm_provider = _resolve_llm_provider(
        os.getenv("BOSS_LLM_PROVIDER") or "auto",
        groq_api_key=groq_api_key,
        gemini_api_key=gemini_api_key,
        openai_api_key=openai_api_key,
    )

    return BossConfig(
        pg_host=pg_host,
        pg_port=pg_port,
        pg_db=pg_db,
        pg_user=pg_user,
        pg_password=pg_password,
        pg_audit_dsn=pg_audit_dsn,
        redis_host=redis_host,
        redis_port=redis_port,
        redis_url=redis_url,
        server_host=os.getenv("BOSS_HOST", "0.0.0.0"),
        server_port=int(os.getenv("BOSS_PORT", "8090")),
        request_timeout_seconds=float(os.getenv("BOSS_TIMEOUT_SECONDS", "10.0")),
        high_confidence_threshold=float(os.getenv("BOSS_HIGH_CONFIDENCE_THRESHOLD", "0.85")),
        medium_confidence_threshold=float(os.getenv("BOSS_MEDIUM_CONFIDENCE_THRESHOLD", "0.60")),
        max_critic_rounds=max(0, int(os.getenv("BOSS_MAX_CRITIC_ROUNDS", "3"))),
        max_follow_up_rounds=max(1, int(os.getenv("BOSS_MAX_FOLLOW_UP_ROUNDS", "3"))),
        investigator_mode=(os.getenv("BOSS_INVESTIGATOR_MODE", "deterministic").strip().lower() or "deterministic"),
        use_placeholders=os.getenv("BOSS_USE_PLACEHOLDERS", "false").strip().lower() in {"1", "true", "yes"},
        llm_provider=llm_provider,
        llm_model=os.getenv("BOSS_LLM_MODEL") or None,
        groq_api_key=groq_api_key,
        openai_api_key=openai_api_key,
        gemini_api_key=gemini_api_key,
    )
