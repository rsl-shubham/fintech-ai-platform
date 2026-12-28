# Incident investigation agents

Boss coordinates two sources of evidence. Investigator checks running services, logs, and metrics. Knowledge searches runbooks (repair instructions), postmortems (incident reviews), architecture notes, and FAQs. Boss combines their findings into a report. An engineer reviews the report in the dashboard.

| Component | Entry point | Guide |
| --- | --- | --- |
| Investigator | `python -m investigator.agent` | [Evidence sources and modes](../docs/investigator-agent/README.md) |
| Knowledge | `python -m knowledge.agent` | [Document indexing and search](../docs/knowledge-agent/README.md) |
| Boss | `python -m boss.server` | [Incident workflow and API](../docs/boss-agent/README.md) |
| Dashboard | `streamlit run app.py` | [Platform setup](../README.md) |

Follow the [platform setup](../README.md) to install Python dependencies, configure the model provider, and start the backing services. Run the following commands from this directory with the virtual environment active.

## Quick Commands

Run unit tests (no Docker or API key required):

```zsh
pytest -v
```

Run the Investigator Agent:

```zsh
# Deterministic mode (no LLM needed)
python -m investigator.agent --service payment-service --minutes 15
python -m investigator.agent --alert LedgerImbalanceDetected

# LLM tool-calling mode
python -m investigator.agent --llm --alert HikariPoolExhaustionPending --service payment-service
```

Run the Knowledge Agent (PostgreSQL must be running):

```zsh
# Load the documents into PostgreSQL. Repeat this after every document change
python -m knowledge.store

# Ask a question
python -m knowledge.agent "refund returns 503"
python -m knowledge.agent --alert ClearingDlqPileup
```

Run the Boss Agent and Streamlit Dashboard:

```zsh
# Start the Boss FastAPI server (:8090)
python -m boss.server

# Start the Streamlit UI (:8501) in a second terminal
streamlit run app.py
```
