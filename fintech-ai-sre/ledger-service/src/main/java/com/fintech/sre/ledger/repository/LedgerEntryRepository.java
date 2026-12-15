package com.fintech.sre.ledger.repository;

import com.fintech.sre.ledger.domain.EntryType;
import com.fintech.sre.ledger.domain.LedgerEntry;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.UUID;

public interface LedgerEntryRepository extends JpaRepository<LedgerEntry, UUID> {

    boolean existsByTransactionId(UUID transactionId);

    List<LedgerEntry> findByTransactionIdOrderByCreatedAtAsc(UUID transactionId);

    @Query("SELECT COALESCE(SUM(e.amountMinor), 0) FROM LedgerEntry e WHERE e.entryType = :entryType")
    long sumAmountByEntryType(@Param("entryType") EntryType entryType);

    @Query("SELECT COALESCE(SUM(e.amountMinor), 0) FROM LedgerEntry e WHERE e.transactionId = :txId AND e.entryType = :entryType")
    long sumAmountByTransactionIdAndEntryType(@Param("txId") UUID transactionId, @Param("entryType") EntryType entryType);
}
