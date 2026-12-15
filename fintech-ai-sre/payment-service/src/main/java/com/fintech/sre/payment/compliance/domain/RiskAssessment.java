package com.fintech.sre.payment.compliance.domain;

import jakarta.persistence.*;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

import java.time.Instant;
import java.util.UUID;

@Entity
@Table(name = "risk_assessments", schema = "compliance")
@Getter
@Setter
@NoArgsConstructor
public class RiskAssessment {

    @Id
    private UUID id;

    @Column(name = "payment_id", nullable = false)
    private UUID paymentId;

    @Column(name = "merchant_code", nullable = false, length = 64)
    private String merchantCode;

    @Column(name = "amount_minor", nullable = false)
    private long amountMinor;

    @Column(nullable = false, length = 3)
    private String currency;

    @Column(name = "velocity_count", nullable = false)
    private int velocityCount;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false, length = 16)
    private RiskDecision decision;

    @Column(nullable = false, length = 255)
    private String reason;

    @Column(name = "correlation_id", length = 64)
    private String correlationId;

    @Column(name = "created_at", nullable = false, updatable = false)
    private Instant createdAt;
}
