package com.fintech.sre.ledger.dto;

import com.fintech.sre.ledger.domain.EntryType;
import com.fintech.sre.ledger.domain.LedgerEntry;

import java.time.Instant;
import java.util.UUID;

public record JournalEntryResponse(
        UUID id,
        UUID transactionId,
        String accountCode,
        EntryType entryType,
        long amountMinor,
        String currency,
        String description,
        String correlationId,
        Instant createdAt
) {
    public static JournalEntryResponse from(LedgerEntry entry) {
        return new JournalEntryResponse(
                entry.getId(),
                entry.getTransactionId(),
                entry.getAccount().getAccountCode(),
                entry.getEntryType(),
                entry.getAmountMinor(),
                entry.getCurrency(),
                entry.getDescription(),
                entry.getCorrelationId(),
                entry.getCreatedAt()
        );
    }
}
