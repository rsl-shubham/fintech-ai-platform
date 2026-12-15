package com.fintech.sre.clearing.dto;

import com.fintech.sre.clearing.domain.WebhookDelivery;

import java.time.Instant;
import java.util.UUID;

public record WebhookDeliveryResponse(
        UUID id,
        String targetUrl,
        String eventType,
        String status,
        String correlationId,
        Instant createdAt
) {
    public static WebhookDeliveryResponse from(WebhookDelivery delivery) {
        return new WebhookDeliveryResponse(
                delivery.getId(),
                delivery.getTargetUrl(),
                delivery.getEventType(),
                delivery.getStatus(),
                delivery.getCorrelationId(),
                delivery.getCreatedAt()
        );
    }
}
