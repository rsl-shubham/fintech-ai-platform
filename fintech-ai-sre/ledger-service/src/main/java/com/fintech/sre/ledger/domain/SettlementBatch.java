package com.fintech.sre.ledger.domain;

import jakarta.persistence.*;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

import java.time.Instant;
import java.util.UUID;

@Entity
@Table(name = "settlement_batches")
@Getter
@Setter
@NoArgsConstructor
public class SettlementBatch {

    @Id
    private UUID id;

    @Column(name = "merchant_id", nullable = false, length = 64)
    private String merchantId;

    @Column(nullable = false, length = 3)
    private String currency;

    @Column(name = "settlement_window", nullable = false, length = 16)
    private String settlementWindow;

    @Column(name = "total_gross_minor", nullable = false)
    private long totalGrossMinor;

    @Column(name = "fee_minor", nullable = false)
    private long feeMinor;

    @Column(name = "net_payout_minor", nullable = false)
    private long netPayoutMinor;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false, length = 24)
    private SettlementStatus status;

    @Column(name = "cutoff_at", nullable = false)
    private Instant cutoffAt;

    @Column(name = "created_at", nullable = false, updatable = false)
    private Instant createdAt;
}
