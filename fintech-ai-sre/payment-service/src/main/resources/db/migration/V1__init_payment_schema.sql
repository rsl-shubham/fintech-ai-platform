CREATE TABLE IF NOT EXISTS payments (
    id                    UUID PRIMARY KEY,
    idempotency_key       VARCHAR(128) NOT NULL UNIQUE,
    merchant_id           VARCHAR(64)  NOT NULL,
    amount_minor          BIGINT       NOT NULL CHECK (amount_minor > 0),
    currency              VARCHAR(3)   NOT NULL,
    card_token            VARCHAR(128) NOT NULL,
    status                VARCHAR(24)  NOT NULL,
    refunded_amount_minor BIGINT       NOT NULL DEFAULT 0,
    correlation_id        VARCHAR(64),
    version               BIGINT       NOT NULL DEFAULT 0,
    created_at            TIMESTAMPTZ  NOT NULL,
    updated_at            TIMESTAMPTZ  NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_payments_merchant_created
    ON payments (merchant_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_payments_status
    ON payments (status);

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

CREATE INDEX IF NOT EXISTS idx_outbox_unpublished
    ON outbox_events (published, created_at ASC)
    WHERE published = FALSE;
