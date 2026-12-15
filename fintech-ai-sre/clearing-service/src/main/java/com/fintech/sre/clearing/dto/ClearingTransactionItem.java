package com.fintech.sre.clearing.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;

import java.math.BigDecimal;

public record ClearingTransactionItem(
        @NotBlank(message = "endToEndId is required")
        String endToEndId,

        @NotNull(message = "amount is required")
        @Positive(message = "amount must be positive")
        BigDecimal amount,

        @NotBlank(message = "creditorIban is required")
        String creditorIban
) {
}
