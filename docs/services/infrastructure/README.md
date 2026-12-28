# Infrastructure & Observability

All backing services and monitoring tools are defined in [`docker-compose.yml`](../../../docker-compose.yml) and configured under [`infra/`](../../../infra).

---

## 1. Backing Infrastructure (`infra` profile)

| Container | Image | Host Port | Purpose |
| :--- | :--- | :--- | :--- |
| **`fintech-postgres`** | `pgvector/pgvector:pg16` | `5433` -> `5432` | Primary database with `vector` and `pgcrypto` extensions. Runs [`init.sql`](../../../infra/postgres/init.sql) to create schemas (`payment`, `ledger`, `clearing`, `compliance`, `rag`, `audit`) and the read-only `sre_readonly` role. Uses host port `5433` to avoid colliding with a local Postgres on `5432`. |
| **`fintech-redis`** | `redis/redis-stack-server:7.4.0-v1` | `6379` | Stores short-lived `Idempotency-Key` locks for `payment-service` and checkpoint state for LangGraph agents. |
| **`fintech-kafka`** | `apache/kafka:3.8.1` | `9092` | Single-node Kafka broker in KRaft mode (no ZooKeeper required) for async service events. |
| **`fintech-nginx-edge`** | `nginx:1.27-alpine` | `80` | Reverse proxy ([`nginx.conf`](../../../infra/nginx/nginx.conf)) that routes `/api/v1/*`, injects `X-Correlation-Id`, enforces `100 req/s` (`burst=200`) rate limiting, and returns JSON `503` if a service is down. |

---

## 2. Observability Stack (`observability` profile)

| Container | Image | Host Port | Purpose |
| :--- | :--- | :--- | :--- |
| **`fintech-prometheus`** | `prom/prometheus:v2.55.1` | `9090` | Scrapes `/actuator/prometheus` on ports `8081`–`8083` every 10 seconds and evaluates 8 alert rules in [`alerts.yml`](../../../infra/prometheus/alerts.yml). |
| **`fintech-alertmanager`** | `prom/alertmanager:v0.27.0` | `9093` | Receives firing alerts from Prometheus ([`alertmanager.yml`](../../../infra/alertmanager/alertmanager.yml)) and sends firing and resolved alerts to the Boss API at `http://host.docker.internal:8090/alerts`. In the all-container setup the published port reaches Boss. Within the Compose network its service address is `http://boss-agent:8090/alerts`. |
| **`fintech-loki`** | `grafana/loki:3.1.1` | `3100` | Stores and indexes structured JSON logs for fast querying via LogQL. |
| **`fintech-alloy`** | `grafana/alloy:v1.4.2` | Internal only | Collects Docker container logs and `./logs/*.log` files ([`config.alloy`](../../../infra/alloy/config.alloy)) and pushes them to Loki with `service` and `container` labels. |
| **`fintech-grafana`** | `grafana/grafana:11.3.0` | `3000` | Visualization UI (`admin` / `admin`) with pre-provisioned Prometheus/Loki datasources and two dashboards (`fintech-sre-overview`, `fintech-logs-and-incidents`). |

---

## 3. Configured Prometheus Alert Rules

Defined in [`infra/prometheus/alerts.yml`](../../../infra/prometheus/alerts.yml):

| Alert Name | Condition | Severity |
| :--- | :--- | :--- |
| `ServiceDown` | `up{job="fintech-microservices"} == 0` for `30s` | `critical` |
| `HighHttp5xxRate` | HTTP 5xx error ratio `> 5%` over `1m` | `critical` |
| `HikariPoolExhaustionPending` | `hikaricp_connections_pending > 3` for `30s` | `critical` |
| `HighJvmHeapUsage` | JVM heap usage `> 85%` for `1m` | `warning` |
| `LedgerImbalanceDetected` | `increase(fintech_ledger_imbalance_rejected_total[5m]) > 0` | `critical` |
| `Iso20022RejectionSpike` | `increase(fintech_clearing_rejections_total[5m]) > 3` | `warning` |
| `ClearingDlqPileup` | `increase(fintech_clearing_dlq_routed_total[5m]) > 0` | `warning` |
| `PciPanViolationDetected` | `increase(fintech_compliance_pci_violations_total[5m]) > 0` | `critical` |

---

## 4. Key Terms Explained

- **KRaft Mode:** Kafka's built-in consensus mode that removes the older ZooKeeper dependency so Kafka runs in a single container.
- **`pgvector`:** A PostgreSQL extension that stores vector embeddings so the database can run similarity searches for RAG alongside normal SQL queries.
- **HikariCP:** The default JDBC connection pool used by Spring Boot to reuse PostgreSQL connections instead of opening a new one per request.
- **ECS JSON Logs:** Elastic Common Schema JSON formatting (`logging.structured.format.console: ecs`) so log fields like level, message, and stack trace are machine-readable by Alloy and Loki.
