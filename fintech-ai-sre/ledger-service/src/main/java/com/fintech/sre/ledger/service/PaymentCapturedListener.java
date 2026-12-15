package com.fintech.sre.ledger.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;

import java.util.UUID;

/**
 * Consumes payment.captured events from payment-gateway and creates
 * balanced customer-to-merchant-escrow journal entries.
 */
@Component
@RequiredArgsConstructor
@Slf4j
public class PaymentCapturedListener {

    private final LedgerService ledgerService;
    private final ObjectMapper objectMapper;

    @KafkaListener(topics = "payment.captured", groupId = "${spring.kafka.consumer.group-id:ledger-service-group}")
    public void onPaymentCaptured(String rawPayload) {
        try {
            JsonNode node = objectMapper.readTree(rawPayload);
            UUID paymentId = UUID.fromString(node.get("paymentId").asText());
            String merchantId = node.get("merchantId").asText();
            long amountMinor = node.get("amountMinor").asLong();
            String currency = node.get("currency").asText();
            String correlationId = node.hasNonNull("correlationId") ? node.get("correlationId").asText() : null;

            ledgerService.recordCapturedPayment(paymentId, merchantId, amountMinor, currency, correlationId);
        } catch (Exception ex) {
            log.error("Failed to process payment.captured payload={}: {}", rawPayload, ex.getMessage(), ex);
            throw new IllegalStateException("Invalid payment.captured event", ex);
        }
    }
}
