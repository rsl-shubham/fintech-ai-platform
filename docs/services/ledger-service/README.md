# Ledger Service (`ledger-service`)

- **Port:** `8082`
- **Database Schema:** `ledger`
- **Source Path:** [`ledger-service/`](../../../ledger-service)

---

## 1. Responsibilities

`ledger-service` is the accounting source of truth for all money movement:

- **Double-Entry Bookkeeping:** Records every transaction as balanced `DEBIT` and `CREDIT` lines (`sum(debits) == sum(credits)`).
- **Imbalance Rejection:** Rejects unbalanced journal entries with HTTP `422` (`LEDGER_IMBALANCE`) and increments `fintech_ledger_imbalance_rejected_total`.
- **Reconciliation:** Verifies whether all entries globally—or for a specific settlement batch—are balanced.
- **Merchant Settlements:** Calculates fees in the smallest unit of the currency, creates payout batches (`Tp+0` / `Tp+1`), and triggers bank clearing.

---

## 2. Architecture & Data Flow

```text
Kafka: payment.captured
   │
   ▼
PaymentCapturedListener (ledger-service-group)
   └── Posts balanced double-entry rows into ledger.ledger_entries

POST /api/v1/settlements/run
   │
   ├──► Sync REST (PaymentServiceClient) ──► payment-service (:8081)
   │      GET /api/v1/merchants/{merchantCode}
   │      [Returns 422 if unknown/blocked, 503 if payment-service is down]
   │
   ├──► PostgreSQL (ledger)    [Save settlement_batches + outbox_events row]
   └──► OutboxPublisher ──► Kafka: clearing.outbound (consumed by clearing-service)
```

---

## 3. Database Tables (`ledger` schema)

- `accounts` — ledger accounts (`CARD_RECEIVABLE`, `MERCHANT_BALANCE`, `PLATFORM_FEE`, `MERCHANT_PAYOUT_DUE`, etc.)
- `ledger_entries` — immutable `DEBIT` and `CREDIT` rows linked by `transaction_id` and `currency`
- `settlement_batches` — merchant payout batches with gross amount, fee, net payout, and settlement window
- `outbox_events` — queued `clearing.outbound` events waiting for Kafka publishing

---

## 4. REST API Endpoints

- `POST /api/v1/ledger/entries` — post a manual double-entry journal transaction
- `GET /api/v1/ledger/transactions/{transactionId}` — list all journal lines for a transaction
- `GET /api/v1/ledger/reconcile` — run global debit-vs-credit balance reconciliation
- `POST /api/v1/settlements/run` — validate merchant eligibility, compute fees, and start a settlement batch
- `GET /api/v1/settlements/{id}/reconcile` — reconcile a specific settlement batch

---

## 5. Configuration

Key environment variables (defined in [`application.yaml`](../../../ledger-service/src/main/resources/application.yaml)):
- `DB_URL`, `DB_USERNAME`, `DB_PASSWORD` — PostgreSQL connection (`currentSchema=ledger`)
- `KAFKA_SERVERS` — Kafka bootstrap servers
- `PAYMENT_SERVICE_URL` — base URL for `payment-service` (default `http://localhost:8081`)
- `LEDGER_DEFAULT_FEE_BPS` — default settlement fee in basis points (default `150`, which equals `1.50%`)

---

## 6. Key Terms Explained

- **Double-Entry Accounting:** Every financial event writes at least two equal and opposite lines—a `DEBIT` and a `CREDIT`—so money is never created or lost silently.
- **Minor Units:** Storing money as whole integers in the smallest currency unit (for example, `12500` paise instead of `125.00` INR) to avoid floating-point rounding errors.
- **Settlement Window (`Tp+0` / `Tp+1`):** How many days after a payment (`Tp` = transaction day) the merchant receives their payout (`Tp+0` = same day, `Tp+1` = next day).
- **Basis Points (`bps`):** A percentage unit where `100 bps = 1%` (`150 bps = 1.50%`).
