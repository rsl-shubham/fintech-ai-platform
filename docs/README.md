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

## Maintaining these guides

Keep build and startup instructions in the root README. Put API routes, events, configuration, and examples in the guide for the service or agent that owns them. Explain unfamiliar terms when they first appear.
