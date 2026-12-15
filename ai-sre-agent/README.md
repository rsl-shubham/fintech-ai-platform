# AI SRE Agent Workspace

Python workspace for the AI SRE agents that investigate incidents and recommend fixes on the Fintech AI Platform.

- **Active agent:** `investigator/` — read-only evidence gatherer (Prometheus, Loki, PostgreSQL, Docker). See [Investigator Agent Docs](../docs/investigator-agent/README.md).
- **Planned agents:**
  - `knowledge/` — runbook and postmortem retrieval (RAG). See [Knowledge Agent Docs](../docs/knowledge-agent/README.md).
  - `boss/` — multi-agent coordinator and alert receiver. See [Boss Agent Docs](../docs/boss-agent/README.md).

---

## Layout

```text
ai-sre-agent/
├── investigator/          # Read-only evidence gathering agent
├── tests/
│   ├── investigator/      # Unit tests for investigator (test_investigator_*.py)
│   ├── knowledge/         # Reserved for Knowledge Agent tests (test_knowledge_*.py)
│   └── boss/              # Reserved for Boss Agent tests (test_boss_*.py)
├── pytest.ini
└── requirements.txt
```

---

## Setup

Create a Python 3.11+ virtual environment and install packages:

```zsh
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

*(Optional, for `--llm` mode)* Add one API key to the repository root `.env`:

```dotenv
GEMINI_API_KEY=your_key_here
INVESTIGATOR_LLM_MODEL=gemini-3.5-flash-lite
```

`GROQ_API_KEY` and `OPENAI_API_KEY` are also supported.

---

## Quick Commands

Run unit tests (no Docker or API key required):

```zsh
.venv/bin/pytest -v
```

Run the Investigator Agent:

```zsh
# Deterministic mode (no LLM needed)
.venv/bin/python -m investigator.agent --service payment-service --minutes 15
.venv/bin/python -m investigator.agent --alert LedgerImbalanceDetected

# LLM tool-calling mode
.venv/bin/python -m investigator.agent --llm --alert HikariPoolExhaustionPending --service payment-service
```
