CREATE SCHEMA IF NOT EXISTS compliance;

CREATE TABLE IF NOT EXISTS compliance.merchants (
    id                      UUID PRIMARY KEY,
    merchant_code           VARCHAR(64)  NOT NULL UNIQUE,
    name                    VARCHAR(128) NOT NULL,
    risk_tier               VARCHAR(16)  NOT NULL,
    daily_limit_minor       BIGINT       NOT NULL CHECK (daily_limit_minor > 0),
    max_velocity_per_minute INT          NOT NULL DEFAULT 20,
    settlement_sla          VARCHAR(16)  NOT NULL,
    created_at              TIMESTAMPTZ  NOT NULL,
    updated_at              TIMESTAMPTZ  NOT NULL
);

CREATE TABLE IF NOT EXISTS compliance.risk_assessments (
    id             UUID PRIMARY KEY,
    payment_id     UUID         NOT NULL,
    merchant_code  VARCHAR(64)  NOT NULL,
    amount_minor   BIGINT       NOT NULL,
    currency       VARCHAR(3)   NOT NULL,
    velocity_count INT          NOT NULL,
    decision       VARCHAR(16)  NOT NULL,
    reason         VARCHAR(255) NOT NULL,
    correlation_id VARCHAR(64),
    created_at     TIMESTAMPTZ  NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_risk_assessments_merchant_time
    ON compliance.risk_assessments (merchant_code, created_at DESC);

CREATE TABLE IF NOT EXISTS compliance.pci_audit_scans (
    id             UUID PRIMARY KEY,
    scanned_target VARCHAR(128) NOT NULL,
    findings_count INT          NOT NULL,
    status         VARCHAR(24)  NOT NULL,
    details        TEXT         NOT NULL,
    created_at     TIMESTAMPTZ  NOT NULL
);

INSERT INTO compliance.merchants (id, merchant_code, name, risk_tier, daily_limit_minor, max_velocity_per_minute, settlement_sla, created_at, updated_at)
VALUES
    ('11111111-1111-1111-1111-111111111101', 'merch-001', 'Apex Retail Payments', 'LOW', 50000000, 30, 'Tp+1', NOW(), NOW()),
    ('11111111-1111-1111-1111-111111111102', 'merch-002', 'Nova Digital Goods', 'MEDIUM', 10000000, 15, 'Tp+1', NOW(), NOW()),
    ('11111111-1111-1111-1111-111111111103', 'merch-high-risk', 'CrossBorder Remit Demo', 'HIGH', 5000000, 5, 'Tp+0', NOW(), NOW())
ON CONFLICT (merchant_code) DO NOTHING;
