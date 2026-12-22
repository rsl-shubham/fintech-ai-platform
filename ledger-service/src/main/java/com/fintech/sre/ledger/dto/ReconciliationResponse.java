package com.fintech.sre.ledger.dto;

import java.util.UUID;

/** Totals in minor currency units. A null transaction ID represents the entire ledger. */
public record ReconciliationResponse(
        UUID transactionId,
        long totalDebitsMinor,
        long totalCreditsMinor,
        long differenceMinor,
        boolean balanced
) {
    public static ReconciliationResponse fromTotals(UUID transactionId, long totalDebitsMinor, long totalCreditsMinor) {
        long differenceMinor = totalDebitsMinor - totalCreditsMinor;
        return new ReconciliationResponse(transactionId, totalDebitsMinor, totalCreditsMinor, differenceMinor,
                differenceMinor == 0);
    }
}
