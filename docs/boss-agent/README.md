# Boss Agent

The **Boss Agent** (`ai-sre-agent/boss/`) will act as the incident coordinator: receiving alerts from Alertmanager or engineers, dispatching the **Investigator Agent** and **Knowledge Agent**, validating evidence quality, and presenting a recommended action plan for human approval.

---

## Planned Architecture

```text
Alertmanager Webhook (POST /alerts) or User Query
        │
        ▼
boss/agent.py (LangGraph Coordinator)
   ├── Dispatches Investigator Agent (live metrics, logs, DB, Docker)
   ├── Dispatches Knowledge Agent    (runbook & postmortem RAG citations)
   ├── Critic Loop (re-queries if evidence is incomplete, up to max rounds)
   ├── Confidence Scoring (High / Medium / Low escalation)
   └── Human-in-the-Loop Interrupt (Approve / Reject / Follow-Up)
```

---

## TODO

- [ ] Implement `ai-sre-agent/boss/` (`config.py`, `agent.py`, webhook server, critic/confidence logic, human approval state).
- [ ] Wire `infra/alertmanager/alertmanager.yml` to send firing alerts to the Boss Agent webhook endpoint.
- [ ] Add unit tests under `ai-sre-agent/tests/boss/test_boss_*.py`.
- [ ] Update this document with the LangGraph state flow, confidence thresholds, API endpoints, configuration, and test commands.
