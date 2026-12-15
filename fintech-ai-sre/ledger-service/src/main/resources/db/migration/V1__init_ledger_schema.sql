CREATE TABLE IF NOT EXISTS accounts (
    id            UUID PRIMARY KEY,
    account_code  VARCHAR(96) NOT NULL UNIQUE,
    account_type  VARCHAR(32) NOT NULL,
    merchant_id   VARCHAR(64),
    currency      VARCHAR(3)  NOT NULL,
    balance_minor BIGINT      NOT NULL DEFAULT 0,
    version       BIGINT      NOT NULL DEFAULT 0,
    created_at    TIMESTAMPTZ NOT NULL,
    updated_at    TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS ledger_entries (
    id             UUID PRIMARY KEY,
    transaction_id UUID        NOT NULL,
    account_id     UUID        NOT NULL REFERENCES accounts(id),
    entry_type     VARCHAR(16) NOT NULL CHECK (entry_type IN ('DEBIT', 'CREDIT')),
    amount_minor   BIGINT      NOT NULL CHECK (amount_minor > 0),
    currency       VARCHAR(3)  NOT NULL,
    description    VARCHAR(255),
    correlation_id VARCHAR(64),
    created_at     TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ledger_entries_tx
    ON ledger_entries (transaction_id);

CREATE INDEX IF NOT EXISTS idx_ledger_entries_created
    ON ledger_entries (created_at DESC);

CREATE TABLE IF NOT EXISTS settlement_batches (
    id                UUID PRIMARY KEY,
    merchant_id       VARCHAR(64) NOT NULL,
    currency          VARCHAR(3)  NOT NULL,
    settlement_window VARCHAR(16) NOT NULL,
    total_gross_minor BIGINT      NOT NULL CHECK (total_gross_minor > 0),
    fee_minor         BIGINT      NOT NULL CHECK (fee_minor >= 0),
    net_payout_minor  BIGINT      NOT NULL CHECK (net_payout_minor >= 0),
    status            VARCHAR(24) NOT NULL,
    cutoff_at         TIMESTAMPTZ NOT NULL,
    created_at        TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_settlement_batches_merchant
    ON settlement_batches (merchant_id, created_at DESC);

CREATE TABLE IF NOT EXISTS outbox_events (
    id             UUID PRIMARY KEY,
    aggregate_type VARCHAR(64)  NOT NULL,
    aggregate_id   UUID         NOT NULL,
    topic          VARCHAR(128) NOT NULL,
    event_type     VARCHAR(64)  NOT NULL,
    payload        TEXT         NOT NULL,
    published      BOOLEAN      NOT NULL DEFAULT FALSE,
    created_at     TIMESTAMPTZ  NOT NULL,
    published_at   TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_ledger_outbox_unpublished
    ON outbox_events (published, created_at ASC)
    WHERE published = FALSE;
