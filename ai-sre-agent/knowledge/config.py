"""
Config — all Knowledge Agent settings in one place.

Database logins are read from the .env file in the project root. This is the same
file that docker-compose.yml and the Investigator Agent use, so every part of the
project shares the same settings and no password is written in the code.

There are two database logins:
  - admin    (fintech)      — only for loading documents: creates and fills the table
  - readonly (sre_readonly) — for searching: can read, but can never change data
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

# ── Folders ────────────────────────────────────────────
# This file is <project root>/ai-sre-agent/knowledge/config.py
DOCS_BASE_DIR = Path(__file__).resolve().parents[1]      # ai-sre-agent/
PROJECT_ROOT = Path(__file__).resolve().parents[2]       # folder with docker-compose.yml
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"

# ── Database table ─────────────────────────────────────
DB_SCHEMA = "rag"
TABLE_NAME = "chunks"

# ── Embedding model ────────────────────────────────────
# If you change the model, also change the dimensions, then reload all documents
# with: python -m knowledge.store
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_DIMENSIONS = 384

# ── Search ─────────────────────────────────────────────
RRF_K = 60               # Reciprocal Rank Fusion constant (standard value)

# ── Reranking ──────────────────────────────────────────
RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L6-v2"
RERANKER_MAX_TOKENS = 512    # question + chunk together; anything longer is cut off
RERANK_CANDIDATES = 20       # how many chunks hybrid search passes to the reranker
RERANK_TOP_K = 5             # how many chunks remain after reranking

# ── Retrieval ──────────────────────────────────────────
RANKING_METHOD = "hybrid"    # "hybrid", "reranker" or "combined" (see retriever.py)
PARENT_DOCUMENTS = 2         # how many full documents search adds for the LLM
MAX_LINKED_DOCUMENTS = 1     # extra documents that a found section points to, such as "See `oom-kill.md`"

# ── Alerts ─────────────────────────────────────────────
# The main runbook for each alert in infra/prometheus/alerts.yml.
# When an alert fires, its runbook is always given to the LLM, in addition to the search results.
# Many runbooks mention common alerts such as ServiceDown, so search alone cannot choose reliably.
ALERT_RUNBOOKS = {
    "ServiceDown": "runbooks/oom-kill.md",
    "HighHttp5xxRate": "runbooks/bad-deploy-error-spike.md",
    "HikariPoolExhaustionPending": "runbooks/db-pool-exhaustion.md",
    "HighJvmHeapUsage": "runbooks/java-gc-pauses.md",
    "LedgerImbalanceDetected": "runbooks/ledger-imbalance.md",
    "Iso20022RejectionSpike": "runbooks/iso20022-rejection-spike.md",
    "ClearingDlqPileup": "runbooks/kafka-dlq-pileup.md",
    "PciPanViolationDetected": "runbooks/pci-pan-violation.md",
}

# ── LLM ────────────────────────────────────────────────
DEFAULT_LLM_MODEL = "gemini-3.5-flash-lite"   # change it with KNOWLEDGE_LLM_MODEL in .env
# OpenAI shuts down gpt-4o-mini on 14 January 2027 and recommends gpt-6-luna instead
DEFAULT_OPENAI_MODEL = "gpt-6-luna"
LLM_TIMEOUT_SECONDS = 60
LLM_MAX_RETRIES = 3


@dataclass(frozen=True)
class KnowledgeConfig:
    """Database and LLM settings. repr=False keeps passwords out of logs and error messages."""

    pg_host: str
    pg_port: int
    pg_db: str
    admin_user: str
    admin_password: str = field(repr=False)
    readonly_user: str
    readonly_password: str = field(repr=False)
    statement_timeout_ms: int = 5000     # a search that takes longer is cancelled
    llm_provider: str = "gemini"
    llm_model: str = DEFAULT_LLM_MODEL
    openai_api_key: Optional[str] = field(default=None, repr=False)
    gemini_api_key: Optional[str] = field(default=None, repr=False)


def _required(name: str, env_file: Path) -> str:
    """Read a setting that must exist. Passwords have no default on purpose."""
    value = os.getenv(name)
    if not value:
        raise RuntimeError(
            f"{name} is not set. Expected it in {env_file}. "
            "To create that file, run in the project root: cp -n .env.example .env"
        )
    return value


def _resolve_llm_provider(raw_provider: str, openai_api_key: Optional[str]) -> str:
    """'auto' uses OpenAI when its key is set, otherwise Gemini."""
    provider = raw_provider.strip().lower()
    if provider == "auto":
        return "openai" if openai_api_key else "gemini"
    return provider


def load_knowledge_config(env_file: Optional[Path] = None) -> KnowledgeConfig:
    """
    Read the settings from .env.
    A value that is already set in the terminal wins over the value in .env.
    """
    target = env_file if env_file is not None else DEFAULT_ENV_FILE
    if target.exists():
        load_dotenv(dotenv_path=target, override=False)

    openai_api_key = os.getenv("OPENAI_API_KEY") or None
    provider = _resolve_llm_provider(os.getenv("KNOWLEDGE_LLM_PROVIDER") or "auto", openai_api_key)
    return KnowledgeConfig(
        pg_host=os.getenv("PG_HOST", "localhost"),
        pg_port=int(os.getenv("POSTGRES_HOST_PORT", "5433")),
        pg_db=os.getenv("POSTGRES_DB", "fintech"),
        admin_user=os.getenv("POSTGRES_USER", "fintech"),
        admin_password=_required("POSTGRES_PASSWORD", target),
        readonly_user=os.getenv("SRE_READONLY_USER", "sre_readonly"),
        readonly_password=_required("SRE_READONLY_PASSWORD", target),
        llm_provider=provider,
        llm_model=os.getenv("KNOWLEDGE_LLM_MODEL") or (DEFAULT_OPENAI_MODEL if provider == "openai" else DEFAULT_LLM_MODEL),
        openai_api_key=openai_api_key,
        gemini_api_key=os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or None,
    )
