package com.fintech.sre.payment.compliance.dto;

import jakarta.validation.constraints.NotBlank;

public record PciScanRequest(
        @NotBlank(message = "source is required")
        String source,

        @NotBlank(message = "content is required")
        String content
) {
}
