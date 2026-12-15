package com.fintech.sre.payment.dto;

import jakarta.validation.constraints.Positive;

public record RefundPaymentRequest(
        @Positive(message = "amountMinor must be positive when specified")
        Long amountMinor
) {
}
