package com.fintech.sre.ledger.dto;

import com.fintech.sre.ledger.domain.SettlementBatch;
import com.fintech.sre.ledger.domain.SettlementStatus;

import java.time.Instant;
import java.util.UUID;

public record SettlementBatchResponse(
        UUID id,
        String merchantId,
        String currency,
        String settlementWindow,
        long totalGrossMinor,
        long feeMinor,
        long netPayoutMinor,
        SettlementStatus status,
        Instant cutoffAt,
        Instant createdAt
) {
    public static SettlementBatchResponse from(SettlementBatch batch) {
        return new SettlementBatchResponse(
                batch.getId(),
                batch.getMerchantId(),
                batch.getCurrency(),
                batch.getSettlementWindow(),
                batch.getTotalGrossMinor(),
                batch.getFeeMinor(),
                batch.getNetPayoutMinor(),
                batch.getStatus(),
                batch.getCutoffAt(),
                batch.getCreatedAt()
        );
    }
}
