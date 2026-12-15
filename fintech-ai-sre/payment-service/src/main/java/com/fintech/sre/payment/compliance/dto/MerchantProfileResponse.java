package com.fintech.sre.payment.compliance.dto;

import com.fintech.sre.payment.compliance.domain.MerchantProfile;
import com.fintech.sre.payment.compliance.domain.RiskTier;

import java.time.Instant;
import java.util.UUID;

public record MerchantProfileResponse(
        UUID id,
        String merchantCode,
        String name,
        RiskTier riskTier,
        long dailyLimitMinor,
        int maxVelocityPerMinute,
        String settlementSla,
        Instant createdAt
) {
    public static MerchantProfileResponse from(MerchantProfile profile) {
        return new MerchantProfileResponse(
                profile.getId(),
                profile.getMerchantCode(),
                profile.getName(),
                profile.getRiskTier(),
                profile.getDailyLimitMinor(),
                profile.getMaxVelocityPerMinute(),
                profile.getSettlementSla(),
                profile.getCreatedAt()
        );
    }
}
