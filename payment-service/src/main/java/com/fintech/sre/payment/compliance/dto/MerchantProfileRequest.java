package com.fintech.sre.payment.compliance.dto;

import com.fintech.sre.payment.compliance.domain.RiskTier;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Positive;

public record MerchantProfileRequest(
        @NotBlank(message = "merchantCode is required")
        String merchantCode,

        @NotBlank(message = "name is required")
        String name,

        @NotNull(message = "riskTier is required")
        RiskTier riskTier,

        @Positive(message = "dailyLimitMinor must be positive")
        long dailyLimitMinor,

        @Positive(message = "maxVelocityPerMinute must be positive")
        int maxVelocityPerMinute,

        @NotBlank(message = "settlementSla is required")
        @Pattern(regexp = "^Tp\\+[01]$", message = "settlementSla must be Tp+0 or Tp+1")
        String settlementSla
) {
}
