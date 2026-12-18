# Clearing Service — Architecture and Dependencies

## Overview
clearing-service prepares merchant payouts for the bank. It turns each settlement into an ISO 20022 `pacs.008` payment message, checks it and saves it. It is a Java 17 Spring Boot application on port 8083. Its container is `fintech-clearing-service`, and its logs in Loki have the label `service="clearing-service"`.

There is no real bank connection. Acceptance and rejection are simulated inside the service.

## Clearing Flow
clearing-service handles each message from `clearing.outbound` like this:
1. It checks that `batchId`, `merchantId`, `currency` and `netPayoutMinor` are present, and that the amount is positive.
2. It asks ledger-service to confirm that the settlement balances.
3. It builds the `pacs.008` XML and saves the batch in `clearing.clearing_batches`.
4. If any step fails, it sends the message to `clearing.dlq`.

There are no schedules. Work starts when a message or an API call arrives.

## Batch States and Rejection Codes
A clearing batch is saved as `ACCEPTED` or `REJECTED`. Rejected batches have a code:
- `AM17` — the declared total does not match the sum of the transactions.
- `RR05` — the debtor name is missing, or the debtor IBAN is missing or wrong.

A rejected call to `/api/v1/clearing/send` returns HTTP 422. Batches from Kafka get the message ID `PACS008-` plus the first 8 characters of the settlement batch ID.

## API Endpoints
clearing-service has these endpoints:
- `POST /api/v1/clearing/send` — submit a batch directly.
- `GET /api/v1/clearing/batches/{id}` — read one batch.
- `GET /api/v1/clearing/failed` — list the latest 100 DLQ records.
- `POST /api/v1/clearing/webhooks` — record a webhook. It is only saved with status `DISPATCHED`. No message is really sent to the target address.

Errors: 404 `CLEARING_BATCH_NOT_FOUND`, 409 `DUPLICATE_MSG_ID`, 400 `VALIDATION_ERROR`.

## Database
clearing-service uses PostgreSQL through a pool of 15 connections. A request waits at most 3 seconds for a connection.
- `clearing.clearing_batches` — all batches, with status, rejection code and XML.
- `clearing.dlq_records` — messages that could not be processed. New records have status `PENDING_REVIEW`.
- `clearing.webhook_deliveries` — recorded webhooks.

clearing-service does not use Redis.

## Kafka and the Dead Letter Queue
- Reads `clearing.outbound` in the consumer group `clearing-service-group`.
- Sends failed messages to `clearing.dlq`.
- Reads `clearing.dlq` in the consumer group `clearing-service-group-dlq` and saves each message in `clearing.dlq_records`.

The real reason for a failure is only in the log line `Routing poison message to clearing.dlq`. The `error_reason` column always contains `Routed to clearing.dlq`. There is no automatic replay of DLQ messages.

## Calls to Other Services
clearing-service calls ledger-service: `GET /api/v1/settlements/{id}/reconcile`. It waits up to 2 seconds to connect and 5 seconds for the answer. There is no retry. If ledger-service is down or slow, healthy messages go to the DLQ and must be sent again by hand.

No other service calls clearing-service.

## Monitoring
Prometheus reads clearing-service at `/actuator/prometheus`. Useful counters:
- `fintech_clearing_batches_accepted_total` and `fintech_clearing_rejections_total`
- `fintech_clearing_dlq_routed_total` — messages sent to the DLQ.
- `fintech_clearing_dlq_recorded_total` — DLQ messages saved in the database.
- `fintech_downstream_calls_total{target="ledger-service"}`

Alerts that can fire for it: `ClearingDlqPileup`, `Iso20022RejectionSpike`, `ServiceDown`, `HighHttp5xxRate`, `HikariPoolExhaustionPending` and `HighJvmHeapUsage`.
