# Boss Agent

The **Boss Agent** (`ai-sre-agent/boss/`) is the incident coordinator: receiving alerts from Alertmanager or engineers, dispatching the **Investigator Agent** and **Knowledge Agent** in parallel, running a Critic refinement loop, scoring confidence, persisting checkpoints and audit records, and pausing for human approval before action.

---

## 1. Architecture

```text
Alertmanager Webhook (POST /alerts or /webhooks/alertmanager) / API / CLI
        │
        ▼
boss/agent.py (LangGraph StateGraph + Redis Checkpointer)
   ├── normalize_incident      (resolve service, map instance ports, correlate thread_id)
   ├── dispatch_agents         (ThreadPoolExecutor -> InvestigatorPort + KnowledgePort)
   ├── synthesize_and_score    (LLM DiagnosisDraft + confidence 0.00–1.00 & band routing)
   ├── critic_review           (CriticEvaluation loop, up to BOSS_MAX_CRITIC_ROUNDS=3)
   ├── human_approval_gate     (LangGraph interrupt() -> Approve / Reject / Follow-Up)
   └── finalize_and_audit      (PostgreSQL `audit` schema persistence)
```

- **Placeholders:** While Investigator and Knowledge integration is pending, Boss uses `StaticMockInvestigator` and `StaticMockKnowledge` (`boss/placeholders.py`) behind `InvestigatorPort` and `KnowledgePort` (`boss/adapters.py`).
- **Confidence Routing:**
  - **High (`>= 0.85`):** `present_fix` → pause at human approval gate.
  - **Medium (`0.60–0.84`):** `critic_loop` → refine queries and re-dispatch (up to 3 rounds).
  - **Low (`< 0.60`):** `escalate_to_human` → highlight evidence gaps at human approval gate.

---

## 2. Module Reference

| Module | Responsibility |
| :--- | :--- |
| `config.py` | `BossConfig` and `load_boss_config()` reading repo-root `.env` |
| `models.py` | Pydantic models (`AlertmanagerWebhookPayload`, `IncidentInput`, `DiagnosisDraft`, `CriticEvaluation`, `HumanDecision`, `BossReport`) |
| `adapters.py` | `InvestigatorPort` / `KnowledgePort` protocols, `resolve_service()`, and `alertmanager_to_incidents()` |
| `placeholders.py` | `StaticMockInvestigator` and `StaticMockKnowledge` static scenario fixtures |
| `llm.py` | `create_boss_llm()` (`groq` / `gemini` / `openai`) and `invoke_structured_llm()` |
| `confidence.py` | Grounded confidence scoring (`compute_confidence()`) and routing thresholds |
| `critic.py` | `evaluate_with_critic()` for gap/contradiction detection and query refinement |
| `audit.py` | `PostgresAuditStore` (`audit.incident_runs`, `audit.incident_events`) and `InMemoryAuditStore` |
| `agent.py` | LangGraph `StateGraph`, `BossCoordinator`, Redis/`MemorySaver` checkpointer factory, CLI |
| `server.py` | FastAPI server on port `8090` (`/health`, `/alerts`, `/webhooks/alertmanager`, `/incidents`, `/incidents/{thread_id}`, `/incidents/{thread_id}/decision`) |

---

## 3. Configuration & Usage

### Environment Variables (`.env`)
- **LLM (required at runtime):** `GROQ_API_KEY`, `GEMINI_API_KEY`, or `OPENAI_API_KEY`, plus optional `BOSS_LLM_PROVIDER` (`auto|groq|gemini|openai`) and `BOSS_LLM_MODEL`
- **Redis Checkpointer:** `REDIS_HOST` (`localhost`), `REDIS_PORT` (`6379`), or `REDIS_URL`
- **PostgreSQL Audit Schema:** `PG_HOST`, `POSTGRES_HOST_PORT` (`5433`), `POSTGRES_DB` (`fintech`), `POSTGRES_USER`, `POSTGRES_PASSWORD`, or `PG_AUDIT_DSN`
- **Server & Loop Caps:** `BOSS_HOST` (`0.0.0.0`), `BOSS_PORT` (`8090`), `BOSS_MAX_CRITIC_ROUNDS` (`3`), `BOSS_HIGH_CONFIDENCE_THRESHOLD` (`0.85`), `BOSS_MEDIUM_CONFIDENCE_THRESHOLD` (`0.60`)

### CLI, Server & Tests (`ai-sre-agent/`)

```zsh
# Run Boss unit tests
.venv/bin/pytest tests/boss -v

# Run CLI triage (use --memory for local runs without Redis/PostgreSQL)
.venv/bin/python -m boss.agent --alert ServiceDown --service payment-service --memory

# Start FastAPI webhook & HITL server on :8090
.venv/bin/python -m boss.server
```

---

## 4. Remaining Integration TODO

- [ ] Swap `StaticMockInvestigator` and `StaticMockKnowledge` for the real `investigator/` and `knowledge/` adapters.
- [ ] Wire `infra/alertmanager/alertmanager.yml` to `http://host.docker.internal:8090/alerts` (or container service URL).
