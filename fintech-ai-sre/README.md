# Fintech AI SRE Platform (Phase 1)

Phase 1 payment clearing, double-entry ledger, risk & PCI-DSS compliance, synchronous REST + asynchronous Kafka integration, and observability platform built with **Java 17**, **Spring Boot `4.1.0`**, **Gradle `9.4.0`**, **PostgreSQL 16 + `pgvector`**, **Redis 7.4**, **Apache Kafka 3.8.1 (KRaft)**, and **Nginx**.

---

## Architecture Overview

Traffic enters through **Nginx** (`:80`), which routes requests directly to the **3 core domain microservices** (`payment-service`, `ledger-service`, `clearing-service`) without any separate Spring API Gateway or Eureka Discovery Server.

The three microservices communicate in **both ways**:
- **Synchronous REST APIs** (`RestClient`) for real-time validation & reconciliation checks.
- **Asynchronous Kafka Streams** (transactional outbox pattern) for decoupled payment, risk, ledger, clearing, and DLQ workflows.

```
Client ──HTTP──▶ Nginx Edge (:80, X-Correlation-Id, 100 req/s)
                    │
                    ├──▶ payment-service (:8081)
                    │       │  ▲
                    │       │  └── Sync REST: GET /api/v1/merchants/{merchantCode}
                    │       ├── Sync REST: GET /api/v1/ledger/transactions/{id} (on refund)
                    │       └── Outbox ─▶ Kafka (payment.authorized, payment.captured, payment.refunded)
                    │                        │
                    ├──▶ ledger-service (:8082) ◀──┘
                    │       ▲  │
                    │       │  └── Outbox ─▶ Kafka (clearing.outbound)
                    │       └── Sync REST: GET /api/v1/settlements/{id}/reconcile
                    │                        │
                    └──▶ clearing-service (:8083) ◀─┘
                            └── Kafka (clearing.dlq) + ISO 20022 pacs.008 / pacs.002 XML
```

---

## Services, Endpoints & Integrations

### 1. Java Microservices (`settings.gradle`)

| Module | Default Port | Core Responsibilities | Synchronous Calls Made (`RestClient`) | Kafka Topics |
| :--- | :--- | :--- | :--- | :--- |
| **`payment-service`** | `8081` | Authorize, capture, refund, Redis `Idempotency-Key` locks, raw PAN guardrail, outbox relay; merged merchant profiles, velocity/limit risk screening, PCI-DSS Luhn log scanner | Calls `ledger-service` (`GET /api/v1/ledger/transactions/{id}`) via `LedgerServiceClient` before issuing a refund (`503` if unavailable) | Produces `payment.authorized`, `payment.captured`, `payment.refunded`; consumes `payment.authorized` (`payment-compliance-group`) |
| **`ledger-service`** | `8082` | Double-entry journal engine (`sum(debits) == sum(credits)` across `CARD_RECEIVABLE`, `MERCHANT_BALANCE`, `PLATFORM_FEE`, `MERCHANT_PAYOUT_DUE`), global & per-batch reconciliation, `Tp+0`/`Tp+1` payouts | Calls `payment-service` (`GET /api/v1/merchants/{merchantCode}`) via `PaymentServiceClient` before creating a settlement batch (`422` if missing/blocked, `503` if down) | Consumes `payment.captured` (`ledger-service-group`); produces `clearing.outbound` |
| **`clearing-service`** | `8083` | ISO 20022 `pacs.008` XML generation, `AM17` (control sum mismatch) & `RR05` (invalid debtor IBAN/name) `pacs.002` rejections, webhook dispatch, failed clearing tracking | Calls `ledger-service` (`GET /api/v1/settlements/{batchId}/reconcile`) via `LedgerReconciliationClient` before building `pacs.008` XML | Consumes `clearing.outbound` (`clearing-service-group`) and `clearing.dlq` (`clearing-service-group-dlq`); routes poison events to `clearing.dlq` |

### 2. REST API Endpoints (Routed via Nginx `:80`)

- **Nginx Edge**:
  - `GET /nginx-health` — edge proxy health (`ok`)
- **Payment & Compliance (`payment-service :8081`)**:
  - `POST /api/v1/payments/authorize` (requires `Idempotency-Key` header)
  - `POST /api/v1/payments/{id}/capture`
  - `POST /api/v1/payments/{id}/refund`
  - `GET /api/v1/payments/{id}`
  - `POST /api/v1/merchants` | `GET /api/v1/merchants/{merchantCode}`
  - `POST /api/v1/compliance/risk-screen`
  - `POST /api/v1/compliance/pci-scan` | `GET /api/v1/compliance/pci-scan`
- **Ledger & Settlements (`ledger-service :8082`)**:
  - `POST /api/v1/ledger/entries`
  - `GET /api/v1/ledger/transactions/{transactionId}`
  - `GET /api/v1/ledger/reconcile`
  - `POST /api/v1/settlements/run`
  - `GET /api/v1/settlements/{id}/reconcile`
- **Bank Clearing (`clearing-service :8083`)**:
  - `POST /api/v1/clearing/send`
  - `GET /api/v1/clearing/batches/{id}`
  - `POST /api/v1/clearing/webhooks`
  - `GET /api/v1/clearing/failed`

Each service also exposes Spring Actuator endpoints (`/actuator/health`, `/actuator/info`, `/actuator/metrics`, `/actuator/prometheus`, `/actuator/loggers`, `/actuator/env`, `/actuator/threaddump`).

---

## Docker Stack (`docker-compose.yml`)

Compose is split into **3 profiles** (`infra`, `target`, `observability`) sharing the `fintech-network` bridge:

### Profile `infra` (Backing Services + Edge)

| Container | Image | Host Port(s) | Tuning & Purpose |
| :--- | :--- | :--- | :--- |
| **`fintech-postgres`** | `pgvector/pgvector:pg16` | `${POSTGRES_HOST_PORT:-5433}:5432` | `shared_buffers=64MB`, `max_connections=80`. Uses host port `5433` to avoid colliding with a native Windows Postgres on `5432`. Initialized via `infra/postgres/init.sql` (`vector`, `pgcrypto`, schemas `payment`, `ledger`, `clearing`, `compliance`, `rag`, `audit`, read-only role `sre_readonly`). |
| **`fintech-redis`** | `redis:7.4-alpine` | `6379:6379` | Distributed `Idempotency-Key` locks (`payment-service`) and Phase 2 LangGraph checkpoints. |
| **`fintech-kafka`** | `apache/kafka:3.8.1` | `9092:9092` | Single-node KRaft broker (`KAFKA_HEAP_OPTS="-Xms128m -Xmx256m"`, `KAFKA_LOG_CLEANER_DEDUPE_BUFFER_SIZE=16777216`, 1 partition for internal topics, auto-create topics enabled). |
| **`fintech-nginx-edge`** | `nginx:1.27-alpine` | `${EDGE_PORT:-80}:80` | Reverse proxy (`infra/nginx/nginx.conf`), injects `X-Correlation-Id` / `X-Request-Id`, `100r/s` (`burst=200`) rate limit, JSON `503` fallback. |

### Profile `observability` (Monitoring & Log Aggregation)

| Container | Image | Port | Purpose |
| :--- | :--- | :--- | :--- |
| **`fintech-prometheus`** | `prom/prometheus:v2.55.1` | `9090` | Scrapes `host.docker.internal:8081..8083/actuator/prometheus` every `10s`; loads alert rules from `infra/prometheus/alerts.yml`. |
| **`fintech-alertmanager`** | `prom/alertmanager:v0.27.0` | `9093` | Receives firing alerts from Prometheus (`infra/alertmanager/alertmanager.yml`). |
| **`fintech-loki`** | `grafana/loki:3.1.1` | `3100` | Stores structured ECS JSON logs (`infra/loki/loki-config.yml`). |
| **`fintech-alloy`** | `grafana/alloy:v1.4.2` | `12345` | Tails Docker container logs + host `./logs/*.log` and pushes to Loki (`infra/alloy/config.alloy`). |
| **`fintech-grafana`** | `grafana/grafana:11.3.0` | `3000` | Pre-provisioned dashboards (`fintech-sre-overview`, `fintech-logs-and-incidents`) & datasources (`admin` / `admin`). |

### Profile `target` (All-in-Docker Mode)

Runs `infra` plus containerized builds of `payment-service`, `ledger-service`, and `clearing-service` (`-Xms64m -Xmx192m`, `LEDGER_SERVICE_URL=http://ledger-service:8082`, `PAYMENT_SERVICE_URL=http://payment-service:8081`).

---

## Configuration & Seeded Data

### Environment Variables (`.env.example` -> `.env`)
- `POSTGRES_DB=fintech`, `POSTGRES_USER=fintech`, `POSTGRES_PASSWORD=fintech_dev_pass`, `POSTGRES_HOST_PORT=5433`
- `SRE_READONLY_PASSWORD=sre_readonly_pass`
- `EDGE_PORT=80`
- Inter-service URL overrides in `application.yaml`: `LEDGER_SERVICE_URL` (default `http://localhost:8082`), `PAYMENT_SERVICE_URL` (default `http://localhost:8081`).

### Pre-Seeded Merchants (`V2__` & `V3__seed_realistic_merchants.sql`)

| `merchant_code` | Name | `risk_tier` | Daily Limit (minor) | Max Velocity / min | Settlement SLA |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `zomato` | Zomato Hyperpure Pvt Ltd | `LOW` | `50000000` | `30` | `Tp+1` |
| `swiggy` | Swiggy Bundl Technologies | `MEDIUM` | `10000000` | `15` | `Tp+1` |
| `flipkart-intl` | Flipkart CrossBorder Remit | `HIGH` | `5000000` | `5` | `Tp+0` |

### Prometheus Alert Rules (`infra/prometheus/alerts.yml`)
- `ServiceDown` (`up{job="fintech-microservices"} == 0` for `30s`)
- `HighHttp5xxRate` (`> 5%` 5xx over `1m`)
- `HikariPoolExhaustionPending` (`hikaricp_connections_pending > 3` for `30s`)
- `HighJvmHeapUsage` (`> 85%` heap for `1m`)
- `LedgerImbalanceDetected` (`increase(fintech_ledger_imbalance_rejected_total[5m]) > 0`)
- `Iso20022RejectionSpike` (`increase(fintech_clearing_rejections_total[5m]) > 3`)
- `ClearingDlqPileup` (`increase(fintech_clearing_dlq_routed_total[5m]) > 0`)
- `PciPanViolationDetected` (`increase(fintech_compliance_pci_violations_total[5m]) > 0`)

---

## How to Run

### Option A: Hybrid Mode (Recommended on Windows / 1 GB WSL2)

```powershell
# 1. Ensure .env exists, then start core backing infrastructure + Nginx edge
if (!(Test-Path .env)) { Copy-Item .env.example .env }
docker compose --profile infra up -d --wait

# 2. Build all 3 executable JARs (and run tests)
.\gradlew.bat clean build --no-daemon

# 3. Launch payment-service (:8081), ledger-service (:8082), clearing-service (:8083)
.\start-local.ps1          # add -Wait to keep foregrounded; PIDs saved to logs\pids.json

# 4. Stop local Java services when finished
.\stop-local.ps1
```

> **WSL2 Memory Note (`1 GB` `.wslconfig`)**: Running `--profile infra` (`postgres`, `redis`, `kafka`, `nginx`) uses ~`648 MiB / 898 MiB` WSL2 RAM (`~90 MiB` swap) and keeps latency sub-second. Increase `.wslconfig` `memory` to `>= 1.5GB–2GB` before adding `--profile observability`.

### Option B: All-in-Docker Mode (Needs `>= 4 GB` WSL2 RAM)

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
.\gradlew.bat bootJar
docker compose --profile target --profile observability up -d --build
```

---

## Tests & Verification

### 1. Automated Gradle Unit & Integration Suite

```powershell
.\gradlew.bat clean build --no-daemon
```

| Service Module | Tests | Coverage |
| :--- | :--- | :--- |
| `payment-service` | `5` | Authorize/capture/refund lifecycle, Redis idempotency replay & conflict (`409`), refund sync check via `LedgerServiceClient`, raw PAN guardrail (`400`), merchant risk screening & velocity/daily limits, PCI scan/redaction, Kafka `payment.authorized` listener |
| `ledger-service` | `3` | Double-entry balance (`CARD_RECEIVABLE` / `MERCHANT_BALANCE`) & `422 LEDGER_IMBALANCE`, duplicate transaction `409`, global reconciliation, settlement payout math + `PaymentServiceClient` verification + `clearing.outbound` outbox, idempotent `payment.captured` listener |
| `clearing-service` | `3` | Valid `pacs.008` acceptance + `AM17` / `RR05` `422` rejections, poison `clearing.outbound` routing to `clearing.dlq` + `/api/v1/clearing/failed` + webhook dispatch, `clearing.outbound` -> `LedgerReconciliationClient` sync check -> `pacs.008` XML |

*(Total: **11 tests** across 3 modules.)*

### 2. Static Config Validation Checks

```powershell
docker run --rm -v "${PWD}\infra\nginx\nginx.conf:/etc/nginx/nginx.conf:ro" nginx:1.27-alpine nginx -t
docker compose --profile infra --profile observability config -q
```

### 3. Live End-to-End Smoke Test (Through Nginx `:80`)

```powershell
# 1. Nginx & Zomato merchant profile (payment-service :8081)
curl.exe -fsS http://127.0.0.1:80/nginx-health
curl.exe -fsS http://127.0.0.1:80/api/v1/merchants/zomato

# 2. Authorize -> Capture -> Refund for Zomato order (12500 paise = ₹125.00)
$auth = curl.exe -s -X POST http://127.0.0.1:80/api/v1/payments/authorize `
  -H "Content-Type: application/json" -H "Idempotency-Key: smoke-1" `
  -d '{"merchantId":"zomato","amountMinor":12500,"currency":"INR","cardToken":"tok_visa_4242"}' | ConvertFrom-Json
curl.exe -fsS -X POST "http://127.0.0.1:80/api/v1/payments/$($auth.id)/capture"
Start-Sleep -Seconds 3
curl.exe -fsS -X POST "http://127.0.0.1:80/api/v1/payments/$($auth.id)/refund" `
  -H "Content-Type: application/json" -d '{"amountMinor":2500}'

# 3. Settlement payout run (ledger-service -> payment-service -> clearing-outbound -> clearing-service -> reconcile)
curl.exe -fsS -X POST http://127.0.0.1:80/api/v1/settlements/run `
  -H "Content-Type: application/json" `
  -d '{"merchantId":"zomato","currency":"INR","settlementWindow":"Tp+1","grossAmountMinor":12500,"feeBps":150}'

# Unknown merchant rejection check (expects HTTP 422 MERCHANT_NOT_ELIGIBLE)
curl.exe -i -X POST http://127.0.0.1:80/api/v1/settlements/run `
  -H "Content-Type: application/json" `
  -d '{"merchantId":"unknown-store","currency":"INR","settlementWindow":"Tp+1","grossAmountMinor":12500}'

# 4. PCI scan, global ledger reconciliation & failed clearing records
curl.exe -fsS -X POST http://127.0.0.1:80/api/v1/compliance/pci-scan `
  -H "Content-Type: application/json" -d '{"source":"smoke","content":"pan=4111-1111-1111-1111"}'
curl.exe -fsS http://127.0.0.1:80/api/v1/ledger/reconcile
curl.exe -fsS http://127.0.0.1:80/api/v1/clearing/failed
```

---

## Project Layout

```text
fintech-ai-sre/
├── payment-service/        # Service 1 (:8081) — payments + compliance + LedgerServiceClient
├── ledger-service/         # Service 2 (:8082) — double-entry ledger + settlements + PaymentServiceClient
├── clearing-service/       # Service 3 (:8083) — ISO 20022 XML + webhooks + DLQ + LedgerReconciliationClient
├── infra/
│   ├── nginx/              # Edge reverse proxy routing & correlation ID config
│   ├── postgres/           # init.sql (pgvector, schemas, sre_readonly role)
│   ├── prometheus/         # scrape targets & 8 fintech SRE alert rules
│   ├── alertmanager/       # webhook receiver config
│   ├── loki/               # log retention config
│   ├── alloy/              # Docker + host logs/*.log collector
│   └── grafana/            # pre-provisioned datasources & dashboards
├── docker-compose.yml      # infra, target, and observability profiles
├── settings.gradle         # Active modules (payment-service, ledger-service, clearing-service)
├── build.gradle            # Java 17 + Spring Boot 4.1.0 + JUnit/Mockito test config
├── architecture-flow.html  # Interactive HLD diagram & step-by-step sample JSON visualizer
├── start-local.ps1         # Launches the 3 JVM services locally on Windows
├── stop-local.ps1          # Stops PIDs recorded in logs\pids.json
└── .env.example            # Default environment variables
```
