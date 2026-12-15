package com.fintech.sre.clearing.domain;

import jakarta.persistence.*;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

import java.time.Instant;
import java.util.UUID;

@Entity
@Table(name = "dlq_records")
@Getter
@Setter
@NoArgsConstructor
public class DlqRecord {

    @Id
    private UUID id;

    @Column(nullable = false, length = 128)
    private String topic;

    @Column(name = "kafka_partition", nullable = false)
    private int kafkaPartition;

    @Column(name = "kafka_offset", nullable = false)
    private long kafkaOffset;

    @Column(name = "message_key", length = 128)
    private String messageKey;

    @Column(name = "raw_payload", nullable = false, columnDefinition = "TEXT")
    private String rawPayload;

    @Column(name = "error_reason", nullable = false, length = 512)
    private String errorReason;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false, length = 24)
    private DlqStatus status;

    @Column(name = "created_at", nullable = false, updatable = false)
    private Instant createdAt;
}
