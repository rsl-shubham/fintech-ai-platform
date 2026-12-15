package com.fintech.sre.clearing.dto;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Positive;

import java.math.BigDecimal;
import java.util.List;

public record SubmitIso20022Request(
        String msgId,

        @NotBlank(message = "merchantId is required")
        String merchantId,

        @NotBlank(message = "currency is required")
        @Pattern(regexp = "^[A-Z]{3}$", message = "currency must be a 3-letter ISO code")
        String currency,

        String debtorName,

        String debtorIban,

        @NotNull(message = "declaredControlSum is required")
        @Positive(message = "declaredControlSum must be positive")
        BigDecimal declaredControlSum,

        @NotEmpty(message = "transactions cannot be empty")
        @Valid
        List<ClearingTransactionItem> transactions
) {
}
