package com.fintech.sre.payment.compliance.repository;

import com.fintech.sre.payment.compliance.domain.PciAuditScan;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;
import java.util.UUID;

public interface PciAuditScanRepository extends JpaRepository<PciAuditScan, UUID> {

    List<PciAuditScan> findTop20ByOrderByCreatedAtDesc();

    long countByStatus(String status);
}
