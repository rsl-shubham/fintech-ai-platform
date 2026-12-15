package com.fintech.sre.payment.compliance.controller;

import com.fintech.sre.payment.compliance.dto.MerchantProfileRequest;
import com.fintech.sre.payment.compliance.dto.MerchantProfileResponse;
import com.fintech.sre.payment.compliance.dto.PciAuditReportResponse;
import com.fintech.sre.payment.compliance.dto.PciScanRequest;
import com.fintech.sre.payment.compliance.dto.PciScanResponse;
import com.fintech.sre.payment.compliance.dto.RiskScreenRequest;
import com.fintech.sre.payment.compliance.dto.RiskScreenResponse;
import com.fintech.sre.payment.compliance.service.ComplianceService;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/v1")
@RequiredArgsConstructor
public class ComplianceController {

    private final ComplianceService complianceService;

    @PostMapping("/compliance/risk-screen")
    public ResponseEntity<RiskScreenResponse> screenPayment(
            @RequestHeader(value = "X-Correlation-Id", required = false) String correlationId,
            @Valid @RequestBody RiskScreenRequest request
    ) {
        return ResponseEntity.ok(complianceService.screenPayment(request, correlationId));
    }

    @PostMapping("/merchants")
    public ResponseEntity<MerchantProfileResponse> upsertMerchant(
            @Valid @RequestBody MerchantProfileRequest request
    ) {
        return ResponseEntity.status(HttpStatus.CREATED).body(complianceService.upsertMerchant(request));
    }

    @GetMapping("/merchants/{merchantCode}")
    public ResponseEntity<MerchantProfileResponse> getMerchant(@PathVariable String merchantCode) {
        return ResponseEntity.ok(complianceService.getMerchant(merchantCode));
    }

    @GetMapping("/compliance/pci-scan")
    public ResponseEntity<PciAuditReportResponse> getPciAuditReport() {
        return ResponseEntity.ok(complianceService.getPciAuditReport());
    }

    @PostMapping("/compliance/pci-scan")
    public ResponseEntity<PciScanResponse> runPciScan(@Valid @RequestBody PciScanRequest request) {
        return ResponseEntity.ok(complianceService.runPciScan(request));
    }
}
