package com.fintech.sre.ledger.repository;

import com.fintech.sre.ledger.domain.SettlementBatch;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.UUID;

public interface SettlementBatchRepository extends JpaRepository<SettlementBatch, UUID> {
}
