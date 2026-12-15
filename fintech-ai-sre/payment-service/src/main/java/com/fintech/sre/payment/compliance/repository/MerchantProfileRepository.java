package com.fintech.sre.payment.compliance.repository;

import com.fintech.sre.payment.compliance.domain.MerchantProfile;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.Optional;
import java.util.UUID;

public interface MerchantProfileRepository extends JpaRepository<MerchantProfile, UUID> {

    Optional<MerchantProfile> findByMerchantCode(String merchantCode);
}
