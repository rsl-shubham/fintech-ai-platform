package com.fintech.sre.payment.dto;

import com.fintech.sre.payment.domain.Payment;
import com.fintech.sre.payment.domain.PaymentStatus;

import java.time.Instant;
import java.util.UUID;

public record PaymentResponse(
        UUID id,
        String idempotencyKey,
        String merchantId,
        long amountMinor,
        long refundedAmountMinor,
        String currency,
        String cardToken,
        PaymentStatus status,
        String correlationId,
        Instant createdAt,
        Instant updatedAt
) {
    public static PaymentResponse from(Payment payment) {
        return new PaymentResponse(
                payment.getId(),
                payment.getIdempotencyKey(),
                payment.getMerchantId(),
                payment.getAmountMinor(),
                payment.getRefundedAmountMinor(),
                payment.getCurrency(),
                payment.getCardToken(),
                payment.getStatus(),
                payment.getCorrelationId(),
                payment.getCreatedAt(),
                payment.getUpdatedAt()
        );
    }
}
