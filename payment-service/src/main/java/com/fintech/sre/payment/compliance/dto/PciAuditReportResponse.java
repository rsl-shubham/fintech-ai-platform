package com.fintech.sre.payment.compliance.dto;

import com.fintech.sre.payment.compliance.domain.PciAuditScan;

import java.time.Instant;
import java.util.List;
import java.util.UUID;

public record PciAuditReportResponse(
        String overallStatus,
        long totalScans,
        long violationScans,
        List<AuditScanItem> recentScans,
        Instant generatedAt
) {
    public record AuditScanItem(
            UUID id,
            String scannedTarget,
            int findingsCount,
            String status,
            String details,
            Instant createdAt
    ) {
        public static AuditScanItem from(PciAuditScan scan) {
            return new AuditScanItem(
                    scan.getId(),
                    scan.getScannedTarget(),
                    scan.getFindingsCount(),
                    scan.getStatus(),
                    scan.getDetails(),
                    scan.getCreatedAt()
            );
        }
    }
}
