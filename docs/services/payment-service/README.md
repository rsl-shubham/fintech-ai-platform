# Payment Service (`payment-service`)

- **Port:** `8081`
- **Database Schemas:** `payment`, `compliance`
- **Source Path:** [`payment-service/`](../../../payment-service)

---

## 1. Responsibilities

`payment-service` is the entry point for card payments and merchant compliance:

- **Payment Lifecycle:** Authorizes, captures, and refunds payments.
- **Duplicate Protection:** Uses Redis locks with the `Idempotency-Key` header so network retries never charge a customer twice.
- **PAN Guardrail:** Rejects requests containing raw card numbers (PANs) before storing or logging them.
- **Merchant & Risk Screening:** Stores merchant profiles, daily limits, and per-minute velocity limits, and screens transactions for risk.
- **PCI-DSS Scanner:** Scans text payloads for unmasked cardholder data using Luhn validation and stores audit scan results.

---

## 2. Architecture & Data Flow

```text
POST /api/v1/payments/authorize (Idempotency-Key)
   │
   ├──► Redis (:6379)           [Acquire idempotency lock]
   ├──► PanGuardrail            [Block raw card numbers]
   ├──► PostgreSQL (payment)    [Save payment + outbox_events row]
   └──► OutboxPublisher ──► Kafka: payment.authorized
                                     │
                                     ▼
                       PaymentAuthorizedListener (payment-compliance-group)
                       [Runs risk screening & saves to compliance schema]

POST /api/v1/payments/{id}/refund
   │
   ├──► Sync REST (LedgerServiceClient) ──► ledger-service (:8082)
   │      GET /api/v1/ledger/transactions/{id}   [Returns 503 if ledger is down]
   └──► PostgreSQL (payment) + Outbox ─▶ Kafka: payment.refunded
```

---

## 3. Database Tables

- **`payment` schema:**
  - `payments` — payment state (`AUTHORIZED`, `CAPTURED`, `REFUNDED`), merchant, amount in minor units, currency.
  - `outbox_events` — unpublished and published Kafka domain events (`payment.authorized`, `payment.captured`, `payment.refunded`).
- **`compliance` schema:**
  - `merchants` — merchant profiles, risk tiers (`LOW`, `MEDIUM`, `HIGH`), daily limits, and velocity limits.
  - `risk_assessments` — risk screening decisions per payment.
  - `pci_audit_scans` — PCI-DSS scan results and violation counts.

Pre-seeded merchants (`V3__seed_realistic_merchants.sql`): `zomato` (`LOW`), `swiggy` (`MEDIUM`), and `flipkart-intl` (`HIGH`).

---

## 4. REST API Endpoints

- `POST /api/v1/payments/authorize` — authorize a payment (requires `Idempotency-Key` header)
- `POST /api/v1/payments/{id}/capture` — capture an authorized payment
- `POST /api/v1/payments/{id}/refund` — refund a captured payment (calls `ledger-service` synchronously first)
- `GET /api/v1/payments/{id}` — fetch payment details
- `POST /api/v1/merchants` | `GET /api/v1/merchants/{merchantCode}` — create/update or fetch merchant profile
- `POST /api/v1/compliance/risk-screen` — run risk screening on a payment request
- `POST /api/v1/compliance/pci-scan` | `GET /api/v1/compliance/pci-scan` — run or inspect PCI-DSS PAN scans

---

## 5. Configuration

Key environment variables (defined in [`application.yaml`](../../../payment-service/src/main/resources/application.yaml)):
- `DB_URL`, `DB_USERNAME`, `DB_PASSWORD` — PostgreSQL connection (`currentSchema=payment`)
- `REDIS_HOST`, `REDIS_PORT` — Redis connection for idempotency locks
- `KAFKA_SERVERS` — Kafka bootstrap servers
- `LEDGER_SERVICE_URL` — base URL for `ledger-service` (default `http://localhost:8082`)
- `IDEMPOTENCY_LOCK_TTL_SECONDS` — Redis lock lifetime (default `30`)

---

## 6. Key Terms Explained

- **Idempotency Key:** A client-generated unique token sent in the `Idempotency-Key` header. If the same request arrives twice due to a retry, the service returns the first result instead of creating a second charge.
- **PAN (Primary Account Number):** The full credit or debit card number. Under PCI-DSS rules, raw PANs must never be stored in plain text or written to logs; services use tokens like `tok_visa_4242` instead.
- **Luhn Check:** A standard checksum formula used to verify whether a sequence of digits is a valid card number so the PCI scanner can detect leaked PANs.
- **Velocity Limit:** The maximum number of transactions a merchant is allowed per minute before risk screening flags or blocks traffic.
