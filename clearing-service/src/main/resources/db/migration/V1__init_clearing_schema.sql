CREATE TABLE IF NOT EXISTS clearing_batches (
    id             UUID PRIMARY KEY,
    msg_id         VARCHAR(64)    NOT NULL UNIQUE,
    message_type   VARCHAR(16)    NOT NULL,
    merchant_id    VARCHAR(64)    NOT NULL,
    tx_count       INT            NOT NULL CHECK (tx_count > 0),
    currency       VARCHAR(3)     NOT NULL,
    control_sum    NUMERIC(19, 4) NOT NULL,
    debtor_iban    VARCHAR(34),
    payload_xml    TEXT           NOT NULL,
    status         VARCHAR(24)    NOT NULL,
    rejection_code VARCHAR(16),
    correlation_id VARCHAR(64),
    created_at     TIMESTAMPTZ    NOT NULL,
    updated_at     TIMESTAMPTZ    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_clearing_batches_status
    ON clearing_batches (status, created_at DESC);

CREATE TABLE IF NOT EXISTS dlq_records (
    id              UUID PRIMARY KEY,
    topic           VARCHAR(128) NOT NULL,
    kafka_partition INT          NOT NULL,
    kafka_offset    BIGINT       NOT NULL,
    message_key     VARCHAR(128),
    raw_payload     TEXT         NOT NULL,
    error_reason    VARCHAR(512) NOT NULL,
    status          VARCHAR(24)  NOT NULL,
    created_at      TIMESTAMPTZ  NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_dlq_records_status
    ON dlq_records (status, created_at DESC);

CREATE TABLE IF NOT EXISTS webhook_deliveries (
    id             UUID PRIMARY KEY,
    target_url     VARCHAR(512) NOT NULL,
    event_type     VARCHAR(64)  NOT NULL,
    payload        TEXT         NOT NULL,
    status         VARCHAR(24)  NOT NULL,
    correlation_id VARCHAR(64),
    created_at     TIMESTAMPTZ  NOT NULL
);
