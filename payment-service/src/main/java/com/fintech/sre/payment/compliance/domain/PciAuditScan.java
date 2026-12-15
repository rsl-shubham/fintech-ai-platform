package com.fintech.sre.payment.compliance.domain;

import jakarta.persistence.*;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

import java.time.Instant;
import java.util.UUID;

@Entity
@Table(name = "pci_audit_scans", schema = "compliance")
@Getter
@Setter
@NoArgsConstructor
public class PciAuditScan {

    @Id
    private UUID id;

    @Column(name = "scanned_target", nullable = false, length = 128)
    private String scannedTarget;

    @Column(name = "findings_count", nullable = false)
    private int findingsCount;

    @Column(nullable = false, length = 24)
    private String status;

    @Column(nullable = false, columnDefinition = "TEXT")
    private String details;

    @Column(name = "created_at", nullable = false, updatable = false)
    private Instant createdAt;
}
