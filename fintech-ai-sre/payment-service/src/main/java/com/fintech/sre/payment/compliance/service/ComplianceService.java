package com.fintech.sre.payment.compliance.service;

import com.fintech.sre.payment.compliance.domain.MerchantProfile;
import com.fintech.sre.payment.compliance.domain.PciAuditScan;
import com.fintech.sre.payment.compliance.domain.RiskAssessment;
import com.fintech.sre.payment.compliance.domain.RiskDecision;
import com.fintech.sre.payment.compliance.domain.RiskTier;
import com.fintech.sre.payment.compliance.dto.MerchantProfileRequest;
import com.fintech.sre.payment.compliance.dto.MerchantProfileResponse;
import com.fintech.sre.payment.compliance.dto.PciAuditReportResponse;
import com.fintech.sre.payment.compliance.dto.PciScanRequest;
import com.fintech.sre.payment.compliance.dto.PciScanResponse;
import com.fintech.sre.payment.compliance.dto.RiskScreenRequest;
import com.fintech.sre.payment.compliance.dto.RiskScreenResponse;
import com.fintech.sre.payment.compliance.repository.MerchantProfileRepository;
import com.fintech.sre.payment.compliance.repository.PciAuditScanRepository;
import com.fintech.sre.payment.compliance.repository.RiskAssessmentRepository;
import com.fintech.sre.payment.compliance.service.PciScanner.ScanResult;
import io.micrometer.core.instrument.MeterRegistry;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.UUID;

@Service
@RequiredArgsConstructor
@Slf4j
public class ComplianceService {

    private final MerchantProfileRepository merchantRepository;
    private final RiskAssessmentRepository assessmentRepository;
    private final PciAuditScanRepository pciScanRepository;
    private final PciScanner pciScanner;
    private final MeterRegistry meterRegistry;

    public static class MerchantNotFoundException extends RuntimeException {
        public MerchantNotFoundException(String message) {
            super(message);
        }
    }

    @Transactional
    public MerchantProfileResponse upsertMerchant(MerchantProfileRequest request) {
        Instant now = Instant.now();
        MerchantProfile profile = merchantRepository.findByMerchantCode(request.merchantCode())
                .orElseGet(() -> {
                    MerchantProfile m = new MerchantProfile();
                    m.setId(UUID.randomUUID());
                    m.setMerchantCode(request.merchantCode());
                    m.setCreatedAt(now);
                    return m;
                });

        profile.setName(request.name());
        profile.setRiskTier(request.riskTier());
        profile.setDailyLimitMinor(request.dailyLimitMinor());
        profile.setMaxVelocityPerMinute(request.maxVelocityPerMinute());
        profile.setSettlementSla(request.settlementSla());
        profile.setUpdatedAt(now);

        return MerchantProfileResponse.from(merchantRepository.save(profile));
    }

    @Transactional(readOnly = true)
    public MerchantProfileResponse getMerchant(String merchantCode) {
        MerchantProfile profile = merchantRepository.findByMerchantCode(merchantCode)
                .orElseThrow(() -> new MerchantNotFoundException("Merchant not found: " + merchantCode));
        return MerchantProfileResponse.from(profile);
    }

    @Transactional
    public RiskScreenResponse screenPayment(RiskScreenRequest request, String correlationId) {
        Instant now = Instant.now();
        MerchantProfile merchant = merchantRepository.findByMerchantCode(request.merchantCode())
                .orElseGet(() -> createDefaultMerchant(request.merchantCode(), now));

        int recentCount = assessmentRepository.countByMerchantCodeAndCreatedAtAfter(
                request.merchantCode(), now.minus(60, ChronoUnit.SECONDS)) + 1;

        ScanResult tokenScan = pciScanner.scanAndRedact(request.cardToken());
        ScanResult payloadScan = pciScanner.scanAndRedact(request.samplePayload());
        int totalPanFindings = tokenScan.findingsCount() + payloadScan.findingsCount();

        RiskDecision decision;
        String reason;

        if (totalPanFindings > 0) {
            decision = RiskDecision.BLOCK;
            reason = "PCI_DSS_UNMASKED_PAN: Detected " + totalPanFindings + " unmasked PAN(s)";
            recordPciScanEntity("risk-screen:" + request.merchantCode(), totalPanFindings,
                    "VIOLATION", payloadScan.redactedText(), now);
            meterRegistry.counter("fintech.compliance.pci.violations.total").increment();
        } else if (request.amountMinor() > merchant.getDailyLimitMinor()) {
            decision = RiskDecision.BLOCK;
            reason = "DAILY_LIMIT_EXCEEDED: amountMinor=" + request.amountMinor()
                    + " > limit=" + merchant.getDailyLimitMinor();
        } else if (recentCount > merchant.getMaxVelocityPerMinute()) {
            decision = RiskDecision.BLOCK;
            reason = "VELOCITY_LIMIT_EXCEEDED: " + recentCount
                    + " tx/min > max " + merchant.getMaxVelocityPerMinute();
        } else if (merchant.getRiskTier() == RiskTier.HIGH) {
            decision = RiskDecision.REVIEW;
            reason = "HIGH_RISK_MERCHANT_MANUAL_REVIEW";
        } else {
            decision = RiskDecision.APPROVE;
            reason = "PASSED_VELOCITY_LIMIT_AND_PCI_CHECKS";
        }

        RiskAssessment assessment = new RiskAssessment();
        assessment.setId(UUID.randomUUID());
        assessment.setPaymentId(request.paymentId());
        assessment.setMerchantCode(request.merchantCode());
        assessment.setAmountMinor(request.amountMinor());
        assessment.setCurrency(request.currency());
        assessment.setVelocityCount(recentCount);
        assessment.setDecision(decision);
        assessment.setReason(reason);
        assessment.setCorrelationId(correlationId);
        assessment.setCreatedAt(now);

        RiskAssessment saved = assessmentRepository.save(assessment);
        meterRegistry.counter("fintech.compliance.risk.decisions.total", "decision", decision.name()).increment();
        log.info("Risk screened paymentId={} merchant={} decision={} velocity={} reason={} correlationId={}",
                saved.getPaymentId(), saved.getMerchantCode(), saved.getDecision(),
                saved.getVelocityCount(), saved.getReason(), correlationId);

        return RiskScreenResponse.from(saved);
    }

    @Transactional
    public PciScanResponse runPciScan(PciScanRequest request) {
        Instant now = Instant.now();
        ScanResult result = pciScanner.scanAndRedact(request.content());
        String status = result.findingsCount() > 0 ? "VIOLATION" : "PASS";
        PciAuditScan scan = recordPciScanEntity(request.source(), result.findingsCount(),
                status, result.redactedText(), now);

        if (result.findingsCount() > 0) {
            meterRegistry.counter("fintech.compliance.pci.violations.total").increment(result.findingsCount());
            log.error("PCI-DSS violation detected in source={} findings={}", request.source(), result.findingsCount());
        } else {
            meterRegistry.counter("fintech.compliance.pci.passes.total").increment();
        }

        return new PciScanResponse(
                scan.getId(),
                scan.getScannedTarget(),
                scan.getStatus(),
                scan.getFindingsCount(),
                result.redactedText(),
                scan.getCreatedAt()
        );
    }

    @Transactional(readOnly = true)
    public PciAuditReportResponse getPciAuditReport() {
        long total = pciScanRepository.count();
        long violations = pciScanRepository.countByStatus("VIOLATION");
        List<PciAuditReportResponse.AuditScanItem> recent = pciScanRepository.findTop20ByOrderByCreatedAtDesc()
                .stream()
                .map(PciAuditReportResponse.AuditScanItem::from)
                .toList();

        return new PciAuditReportResponse(
                violations > 0 ? "VIOLATIONS_DETECTED" : "COMPLIANT",
                total,
                violations,
                recent,
                Instant.now()
        );
    }

    private PciAuditScan recordPciScanEntity(String target, int findingsCount, String status, String details, Instant now) {
        PciAuditScan scan = new PciAuditScan();
        scan.setId(UUID.randomUUID());
        scan.setScannedTarget(target);
        scan.setFindingsCount(findingsCount);
        scan.setStatus(status);
        scan.setDetails(details);
        scan.setCreatedAt(now);
        return pciScanRepository.save(scan);
    }

    private MerchantProfile createDefaultMerchant(String merchantCode, Instant now) {
        MerchantProfile merchant = new MerchantProfile();
        merchant.setId(UUID.randomUUID());
        merchant.setMerchantCode(merchantCode);
        merchant.setName("Auto-Registered " + merchantCode);
        merchant.setRiskTier(RiskTier.MEDIUM);
        merchant.setDailyLimitMinor(10_000_000L);
        merchant.setMaxVelocityPerMinute(20);
        merchant.setSettlementSla("Tp+1");
        merchant.setCreatedAt(now);
        merchant.setUpdatedAt(now);
        return merchantRepository.save(merchant);
    }
}
