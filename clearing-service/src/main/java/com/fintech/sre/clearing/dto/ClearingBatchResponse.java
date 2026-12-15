package com.fintech.sre.clearing.dto;

import com.fintech.sre.clearing.domain.ClearingBatch;
import com.fintech.sre.clearing.domain.ClearingBatchStatus;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

public record ClearingBatchResponse(
        UUID id,
        String msgId,
        String messageType,
        String merchantId,
        int txCount,
        String currency,
        BigDecimal controlSum,
        String debtorIban,
        ClearingBatchStatus status,
        String rejectionCode,
        String payloadXml,
        String correlationId,
        Instant createdAt
) {
    public static ClearingBatchResponse from(ClearingBatch batch) {
        return new ClearingBatchResponse(
                batch.getId(),
                batch.getMsgId(),
                batch.getMessageType(),
                batch.getMerchantId(),
                batch.getTxCount(),
                batch.getCurrency(),
                batch.getControlSum(),
                batch.getDebtorIban(),
                batch.getStatus(),
                batch.getRejectionCode(),
                batch.getPayloadXml(),
                batch.getCorrelationId(),
                batch.getCreatedAt()
        );
    }
}
