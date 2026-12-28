# Boss Agent

The **Boss Agent** (`ai-sre-agent/boss/`) is the central coordinator for incident triage. When an alert fires or an engineer pastes an error log, Boss calls the **Investigator Agent** and **Knowledge Agent** in parallel, combines their findings with an LLM, scores how confident it is, and pauses for an engineer to approve the plan, reject it, or ask a follow-up question. Approval records the decision. The engineer carries out any repair.

---

## 1. How It Works

```text
Alertmanager Webhook (POST /alerts) / Streamlit UI / CLI
        │
        ▼
boss/agent.py (LangGraph StateGraph + Redis Checkpointer)
   ├── 1. normalize_incident    Resolves the service name from labels, port (8081-8083), or hint
   ├── 2. dispatch_agents       Runs InvestigatorPort and KnowledgePort in parallel
   ├── 3. synthesize_and_score  Uses an LLM to write DiagnosisDraft and computes confidence (0.00-1.00)
   ├── 4. critic_review         If confidence is Medium (0.60-0.84), refines queries (up to 3 rounds)
   ├── 5. prepare_approval      Saves awaiting_approval state to PostgreSQL audit tables
   ├── 6. human_approval_gate   Pauses with LangGraph interrupt() for Approve, Reject, or Follow-Up
   └── 7. finalize_and_audit    Saves the final human decision to PostgreSQL audit tables
```

### Confidence Routing
- **High (`0.85` to `1.00`):** Both agents agree and the evidence is complete. Boss sends the fix straight to human approval.
- **Medium (`0.60` to `0.84`):** Some evidence is missing or has warnings. Boss runs the Critic loop to ask better follow-up questions (up to 3 rounds).
- **Low (`below 0.60`):** Evidence is missing or an agent failed. Boss stops retrying and escalates the gaps to a human engineer.

### Real Agents vs. Placeholders
- By default (`BOSS_USE_PLACEHOLDERS=false`), Boss uses `RealInvestigatorAdapter` (calling `investigator.agent`) and `RealKnowledgeAdapter` (reusing one `KnowledgeAgent` instance so the embedding model loads only once).
- For demos with sample evidence, pass `--placeholders` on the CLI or set `BOSS_USE_PLACEHOLDERS=true` to use `StaticMockInvestigator` and `StaticMockKnowledge`.

---

## 2. Module Reference

| File | What It Does |
| :--- | :--- |
| `boss/config.py` | Loads settings from the root `.env` file (`BossConfig`, `load_boss_config()`). |
| `boss/models.py` | Pydantic models for alerts, agent results (`InvestigatorResult`, `KnowledgeResult`), `DiagnosisDraft`, `HumanDecision`, and `BossReport`. |
| `boss/adapters.py` | Defines `InvestigatorPort` and `KnowledgePort` interfaces, `RealInvestigatorAdapter`, `RealKnowledgeAdapter`, and `resolve_service()`. |
| `boss/placeholders.py` | Static mock responses (`StaticMockInvestigator`, `StaticMockKnowledge`) for offline testing. |
| `boss/llm.py` | Creates the chat model (`groq`, `gemini`, or `openai`) and parses structured JSON responses. |
| `boss/confidence.py` | Computes the `0.00-1.00` confidence score from live evidence, Knowledge warnings, and LLM confidence. |
| `boss/critic.py` | Asks the Critic LLM what signals are missing and builds follow-up queries. |
| `boss/audit.py` | Creates and writes to `audit.incident_runs` and `audit.incident_events` in PostgreSQL (`InMemoryAuditStore` for tests). |
| `boss/agent.py` | Builds the LangGraph workflow (`BossCoordinator`), manages Redis/`MemorySaver` checkpoints, and provides the CLI. |
| `boss/server.py` | FastAPI server on port `8090` for Alertmanager webhooks, ad-hoc incidents, and human decisions. |
| `app.py` | Streamlit dashboard on port `8501` for submitting incidents and approving, rejecting, or following up. |

---

## 3. Configuration (`.env`)

Boss reads environment variables from the repository root `.env`:

- **LLM Keys:** Set `GEMINI_API_KEY` (required by the Knowledge Agent, and used by Boss by default). Boss also supports `GROQ_API_KEY` and `OPENAI_API_KEY` via `BOSS_LLM_PROVIDER` (`auto|gemini|groq|openai`) and `BOSS_LLM_MODEL`.
- **Investigator Mode:** `BOSS_INVESTIGATOR_MODE` (`deterministic` by default for speed, or `llm` for tool-calling mode).
- **Redis Checkpointer:** `REDIS_HOST` (`localhost`), `REDIS_PORT` (`6379`), or `REDIS_URL`. Redis must run `redis/redis-stack-server` so `langgraph-checkpoint-redis` has RediSearch and RedisJSON.
- **PostgreSQL Audit Schema:** `PG_HOST` (`localhost`), `POSTGRES_HOST_PORT` (`5433`), `POSTGRES_DB` (`fintech`), `POSTGRES_USER` (`fintech`), `POSTGRES_PASSWORD`, or `PG_AUDIT_DSN`.
- **Server & Thresholds:** `BOSS_PORT` (`8090`), `BOSS_MAX_CRITIC_ROUNDS` (`3`), `BOSS_HIGH_CONFIDENCE_THRESHOLD` (`0.85`), `BOSS_MEDIUM_CONFIDENCE_THRESHOLD` (`0.60`).

---

## 4. HTTP API (`boss/server.py`, Port `8090`)

| Method & Path | Purpose |
| :--- | :--- |
| `GET /health` | Confirms the Boss API server is running. |
| `POST /alerts` and `POST /webhooks/alertmanager` | Receives Alertmanager webhooks, ignores `resolved` alerts, deduplicates active alerts by `fingerprint`, and starts Boss triage. |
| `POST /incidents` | Starts an investigation from an ad-hoc `alert_name`, `service`, and `query_hint`. |
| `GET /incidents` | Lists recent incidents (`?limit=20`). |
| `GET /incidents/{thread_id}` | Returns the full `BossReport` for one incident. |
| `POST /incidents/{thread_id}/decision` | Resumes a paused incident with `{"decision": "approve" | "reject" | "follow_up", "comment": "...", "decided_by": "..."}`. |

---

## 5. Run & Test Commands (`ai-sre-agent/`)

Run these commands inside your activated virtual environment (`source .venv/bin/activate` from `ai-sre-agent/`):

```zsh
# Run Boss unit tests (mocked LLM, MemorySaver, and in-memory audit)
pytest tests/boss -v

# Run a single triage from the terminal (uses live Redis, Postgres, and real agents)
python -m boss.agent --alert Iso20022RejectionSpike --service clearing-service

# Use sample evidence and in-memory state. Boss still calls the configured language model.
python -m boss.agent --alert ServiceDown --service payment-service --memory --placeholders

# Start the FastAPI server (:8090) and Streamlit dashboard (:8501)
python -m boss.server
streamlit run app.py
```
