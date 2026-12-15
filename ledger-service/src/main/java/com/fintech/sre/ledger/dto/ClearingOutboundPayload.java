package com.fintech.sre.ledger.dto;

import java.util.UUID;

public record ClearingOutboundPayload(
        UUID eventId,
        String eventType,
        UUID batchId,
        String merchantId,
        String currency,
        long netPayoutMinor,
        String settlementWindow,
        String correlationId,
        String occurredAt
) {
}
