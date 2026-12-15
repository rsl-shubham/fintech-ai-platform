package com.fintech.sre.ledger.dto;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

import java.util.List;
import java.util.UUID;

public record JournalEntryRequest(
        @NotNull(message = "transactionId is required")
        UUID transactionId,

        @NotBlank(message = "currency is required")
        @Pattern(regexp = "^[A-Z]{3}$", message = "currency must be a 3-letter ISO code")
        String currency,

        String description,

        @NotEmpty(message = "lines are required")
        @Size(min = 2, message = "at least two lines (debit and credit) are required")
        @Valid
        List<JournalLineRequest> lines
) {
}
