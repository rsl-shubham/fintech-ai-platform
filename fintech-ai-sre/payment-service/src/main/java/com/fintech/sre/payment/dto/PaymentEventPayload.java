package com.fintech.sre.payment.dto;

import java.util.UUID;

public record PaymentEventPayload(
        UUID eventId,
        String eventType,
        UUID paymentId,
        String merchantId,
        long amountMinor,
        String currency,
        String status,
        String correlationId,
        String occurredAt
) {
}
