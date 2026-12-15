package com.fintech.sre.ledger.dto;

import com.fintech.sre.ledger.domain.AccountType;
import com.fintech.sre.ledger.domain.EntryType;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;

public record JournalLineRequest(
        @NotBlank(message = "accountCode is required")
        String accountCode,

        @NotNull(message = "accountType is required")
        AccountType accountType,

        String merchantId,

        @NotNull(message = "entryType is required")
        EntryType entryType,

        @Positive(message = "amountMinor must be positive")
        long amountMinor
) {
}
