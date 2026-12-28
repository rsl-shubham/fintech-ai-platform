# 3. Infrastructure, events, and observability

## What runs locally

`docker-compose.yml` groups components using profiles. `infra` starts backing systems and Nginx; `target` starts the fintech services; `observability` starts monitoring; `agents` starts Boss and the Streamlit dashboard.

- **PostgreSQL** stores payments, compliance records, ledger entries, clearing batches, knowledge chunks, and incident audit data in separate schemas.
- **Redis** supports payment idempotency and LangGraph workflow checkpoints.
- **Kafka** carries payment and clearing events between services.
- **Nginx** is the single client-facing entry point.

Separate database schemas keep ownership clear even though this demo uses one PostgreSQL container. Each service has Flyway migrations under `src/main/resources/db/migration/`.

## How operators see a problem

Spring Actuator exposes service health and Prometheus metrics. `infra/prometheus/prometheus.yml` scrapes the services; `alerts.yml` defines conditions such as `ServiceDown`, high HTTP 5xx rate, ledger imbalance, or a clearing DLQ increase. Prometheus sends firing alerts to Alertmanager.

Services produce structured JSON logs. Grafana Alloy collects container and mounted file logs and sends them to Loki. Grafana displays Prometheus metrics and Loki logs together. Metrics are good for detecting a pattern; logs give individual event context.

## Why use both metrics and logs?

A metric can say “the error rate rose” without showing a useful request detail. A log can show an error but not tell whether it is an isolated event or a growing trend. The Investigator queries both, then also checks database and container state where relevant.

## Security and access boundaries

The Investigator and Knowledge Agent use a PostgreSQL read-only account for their lookups. The read-only boundary prevents diagnosis from mutating financial data. Boss has a separate audit write path because its job includes recording incident lifecycle events and engineer decisions.

The Compose setup is for local development and demonstration. Its development credentials and single-node broker/database are not a production deployment recipe.
