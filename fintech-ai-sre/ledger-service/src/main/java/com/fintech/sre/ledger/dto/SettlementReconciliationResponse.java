package com.fintech.sre.ledger.dto;

import com.fintech.sre.ledger.domain.SettlementStatus;

import java.time.Instant;
import java.util.UUID;

public record SettlementReconciliationResponse(
        UUID batchId,
        String merchantId,
        String settlementWindow,
        long totalGrossMinor,
        long feeMinor,
        long netPayoutMinor,
        boolean payoutMathValid,
        long totalDebitsMinor,
        long totalCreditsMinor,
        boolean ledgerBalanced,
        SettlementStatus status,
        Instant cutoffAt
) {
}
