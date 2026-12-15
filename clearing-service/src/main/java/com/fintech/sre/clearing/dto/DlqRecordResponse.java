package com.fintech.sre.clearing.dto;

import com.fintech.sre.clearing.domain.DlqRecord;
import com.fintech.sre.clearing.domain.DlqStatus;

import java.time.Instant;
import java.util.UUID;

public record DlqRecordResponse(
        UUID id,
        String topic,
        int kafkaPartition,
        long kafkaOffset,
        String messageKey,
        String rawPayload,
        String errorReason,
        DlqStatus status,
        Instant createdAt
) {
    public static DlqRecordResponse from(DlqRecord record) {
        return new DlqRecordResponse(
                record.getId(),
                record.getTopic(),
                record.getKafkaPartition(),
                record.getKafkaOffset(),
                record.getMessageKey(),
                record.getRawPayload(),
                record.getErrorReason(),
                record.getStatus(),
                record.getCreatedAt()
        );
    }
}
