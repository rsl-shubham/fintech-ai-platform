package com.fintech.sre.payment.compliance.repository;

import com.fintech.sre.payment.compliance.domain.RiskAssessment;
import org.springframework.data.jpa.repository.JpaRepository;

import java.time.Instant;
import java.util.UUID;

public interface RiskAssessmentRepository extends JpaRepository<RiskAssessment, UUID> {

    int countByMerchantCodeAndCreatedAtAfter(String merchantCode, Instant after);
}
