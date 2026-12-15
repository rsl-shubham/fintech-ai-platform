package com.fintech.sre.ledger.controller;

import com.fintech.sre.ledger.dto.RunSettlementBatchRequest;
import com.fintech.sre.ledger.dto.SettlementBatchResponse;
import com.fintech.sre.ledger.dto.SettlementReconciliationResponse;
import com.fintech.sre.ledger.service.SettlementService;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.UUID;

@RestController
@RequestMapping("/api/v1/settlements")
@RequiredArgsConstructor
public class SettlementController {

    private final SettlementService settlementService;

    @PostMapping("/run")
    public ResponseEntity<SettlementBatchResponse> runBatch(
            @RequestHeader(value = "X-Correlation-Id", required = false) String correlationId,
            @Valid @RequestBody RunSettlementBatchRequest request
    ) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(settlementService.runBatch(request, correlationId));
    }

    @GetMapping("/{id}/reconcile")
    public ResponseEntity<SettlementReconciliationResponse> reconcileBatch(@PathVariable UUID id) {
        return ResponseEntity.ok(settlementService.reconcileBatch(id));
    }
}
