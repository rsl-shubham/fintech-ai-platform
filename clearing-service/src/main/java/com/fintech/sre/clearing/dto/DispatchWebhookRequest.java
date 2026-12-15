package com.fintech.sre.clearing.dto;

import jakarta.validation.constraints.NotBlank;

public record DispatchWebhookRequest(
        @NotBlank(message = "targetUrl is required")
        String targetUrl,

        @NotBlank(message = "eventType is required")
        String eventType,

        @NotBlank(message = "payload is required")
        String payload
) {
}
