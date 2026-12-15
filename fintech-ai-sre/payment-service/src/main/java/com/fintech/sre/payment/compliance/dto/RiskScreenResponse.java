package com.fintech.sre.payment.compliance.dto;

import com.fintech.sre.payment.compliance.domain.RiskAssessment;
import com.fintech.sre.payment.compliance.domain.RiskDecision;

import java.time.Instant;
import java.util.UUID;

public record RiskScreenResponse(
        UUID assessmentId,
        UUID paymentId,
        String merchantCode,
        long amountMinor,
        String currency,
        int velocityCount,
        RiskDecision decision,
        String reason,
        String correlationId,
        Instant createdAt
) {
    public static RiskScreenResponse from(RiskAssessment assessment) {
        return new RiskScreenResponse(
                assessment.getId(),
                assessment.getPaymentId(),
                assessment.getMerchantCode(),
                assessment.getAmountMinor(),
                assessment.getCurrency(),
                assessment.getVelocityCount(),
                assessment.getDecision(),
                assessment.getReason(),
                assessment.getCorrelationId(),
                assessment.getCreatedAt()
        );
    }
}
