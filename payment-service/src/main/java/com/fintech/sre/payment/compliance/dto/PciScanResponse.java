package com.fintech.sre.payment.compliance.dto;

import java.time.Instant;
import java.util.UUID;

public record PciScanResponse(
        UUID scanId,
        String source,
        String status,
        int findingsCount,
        String redactedPreview,
        Instant scannedAt
) {
}
