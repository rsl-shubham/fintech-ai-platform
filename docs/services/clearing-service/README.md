# Clearing Service (`clearing-service`)

- **Port:** `8083`
- **Database Schema:** `clearing`
- **Source Path:** [`clearing-service/`](../../../clearing-service)

---

## 1. Responsibilities

`clearing-service` prepares bank payout messages and tracks failures:

- **ISO 20022 XML Generation:** Builds `pacs.008` XML payment instruction messages via `Iso20022XmlBuilder`.
- **Bank Rejection Simulation:** Validates control sums and debtor IBAN/name rules, returning ISO 20022 `pacs.002` rejection codes (`AM17` or `RR05`) with HTTP `422` when invalid.
- **Dead Letter Queue (DLQ) Handling:** Catches malformed or unprocessable Kafka messages from `clearing.outbound`, routes them to `clearing.dlq`, and persists failure details in PostgreSQL.
- **Webhook Dispatch:** Stores the destination and payload of a requested webhook. The current handler records the request without making an HTTP delivery.

---

## 2. Architecture & Data Flow

```text
Kafka: clearing.outbound (from ledger-service)
   │
   ▼
ClearingKafkaListeners (clearing-service-group)
   │
   ├── Valid event:
   │     ├──► Sync REST (LedgerReconciliationClient) ──► ledger-service (:8082)
   │     │      GET /api/v1/settlements/{batchId}/reconcile
   │     └──► Build pacs.008 XML & save to clearing.clearing_batches
   │
   └── Poison / malformed event:
         └──► Route to Kafka: clearing.dlq
                │
                ▼
         DLQ Listener (clearing-service-group-dlq)
         └──► Save record to clearing.dlq_records (exposed at GET /api/v1/clearing/failed)
```

---

## 3. Database Tables (`clearing` schema)

- `clearing_batches` — submitted clearing batches, `msg_id`, `control_sum`, `status`, and `rejection_code` (`AM17`, `RR05`)
- `dlq_records` — failed Kafka events with topic, partition, offset, `error_reason`, and status
- `webhook_deliveries` — outbound webhook notification records

---

## 4. REST API Endpoints

- `POST /api/v1/clearing/send` — submit an ISO 20022 `pacs.008` clearing batch (`422` if rejected)
- `GET /api/v1/clearing/batches/{id}` — inspect a clearing batch status and rejection details
- `POST /api/v1/clearing/webhooks` — record a clearing status webhook request (`202 Accepted`)
- `GET /api/v1/clearing/failed` — list Dead Letter Queue (`dlq_records`) failures

---

## 5. Configuration

Key environment variables (defined in [`application.yaml`](../../../clearing-service/src/main/resources/application.yaml)):
- `DB_URL`, `DB_USERNAME`, `DB_PASSWORD` — PostgreSQL connection (`currentSchema=clearing`)
- `KAFKA_SERVERS` — Kafka bootstrap servers
- `LEDGER_SERVICE_URL` — base URL for `ledger-service` (default `http://localhost:8082`)

---

## 6. Key Terms Explained

- **ISO 20022 (`pacs.008` / `pacs.002`):** The global XML messaging standard banks use to exchange payment instructions. `pacs.008` is the payment transfer instruction; `pacs.002` is the bank's status/rejection report.
- **Rejection Codes (`AM17`, `RR05`):** Standard ISO 20022 error codes. `AM17` means the declared control sum does not match the sum of individual transactions; `RR05` means regulatory/debtor IBAN or name validation failed.
- **Dead Letter Queue (DLQ):** A fallback Kafka topic (`clearing.dlq`) where broken or unparseable messages are moved so they do not block the main queue (`clearing.outbound`) from processing healthy payments.
