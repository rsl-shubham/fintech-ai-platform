# Ledger Service — Architecture and Dependencies

## Overview
ledger-service is the accounting record of the platform. It writes every captured payment as balanced debit and credit lines, and it creates merchant payouts, called settlements. It is a Java 17 Spring Boot application on port 8082. Its container is `fintech-ledger-service`, and its logs in Loki have the label `service="ledger-service"`.

## Double-Entry Rules
In ledger-service every transaction has at least two lines, and total debits must equal total credits. If they do not match, the whole request is rejected with HTTP 422 `LEDGER_IMBALANCE` and nothing is saved.

- **Captured payment**: debit `CARD_RECEIVABLE:<currency>`, credit `MERCHANT_BALANCE:<merchant>:<currency>`, with the same amount.
- **Settlement**: debit `MERCHANT_BALANCE` with the gross amount, credit `PLATFORM_FEE` with the fee, credit `MERCHANT_PAYOUT_DUE` with the rest.

Account types are `CUSTOMER`, `MERCHANT_ESCROW`, `FEE_REVENUE` and `SETTLEMENT_PAYABLE`.

## API Endpoints
ledger-service has these endpoints:
- `POST /api/v1/ledger/entries` — save a manual transaction.
- `GET /api/v1/ledger/transactions/{transactionId}` — read the lines of one transaction. The transaction ID of a captured payment is the payment ID.
- `GET /api/v1/ledger/reconcile` — compare all debits with all credits.
- `POST /api/v1/settlements/run` — create a merchant payout.
- `GET /api/v1/settlements/{id}/reconcile` — check one settlement and update its status.

## Settlement Flow
A settlement starts only when someone calls `POST /api/v1/settlements/run`. There is no schedule.
1. ledger-service asks payment-service for the merchant profile.
2. It calculates the fee. The default is 150 basis points, which is 1.5%, rounded half up. The payout is the gross amount minus the fee.
3. It saves the ledger lines, the batch and an event for `clearing.outbound`.

The settlement window is `Tp+0` (cutoff in 4 hours) or `Tp+1` (24 hours). Batch status is `CREATED`, then `RECONCILED` or `IMBALANCED` after a check.

## Error Codes
ledger-service returns these errors:
- 400 `VALIDATION_ERROR` — wrong input, or the currency does not match the account.
- 404 `SETTLEMENT_BATCH_NOT_FOUND`.
- 409 `DUPLICATE_TRANSACTION` — this transaction ID is already saved.
- 422 `LEDGER_IMBALANCE` — debits and credits differ.
- 422 `MERCHANT_NOT_ELIGIBLE` — the merchant does not exist in payment-service.
- 503 `DOWNSTREAM_UNAVAILABLE` — payment-service did not answer.

## Database
ledger-service uses PostgreSQL through a pool of 15 connections. A request waits at most 3 seconds for a connection.
- `ledger.accounts` — accounts and their balances.
- `ledger.ledger_entries` — all debit and credit lines.
- `ledger.settlement_batches` — merchant payouts.
- `ledger.outbox_events` — events waiting for Kafka, or already sent.

If PostgreSQL is down, postings and settlements fail. ledger-service does not use Redis.

## Kafka
- Reads `payment.captured` in the consumer group `ledger-service-group`. If the same payment arrives twice, the second message is skipped.
- Sends `clearing.outbound` after a settlement. The event is saved in `ledger.outbox_events` first and sent by a job that runs every 2 seconds.

ledger-service has no dead letter queue for `payment.captured`. A message that keeps failing is tried several times, logged as `Failed to process payment.captured`, and then skipped. That payment then has no ledger entries.

## Calls to Other Services
- ledger-service calls payment-service: `GET /api/v1/merchants/{merchantCode}`, before each settlement. It waits up to 2 seconds to connect and 5 seconds for the answer.
- payment-service calls ledger-service before each refund.
- clearing-service calls ledger-service to check each settlement before clearing.

If ledger-service is down, refunds fail with 503 and clearing messages go to the DLQ.

## Monitoring
Prometheus reads ledger-service at `/actuator/prometheus`. Useful counters:
- `fintech_ledger_journal_posted_total` — saved transactions.
- `fintech_ledger_imbalance_rejected_total` — rejected, unbalanced requests.
- `fintech_settlements_batches_total` — created settlements.
- `fintech_downstream_calls_total{target="payment-service"}` — calls to payment-service.

Alerts that can fire for it: `LedgerImbalanceDetected`, `ServiceDown`, `HighHttp5xxRate`, `HikariPoolExhaustionPending` and `HighJvmHeapUsage`.
