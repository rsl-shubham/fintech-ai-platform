# AI SRE Agent Workspace

Python workspace for the AI SRE agents that investigate incidents and recommend fixes on the Fintech AI Platform.

- **Active agents:**
  - `investigator/` — read-only evidence gatherer (Prometheus, Loki, PostgreSQL, Docker). See [Investigator Agent Docs](../docs/investigator-agent/README.md).
  - `knowledge/` — answers questions from runbooks and postmortems, with exact sources (RAG). See [Knowledge Agent Docs](../docs/knowledge-agent/README.md).
- **Planned agents:**
  - `boss/` — multi-agent coordinator and alert receiver. See [Boss Agent Docs](../docs/boss-agent/README.md).

---

## Layout

```text
ai-sre-agent/
├── investigator/          # Read-only evidence gathering agent
├── knowledge/             # Document search and answer agent (RAG)
├── runbooks/              # Documents for the Knowledge Agent: how to fix problems
├── postmortems/           # Documents for the Knowledge Agent: simulated past incidents
├── architecture/          # Documents for the Knowledge Agent: how each service works
├── faqs/                  # Documents for the Knowledge Agent: common questions
├── tests/
│   ├── investigator/      # Unit tests for investigator (test_investigator_*.py)
│   ├── knowledge/         # Unit tests for knowledge (test_knowledge_*.py)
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

Add an API key to the repository root `.env`. The Knowledge Agent needs it to write answers. The Investigator Agent needs it only for `--llm` mode:

```dotenv
GEMINI_API_KEY=your_key_here
KNOWLEDGE_LLM_MODEL=gemini-3.5-flash-lite
INVESTIGATOR_LLM_MODEL=gemini-3.5-flash-lite
```

The Investigator Agent also supports `GROQ_API_KEY` and `OPENAI_API_KEY`.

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

Run the Knowledge Agent (PostgreSQL must be running):

```zsh
# Load the documents into PostgreSQL. Repeat this after every document change
.venv/bin/python -m knowledge.store

# Ask a question
.venv/bin/python -m knowledge.agent "refund returns 503"
.venv/bin/python -m knowledge.agent --alert ClearingDlqPileup
```
