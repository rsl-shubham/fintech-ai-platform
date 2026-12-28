package com.fintech.sre.clearing.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fintech.sre.clearing.client.LedgerReconciliationClient;
import com.fintech.sre.clearing.client.LedgerReconciliationClient.SettlementReconciliationSummary;
import com.fintech.sre.clearing.domain.ClearingBatch;
import com.fintech.sre.clearing.domain.ClearingBatchStatus;
import com.fintech.sre.clearing.domain.DlqRecord;
import com.fintech.sre.clearing.domain.DlqStatus;
import com.fintech.sre.clearing.domain.WebhookDelivery;
import com.fintech.sre.clearing.dto.ClearingBatchResponse;
import com.fintech.sre.clearing.dto.ClearingTransactionItem;
import com.fintech.sre.clearing.dto.DispatchWebhookRequest;
import com.fintech.sre.clearing.dto.DlqRecordResponse;
import com.fintech.sre.clearing.dto.SubmitIso20022Request;
import com.fintech.sre.clearing.dto.WebhookDeliveryResponse;
import com.fintech.sre.clearing.repository.ClearingBatchRepository;
import com.fintech.sre.clearing.repository.DlqRecordRepository;
import com.fintech.sre.clearing.repository.WebhookDeliveryRepository;
import io.micrometer.core.instrument.MeterRegistry;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import java.util.regex.Pattern;

/**
 * Formats ISO 20022 pacs.008 clearing batches, detects AM17/RR05 rejections,
 * records webhook dispatches, and manages Kafka clearing.dlq inspection.
 */
@Service
@RequiredArgsConstructor
@Slf4j
public class ClearingService {

    public static final String TOPIC_CLEARING_DLQ = "clearing.dlq";
    private static final Pattern IBAN_PATTERN = Pattern.compile("^[A-Z]{2}\\d{2}[A-Z0-9]{11,30}$");

    private final ClearingBatchRepository batchRepository;
    private final DlqRecordRepository dlqRecordRepository;
    private final WebhookDeliveryRepository webhookRepository;
    private final Iso20022XmlBuilder xmlBuilder;
    private final LedgerReconciliationClient ledgerReconciliationClient;
    private final KafkaTemplate<String, String> kafkaTemplate;
    private final ObjectMapper objectMapper;
    private final MeterRegistry meterRegistry;

    public static class BatchNotFoundException extends RuntimeException {
        public BatchNotFoundException(String message) {
            super(message);
        }
    }

    public static class DuplicateMsgIdException extends RuntimeException {
        public DuplicateMsgIdException(String message) {
            super(message);
        }
    }

    @Transactional
    public ClearingBatchResponse submitIso20022(SubmitIso20022Request request, String correlationId) {
        String msgId = (request.msgId() != null && !request.msgId().isBlank())
                ? request.msgId()
                : "PACS008-" + UUID.randomUUID().toString().substring(0, 12);

        if (batchRepository.findByMsgId(msgId).isPresent()) {
            throw new DuplicateMsgIdException("Clearing batch already exists for msgId=" + msgId);
        }

        Instant now = Instant.now();
        String xml = xmlBuilder.buildPacs008(msgId, request, now);
        String rejectionCode = validatePacs008(request);

        ClearingBatch batch = new ClearingBatch();
        batch.setId(UUID.randomUUID());
        batch.setMsgId(msgId);
        batch.setMessageType(rejectionCode == null ? "pacs.008" : "pacs.002");
        batch.setMerchantId(request.merchantId());
        batch.setTxCount(request.transactions().size());
        batch.setCurrency(request.currency());
        batch.setControlSum(request.declaredControlSum().setScale(4, RoundingMode.HALF_UP));
        batch.setDebtorIban(request.debtorIban());
        batch.setPayloadXml(xml);
        batch.setStatus(rejectionCode == null ? ClearingBatchStatus.ACCEPTED : ClearingBatchStatus.REJECTED);
        batch.setRejectionCode(rejectionCode);
        batch.setCorrelationId(correlationId);
        batch.setCreatedAt(now);
        batch.setUpdatedAt(now);

        ClearingBatch saved = batchRepository.save(batch);
        if (rejectionCode != null) {
            meterRegistry.counter("fintech.clearing.rejections.total", "code", rejectionCode).increment();
            log.warn("ISO 20022 pacs.002 rejection msgId={} code={} merchant={} correlationId={}",
                    msgId, rejectionCode, request.merchantId(), correlationId);
        } else {
            meterRegistry.counter("fintech.clearing.batches.accepted.total", "currency", request.currency()).increment();
            log.info("Accepted ISO 20022 pacs.008 batch msgId={} txCount={} controlSum={} correlationId={}",
                    msgId, saved.getTxCount(), saved.getControlSum(), correlationId);
        }
        return ClearingBatchResponse.from(saved);
    }

    @Transactional(readOnly = true)
    public ClearingBatchResponse getBatch(UUID id) {
        ClearingBatch batch = batchRepository.findById(id)
                .orElseThrow(() -> new BatchNotFoundException("Clearing batch not found: " + id));
        return ClearingBatchResponse.from(batch);
    }

    @Transactional
    public WebhookDeliveryResponse dispatchWebhook(DispatchWebhookRequest request, String correlationId) {
        WebhookDelivery delivery = new WebhookDelivery();
        delivery.setId(UUID.randomUUID());
        delivery.setTargetUrl(request.targetUrl());
        delivery.setEventType(request.eventType());
        delivery.setPayload(request.payload());
        delivery.setStatus("DISPATCHED");
        delivery.setCorrelationId(correlationId);
        delivery.setCreatedAt(Instant.now());

        WebhookDelivery saved = webhookRepository.save(delivery);
        meterRegistry.counter("fintech.clearing.webhooks.dispatched.total", "eventType", request.eventType()).increment();
        log.info("Dispatched clearing webhook id={} eventType={} target={} correlationId={}",
                saved.getId(), saved.getEventType(), saved.getTargetUrl(), correlationId);
        return WebhookDeliveryResponse.from(saved);
    }

    @Transactional(readOnly = true)
    public List<DlqRecordResponse> listDlqMessages() {
        return dlqRecordRepository.findTop100ByOrderByCreatedAtDesc()
                .stream()
                .map(DlqRecordResponse::from)
                .toList();
    }

    @Transactional
    public void processOutboundEvent(String messageKey, String rawPayload) {
        try {
            JsonNode node = objectMapper.readTree(rawPayload);
            if (!node.hasNonNull("batchId") || !node.hasNonNull("merchantId")
                    || !node.hasNonNull("currency") || !node.hasNonNull("netPayoutMinor")) {
                routeToDlq(messageKey, rawPayload, "Missing mandatory clearing.outbound fields");
                return;
            }
            long netPayoutMinor = node.get("netPayoutMinor").asLong();
            if (netPayoutMinor <= 0) {
                routeToDlq(messageKey, rawPayload, "Invalid non-positive netPayoutMinor=" + netPayoutMinor);
                return;
            }

            String batchId = node.get("batchId").asText();
            String merchantId = node.get("merchantId").asText();
            String currency = node.get("currency").asText();
            String correlationId = node.hasNonNull("correlationId") ? node.get("correlationId").asText() : null;

            UUID batchUuid = UUID.fromString(batchId);
            SettlementReconciliationSummary reconciliation = ledgerReconciliationClient.reconcileSettlementBatch(
                    batchUuid, correlationId);
            if (reconciliation == null || !reconciliation.payoutMathValid() || !reconciliation.ledgerBalanced()) {
                routeToDlq(messageKey, rawPayload, "Settlement batch failed ledger reconciliation: " + batchId);
                return;
            }
            log.info("Reconciled settlement batch={} status={} netPayoutMinor={} via ledger-service API correlationId={}",
                    batchId, reconciliation.status(), reconciliation.netPayoutMinor(), correlationId);

            BigDecimal amount = BigDecimal.valueOf(netPayoutMinor, 2);
            SubmitIso20022Request isoRequest = new SubmitIso20022Request(
                    "PACS008-" + batchId.substring(0, 8),
                    merchantId,
                    currency,
                    "Fintech Clearing Escrow",
                    "DE89370400440532013000",
                    amount,
                    List.of(new ClearingTransactionItem("E2E-" + batchId, amount, "GB29NWBK60161331926819"))
            );
            submitIso20022(isoRequest, correlationId);
        } catch (Exception ex) {
            routeToDlq(messageKey, rawPayload, "Malformed clearing.outbound payload: " + ex.getMessage());
        }
    }

    @Transactional
    public void recordDlqMessage(int partition, long offset, String key, String rawPayload, String errorReason) {
        DlqRecord record = new DlqRecord();
        record.setId(UUID.randomUUID());
        record.setTopic(TOPIC_CLEARING_DLQ);
        record.setKafkaPartition(partition);
        record.setKafkaOffset(offset);
        record.setMessageKey(key);
        record.setRawPayload(rawPayload);
        record.setErrorReason(truncate(errorReason, 500));
        record.setStatus(DlqStatus.PENDING_REVIEW);
        record.setCreatedAt(Instant.now());
        dlqRecordRepository.save(record);

        meterRegistry.counter("fintech.clearing.dlq.recorded.total").increment();
        log.warn("Recorded clearing.dlq message partition={} offset={} key={} reason={}",
                partition, offset, key, record.getErrorReason());
    }

    private void routeToDlq(String messageKey, String rawPayload, String reason) {
        meterRegistry.counter("fintech.clearing.dlq.routed.total").increment();
        log.error("Routing poison message to {} key={} reason={}", TOPIC_CLEARING_DLQ, messageKey, reason);
        kafkaTemplate.send(TOPIC_CLEARING_DLQ, messageKey, rawPayload);
    }

    private String validatePacs008(SubmitIso20022Request request) {
        BigDecimal actualSum = request.transactions().stream()
                .map(ClearingTransactionItem::amount)
                .reduce(BigDecimal.ZERO, BigDecimal::add);

        if (request.declaredControlSum().compareTo(actualSum) != 0) {
            return "AM17";
        }
        if (request.debtorName() == null || request.debtorName().isBlank()
                || request.debtorIban() == null || !IBAN_PATTERN.matcher(request.debtorIban()).matches()) {
            return "RR05";
        }
        return null;
    }

    private String truncate(String value, int maxLen) {
        if (value == null) {
            return "Unknown error";
        }
        return value.length() <= maxLen ? value : value.substring(0, maxLen);
    }
}
