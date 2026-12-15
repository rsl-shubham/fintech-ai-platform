package com.fintech.sre.ledger.dto;

import java.util.UUID;

public record ReconciliationResponse(
        UUID transactionId,
        long totalDebitsMinor,
        long totalCreditsMinor,
        long differenceMinor,
        boolean balanced
) {
}
