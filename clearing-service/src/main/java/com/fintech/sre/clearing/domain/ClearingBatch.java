package com.fintech.sre.clearing.domain;

import jakarta.persistence.*;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

@Entity
@Table(name = "clearing_batches")
@Getter
@Setter
@NoArgsConstructor
public class ClearingBatch {

    @Id
    private UUID id;

    @Column(name = "msg_id", nullable = false, unique = true, length = 64)
    private String msgId;

    @Column(name = "message_type", nullable = false, length = 16)
    private String messageType;

    @Column(name = "merchant_id", nullable = false, length = 64)
    private String merchantId;

    @Column(name = "tx_count", nullable = false)
    private int txCount;

    @Column(nullable = false, length = 3)
    private String currency;

    @Column(name = "control_sum", nullable = false, precision = 19, scale = 4)
    private BigDecimal controlSum;

    @Column(name = "debtor_iban", length = 34)
    private String debtorIban;

    @Column(name = "payload_xml", nullable = false, columnDefinition = "TEXT")
    private String payloadXml;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false, length = 24)
    private ClearingBatchStatus status;

    @Column(name = "rejection_code", length = 16)
    private String rejectionCode;

    @Column(name = "correlation_id", length = 64)
    private String correlationId;

    @Column(name = "created_at", nullable = false, updatable = false)
    private Instant createdAt;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;
}
