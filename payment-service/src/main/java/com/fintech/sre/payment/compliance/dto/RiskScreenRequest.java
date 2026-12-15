package com.fintech.sre.payment.compliance.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Positive;

import java.util.UUID;

public record RiskScreenRequest(
        @NotNull(message = "paymentId is required")
        UUID paymentId,

        @NotBlank(message = "merchantCode is required")
        String merchantCode,

        @Positive(message = "amountMinor must be positive")
        long amountMinor,

        @NotBlank(message = "currency is required")
        @Pattern(regexp = "^[A-Z]{3}$", message = "currency must be a 3-letter ISO code")
        String currency,

        String cardToken,
        String samplePayload
) {
}
