package com.fintech.sre.clearing.repository;

import com.fintech.sre.clearing.domain.ClearingBatch;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.Optional;
import java.util.UUID;

public interface ClearingBatchRepository extends JpaRepository<ClearingBatch, UUID> {

    Optional<ClearingBatch> findByMsgId(String msgId);
}
