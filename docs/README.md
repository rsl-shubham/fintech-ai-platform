# Platform Documentation

Welcome to the documentation for **Fintech AI Platform**. For setup, build, run, and undeploy commands, start with the root [README](../README.md).

---

## Documentation Map

### Architecture
- [Platform Overview](architecture/platform-overview.md) — How the edge proxy, microservices, observability tools, and AI agents connect end-to-end.

### Services
- [Payment Service](services/payment-service/README.md) — Payment lifecycle, idempotency, merchant risk screening, and PCI-DSS checks.
- [Ledger Service](services/ledger-service/README.md) — Double-entry accounting, reconciliation, and merchant settlement batches.
- [Clearing Service](services/clearing-service/README.md) — ISO 20022 XML generation, bank rejections, webhooks, and Dead Letter Queue handling.
- [Infrastructure & Observability](services/infrastructure/README.md) — PostgreSQL, Redis, Kafka, Nginx, Prometheus, Alertmanager, Loki, Alloy, and Grafana.

### AI SRE Agents
- [Investigator Agent](investigator-agent/README.md) — Read-only agent that gathers live evidence from Prometheus, Loki, PostgreSQL, and Docker.
- [Knowledge Agent](knowledge-agent/README.md) — Runbook and postmortem retrieval agent (RAG over `pgvector`).
- [Boss Agent](boss-agent/README.md) — Multi-agent coordinator, critic loop, confidence scoring, and human approval workflow.

---

## TODO: Documentation Format & Maintenance Rules

> **For all developers and AI agents:** Follow these rules whenever you add a feature, service, or agent.

1. **Keep the root `README.md` operational only:** Only include setup, build, run, test, inspect, and undeploy commands with 1–2 line explanations per command. Move architecture and design details into `docs/`.
2. **Place service docs in `docs/services/<service-name>/README.md`:** Document responsibilities, architecture flow, database schemas, REST/Kafka interfaces, and configuration inside that service's own folder.
3. **Place agent docs in `docs/<agent-name>-agent/README.md`:** Keep each agent's documentation isolated to its own folder (`docs/investigator-agent/`, `docs/knowledge-agent/`, `docs/boss-agent/`) so it only describes that agent.
4. **Use small, clear sections with plain-language explanations:** Write in a natural flow and briefly explain domain or technical terms (for example, idempotency, double-entry ledger, PromQL, RAG) when introducing them.
5. **Do not add project status trackers or session handoffs:** Update the actual service/agent documentation when work is completed rather than keeping separate status checklists.
6. **TODO for upcoming agents:**
   - [ ] Fill out [Knowledge Agent Docs](knowledge-agent/README.md) once `ai-sre-agent/knowledge/` and `tests/knowledge/` are implemented.
   - [ ] Fill out [Boss Agent Docs](boss-agent/README.md) once `ai-sre-agent/boss/` and `tests/boss/` are implemented.
   - [ ] Update [Infrastructure & Observability](services/infrastructure/README.md) when Alertmanager webhook routing is connected to the Boss Agent.
