# 2. A payment from request to bank clearing

Follow a sample payment to understand the product code before studying the AI layer.

## Step 1: the edge receives a request

The client sends an HTTP request to Nginx on port `80`. `infra/nginx/nginx.conf` routes `/api/v1/payments/...` to `payment-service` on `8081`. Nginx adds a correlation ID so logs across services can be associated with the same request, and applies a request-rate limit.

Start tracing a route in `payment-service/.../controller/PaymentController.java`. Controllers translate HTTP input into a service call; they should not own the core business rules.

## Step 2: payment-service accepts safely

`PaymentService` validates the requested amount and state transition. An `Idempotency-Key` protects against client retries: a retry should return the original result rather than charge twice. Redis supports the short-lived lock, and a database uniqueness constraint is the durable backstop. The service stores money as integer minor units (for example, paise) to avoid floating-point rounding.

`PanGuardrail` blocks raw card numbers before they can be persisted or logged. The sample uses a token such as `tok_visa_4242`, not a real card number.

Why both Redis and a database constraint? Redis coordinates concurrent attempts quickly; the database is the final authority if the cache expires or a race still reaches persistence.

## Step 3: durable state and an event are written together

The payment service stores the payment and an `outbox_events` row in its PostgreSQL transaction. A background `OutboxPublisher` later sends that event to Kafka. This is the transactional outbox pattern: a service does not risk committing a payment but losing the notification because a separate Kafka send failed.

Authorization emits `payment.authorized`; capture emits `payment.captured`; refund emits `payment.refunded`. The payment service also has compliance listeners: `PaymentAuthorizedListener` screens a new authorization and stores a risk assessment.

## Step 4: ledger-service records money movement

`ledger-service` consumes `payment.captured` in `PaymentCapturedListener`. `LedgerService` writes balanced debit and credit lines. Every transaction must satisfy total debits = total credits; invalid manual journal requests are rejected. This is the accounting control that makes a silent money imbalance visible.

When a settlement is requested, `SettlementService` checks merchant details through `PaymentServiceClient`, calculates fee and net payout in minor units, and saves a settlement batch plus an outbox event. It emits `clearing.outbound` for the next service.

## Step 5: clearing prepares a bank-style instruction

`clearing-service` consumes `clearing.outbound`. It asks ledger-service to reconcile the settlement batch before proceeding, then `Iso20022XmlBuilder` creates a `pacs.008` payment instruction and saves a clearing batch. The project can simulate rejection codes such as `AM17` (control sum mismatch) and `RR05` (debtor/regulatory validation).

Malformed or unprocessable Kafka messages go to `clearing.dlq`, then are stored by the DLQ listener for inspection. This prevents one poison message from stopping healthy messages behind it.

## Sync calls and events have different jobs

The services use REST when the caller needs an answer before continuing, such as checking merchant eligibility or confirming a settlement is balanced. They use Kafka for completed facts that other services can process independently. This reduces tight timing dependencies for downstream work while keeping necessary checks explicit.

## Where to read next in code

For any Java service, follow `controller/` → `service/` → `repository/` → `domain/` and `src/main/resources/db/migration/`. DTOs define the HTTP/event shapes. This path separates transport, business decisions, and persistence so a new developer can locate each kind of change.
