# Payment Service — Architecture and Dependencies

## Overview
payment-service handles card payments: authorize (approve the payment), capture (take the money) and refund (give it back). It also stores merchant profiles, checks payments for risk, and scans text for card numbers. It is a Java 17 Spring Boot application on port 8081. Its container is `fintech-payment-service`, and its logs in Loki have the label `service="payment-service"`.

## API Endpoints
payment-service has these endpoints. Clients reach them through Nginx on port 80.
- `POST /api/v1/payments/authorize` — create a payment. Needs the `Idempotency-Key` header.
- `POST /api/v1/payments/{id}/capture` — capture the full amount. Partial capture does not exist.
- `POST /api/v1/payments/{id}/refund` — refund all or part of a captured payment.
- `GET /api/v1/payments/{id}` — read one payment.
- `POST /api/v1/merchants` and `GET /api/v1/merchants/{merchantCode}` — save or read a merchant profile.
- `POST /api/v1/compliance/risk-screen` — run a risk check.
- `POST /api/v1/compliance/pci-scan` and `GET /api/v1/compliance/pci-scan` — scan text for card numbers, or read the audit report.

## Payment States
A payment in payment-service moves through these states:
- `AUTHORIZED` — approved, not captured yet. It does not expire by itself.
- `CAPTURED` — the money was taken. After a partial refund the payment stays `CAPTURED`.
- `REFUNDED` — the full amount was refunded.

Only an `AUTHORIZED` payment can be captured, and only a `CAPTURED` payment can be refunded. Anything else returns HTTP 409 `INVALID_PAYMENT_STATE`. Amounts are stored in minor units: 12500 means ₹125.00.

## Error Codes
payment-service returns these errors:
- 400 `VALIDATION_ERROR` — a field or the `Idempotency-Key` header is missing or wrong.
- 400 `PCI_RAW_PAN_REJECTED` — a real card number was sent instead of a token.
- 404 `PAYMENT_NOT_FOUND` or `MERCHANT_NOT_FOUND`.
- 409 `IDEMPOTENCY_CONFLICT` — the key was already used with different data, or the same request is still running.
- 409 `INVALID_PAYMENT_STATE` — wrong state, or the refund is larger than the remaining amount.
- 503 `DOWNSTREAM_UNAVAILABLE` — ledger-service did not answer during a refund.
- 500 — an unexpected error, for example when PostgreSQL or Redis is down.

## Database
payment-service uses PostgreSQL through a pool of 15 connections. A request waits at most 3 seconds for a connection.
- `payment.payments` — all payments. The `idempotency_key` column is unique.
- `payment.outbox_events` — events waiting for Kafka, or already sent.
- `compliance.merchants` — merchant profiles and limits.
- `compliance.risk_assessments` — the result of each risk check.
- `compliance.pci_audit_scans` — results of card number scans.

If PostgreSQL is down, all payment operations fail.

## Redis
payment-service is the only service that uses Redis. It saves a lock named `idempotency:payment:<key>` for at most 30 seconds, so that two equal requests cannot run at the same time. There are no user sessions and no cached data in Redis.

If Redis is down, new authorizations fail with HTTP 500. Capture, refund and lookup still work.

## Kafka
payment-service saves each event in `payment.outbox_events` together with the payment. A background job sends waiting events to Kafka every 2 seconds. This is called the outbox pattern.
- Sends: `payment.authorized`, `payment.captured`, `payment.refunded`.
- Reads: `payment.authorized`, in the consumer group `payment-compliance-group`, to run the risk check.

No service reads `payment.refunded` today, so a refund does not create ledger entries. If Kafka is down, payments still work and the events wait in the table.

## Calls to Other Services
Before a refund, payment-service calls ledger-service: `GET /api/v1/ledger/transactions/{id}`. It waits up to 2 seconds to connect and 5 seconds for the answer. If ledger-service fails, the refund returns 503 and nothing changes. If ledger-service answers but has no entries yet, the refund continues and a warning is logged.

ledger-service calls payment-service to read merchant profiles before a settlement.

## Risk Screening
The risk check runs after a payment is authorized, so it does not stop the payment. It only saves a decision:
- `BLOCK` — a card number was found, the amount is above the merchant limit, or there were too many payments in one minute.
- `REVIEW` — the merchant has risk tier `HIGH`.
- `APPROVE` — all checks passed.

An unknown merchant is created automatically with tier `MEDIUM`. Ready-made merchants include `zomato` (LOW), `swiggy` (MEDIUM) and `flipkart-intl` (HIGH).

## Monitoring
Prometheus reads payment-service at `/actuator/prometheus`. Useful counters:
- `fintech_payments_authorized_total`, `fintech_payments_captured_total`, `fintech_payments_refunded_total`
- `fintech_payments_idempotency_hits_total`, `fintech_payments_pan_rejected_total`
- `fintech_compliance_pci_violations_total`, `fintech_compliance_risk_decisions_total`
- `fintech_downstream_calls_total{target="ledger-service"}`

Alerts that can fire for it: `ServiceDown`, `HighHttp5xxRate`, `HikariPoolExhaustionPending`, `HighJvmHeapUsage` and `PciPanViolationDetected`.
