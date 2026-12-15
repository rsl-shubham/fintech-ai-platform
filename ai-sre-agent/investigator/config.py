from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

# Resolve repo-root .env relative to this file (ai-sre-agent/investigator/config.py)
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_ENV_FILE = _PROJECT_ROOT / ".env"


@dataclass(frozen=True)
class InvestigatorConfig:
    """Read-only connection settings for the Investigator Agent."""

    prometheus_url: str
    loki_url: str
    pg_host: str
    pg_port: int
    pg_db: str
    pg_user: str
    pg_password: str
    pg_readonly_dsn: str
    request_timeout_seconds: float
    llm_provider: Optional[str] = None
    llm_model: Optional[str] = None
    groq_api_key: Optional[str] = None
    openai_api_key: Optional[str] = None
    gemini_api_key: Optional[str] = None
    max_tool_iterations: int = 6


def load_investigator_config(env_file: Optional[Path] = None) -> InvestigatorConfig:
    """Load Investigator settings from environment variables and the repo-root .env."""
    target_env = env_file if env_file is not None else _DEFAULT_ENV_FILE
    if target_env.exists():
        load_dotenv(dotenv_path=target_env, override=False)

    pg_host = os.getenv("PG_HOST", "localhost")
    pg_port = int(os.getenv("POSTGRES_HOST_PORT", "5433"))
    pg_db = os.getenv("POSTGRES_DB", "fintech")
    pg_user = os.getenv("SRE_READONLY_USER", "sre_readonly")
    pg_password = os.getenv("SRE_READONLY_PASSWORD", "sre_readonly_pass")

    pg_dsn = os.getenv(
        "PG_READONLY_DSN",
        f"postgresql://{pg_user}:{pg_password}@{pg_host}:{pg_port}/{pg_db}",
    )

    groq_api_key = os.getenv("GROQ_API_KEY") or None
    openai_api_key = os.getenv("OPENAI_API_KEY") or None
    gemini_api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or None
    raw_provider = (os.getenv("INVESTIGATOR_LLM_PROVIDER") or "auto").strip().lower()
    if raw_provider == "auto":
        if groq_api_key:
            llm_provider = "groq"
        elif gemini_api_key:
            llm_provider = "gemini"
        elif openai_api_key:
            llm_provider = "openai"
        else:
            llm_provider = None
    else:
        llm_provider = raw_provider or None

    return InvestigatorConfig(
        prometheus_url=os.getenv("PROMETHEUS_URL", "http://localhost:9090").rstrip("/"),
        loki_url=os.getenv("LOKI_URL", "http://localhost:3100").rstrip("/"),
        pg_host=pg_host,
        pg_port=pg_port,
        pg_db=pg_db,
        pg_user=pg_user,
        pg_password=pg_password,
        pg_readonly_dsn=pg_dsn,
        request_timeout_seconds=float(os.getenv("INVESTIGATOR_TIMEOUT_SECONDS", "5.0")),
        llm_provider=llm_provider,
        llm_model=os.getenv("INVESTIGATOR_LLM_MODEL") or None,
        groq_api_key=groq_api_key,
        openai_api_key=openai_api_key,
        gemini_api_key=gemini_api_key,
        max_tool_iterations=int(os.getenv("INVESTIGATOR_MAX_TOOL_ITERATIONS", "6")),
    )
