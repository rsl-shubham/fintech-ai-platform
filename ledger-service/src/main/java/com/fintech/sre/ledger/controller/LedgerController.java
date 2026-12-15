package com.fintech.sre.ledger.controller;

import com.fintech.sre.ledger.dto.JournalEntryRequest;
import com.fintech.sre.ledger.dto.JournalEntryResponse;
import com.fintech.sre.ledger.dto.ReconciliationResponse;
import com.fintech.sre.ledger.service.LedgerService;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.UUID;

@RestController
@RequestMapping("/api/v1/ledger")
@RequiredArgsConstructor
public class LedgerController {

    private final LedgerService ledgerService;

    @PostMapping("/entries")
    public ResponseEntity<List<JournalEntryResponse>> postJournalEntries(
            @RequestHeader(value = "X-Correlation-Id", required = false) String correlationId,
            @Valid @RequestBody JournalEntryRequest request
    ) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(ledgerService.postJournalEntries(request, correlationId));
    }

    @GetMapping("/transactions/{transactionId}")
    public ResponseEntity<List<JournalEntryResponse>> getTransactionEntries(@PathVariable UUID transactionId) {
        return ResponseEntity.ok(ledgerService.getTransactionEntries(transactionId));
    }

    @GetMapping("/reconcile")
    public ResponseEntity<ReconciliationResponse> reconcileGlobal() {
        return ResponseEntity.ok(ledgerService.reconcileGlobal());
    }
}
