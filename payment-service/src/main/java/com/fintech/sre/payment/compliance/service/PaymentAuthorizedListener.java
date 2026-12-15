package com.fintech.sre.payment.compliance.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fintech.sre.payment.compliance.dto.RiskScreenRequest;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;

import java.util.UUID;

@Component
@RequiredArgsConstructor
@Slf4j
public class PaymentAuthorizedListener {

    private final ComplianceService complianceService;
    private final ObjectMapper objectMapper;

    @KafkaListener(topics = "payment.authorized", groupId = "${spring.kafka.consumer.group-id:payment-compliance-group}")
    public void onPaymentAuthorized(String rawPayload) {
        try {
            JsonNode node = objectMapper.readTree(rawPayload);
            UUID paymentId = UUID.fromString(node.get("paymentId").asText());
            String merchantId = node.get("merchantId").asText();
            long amountMinor = node.get("amountMinor").asLong();
            String currency = node.get("currency").asText();
            String correlationId = node.hasNonNull("correlationId") ? node.get("correlationId").asText() : null;

            complianceService.screenPayment(
                    new RiskScreenRequest(paymentId, merchantId, amountMinor, currency, null, rawPayload),
                    correlationId
            );
        } catch (Exception ex) {
            log.error("Failed to process payment.authorized payload={}: {}", rawPayload, ex.getMessage(), ex);
            throw new IllegalStateException("Invalid payment.authorized event", ex);
        }
    }
}
