# Platform Architecture Overview

This platform combines two parts:
1. **A Fintech Payment Stack** made of three Java microservices behind an Nginx edge proxy, backed by PostgreSQL, Redis, and Kafka.
2. **An Observability & AI SRE Layer** that collects metrics and logs, fires alerts, and uses AI agents to investigate incidents.

---

## 1. End-to-End Flow

```text
Client ──HTTP──▶ Nginx Edge (:80, adds X-Correlation-Id, rate-limits 100 req/s)
                    │
                    ├──▶ payment-service (:8081)
                    │       │  ▲
                    │       │  └── Sync REST: GET /api/v1/merchants/{merchantCode}
                    │       ├── Sync REST: GET /api/v1/ledger/transactions/{id} (before refund)
                    │       └── Outbox ─▶ Kafka (payment.authorized, payment.captured, payment.refunded)
                    │                        │
                    ├──▶ ledger-service (:8082) ◀──┘
                    │       ▲  │
                    │       │  └── Outbox ─▶ Kafka (clearing.outbound)
                    │       └── Sync REST: GET /api/v1/settlements/{id}/reconcile
                    │                        │
                    └──▶ clearing-service (:8083) ◀─┘
                            └── Kafka (clearing.dlq) + ISO 20022 XML
```

An interactive visual walkthrough is also available in [`architecture-flow.html`](../../architecture-flow.html).

---

## 2. How the Microservices Communicate

The three services talk in two ways depending on whether an answer is needed immediately:

- **Synchronous REST (`RestClient`):** Used when a service cannot proceed without an immediate answer (for example, checking a merchant's status before running a settlement, or verifying ledger entries before refunding).
- **Asynchronous Events (Kafka + Transactional Outbox):** Used when a step has completed and downstream services need to react independently (for example, `payment.captured` triggers ledger postings, and `clearing.outbound` triggers bank clearing).

---

## 3. How Observability & AI SRE Agents Fit In

1. **Metrics & Alerts:** Each Java service exposes Spring Actuator metrics at `/actuator/prometheus`. **Prometheus** scrapes them every 10 seconds and evaluates alert rules. Firing alerts go to **Alertmanager**.
2. **Logs:** Services emit structured JSON logs (**ECS format**). **Grafana Alloy** collects container and file logs and ships them to **Loki**. **Grafana** displays dashboards for both metrics and logs.
3. **AI SRE Agents (`ai-sre-agent/`):**
   - **Investigator Agent (`investigator/`):** Collects evidence from live Prometheus metrics, Loki logs, PostgreSQL tables, and Docker container state.
   - **Knowledge Agent (`knowledge/`):** Searches written runbooks and past incident docs using vector search (RAG) to recommend standard fixes.
   - **Boss Agent (`boss/`):** Coordinates the Investigator and Knowledge agents, scores the evidence, and records the engineer’s decision about the proposed fix.

---

## 4. Key Terms Explained

- **Reverse Proxy (Nginx):** A single front-door server (`:80`) that receives all client requests and forwards them to the right internal service (`:8081`, `:8082`, or `:8083`), while adding tracking headers and rate limiting.
- **Correlation ID (`X-Correlation-Id`):** A unique request ID attached at Nginx and passed between services and logs so you can trace one payment across all three microservices.
- **Transactional Outbox Pattern:** Instead of writing to PostgreSQL and sending a Kafka message separately (where one might fail), the service saves an event row into its own `outbox_events` table in the same database transaction, and a background relay reliably publishes it to Kafka.
- **Read-Only SRE Role (`sre_readonly`):** A restricted PostgreSQL user that can only run `SELECT` queries, preventing diagnostic tools or AI agents from accidentally changing financial records.
- **RAG (Retrieval-Augmented Generation):** Searching an internal document store (via `pgvector` embeddings) for relevant runbook sections before asking an LLM to write an answer, so advice stays grounded in real playbooks.

## Finding the code for a request

In each Java service, start in `controller/` to find the HTTP route. Follow its call into `service/` for business rules and `repository/` for database access. Objects under `dto/` describe request and response fields. The SQL files in `src/main/resources/db/migration/` define the tables.

To trace an incident, start with `ai-sre-agent/boss/server.py`. It accepts the alert and passes it to the workflow in `boss/agent.py`. The adapters call Investigator for live evidence and Knowledge for relevant documents. The dashboard reads the resulting report through the same HTTP API.
