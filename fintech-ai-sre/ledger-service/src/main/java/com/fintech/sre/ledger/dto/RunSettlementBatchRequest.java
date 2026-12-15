package com.fintech.sre.ledger.dto;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Positive;

public record RunSettlementBatchRequest(
        @NotBlank(message = "merchantId is required")
        String merchantId,

        @NotBlank(message = "currency is required")
        @Pattern(regexp = "^[A-Z]{3}$", message = "currency must be a 3-letter ISO code")
        String currency,

        @NotBlank(message = "settlementWindow is required")
        @Pattern(regexp = "^Tp\\+[01]$", message = "settlementWindow must be Tp+0 or Tp+1")
        String settlementWindow,

        @Positive(message = "grossAmountMinor must be positive")
        long grossAmountMinor,

        @Min(value = 0, message = "feeBps cannot be negative")
        @Max(value = 1000, message = "feeBps cannot exceed 1000 (10%)")
        Integer feeBps
) {
}
