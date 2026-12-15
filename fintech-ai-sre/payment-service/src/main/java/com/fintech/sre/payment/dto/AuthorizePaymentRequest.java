package com.fintech.sre.payment.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Positive;

public record AuthorizePaymentRequest(
        @NotBlank(message = "merchantId is required")
        String merchantId,

        @Positive(message = "amountMinor must be positive")
        long amountMinor,

        @NotBlank(message = "currency is required")
        @Pattern(regexp = "^[A-Z]{3}$", message = "currency must be a 3-letter ISO code")
        String currency,

        @NotBlank(message = "cardToken is required")
        String cardToken
) {
}
