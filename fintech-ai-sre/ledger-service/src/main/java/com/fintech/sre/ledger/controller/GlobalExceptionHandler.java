package com.fintech.sre.ledger.controller;

import com.fintech.sre.ledger.service.LedgerExceptions.BatchNotFoundException;
import com.fintech.sre.ledger.service.LedgerExceptions.CurrencyMismatchException;
import com.fintech.sre.ledger.service.LedgerExceptions.DownstreamServiceException;
import com.fintech.sre.ledger.service.LedgerExceptions.DuplicateTransactionException;
import com.fintech.sre.ledger.service.LedgerExceptions.LedgerImbalanceException;
import com.fintech.sre.ledger.service.LedgerExceptions.MerchantNotEligibleException;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

import java.time.Instant;
import java.util.Map;

@RestControllerAdvice
public class GlobalExceptionHandler {

    @ExceptionHandler(LedgerImbalanceException.class)
    public ResponseEntity<Map<String, Object>> handleImbalance(LedgerImbalanceException ex) {
        return buildError(422, "LEDGER_IMBALANCE", ex.getMessage());
    }

    @ExceptionHandler(MerchantNotEligibleException.class)
    public ResponseEntity<Map<String, Object>> handleMerchantNotEligible(MerchantNotEligibleException ex) {
        return buildError(422, "MERCHANT_NOT_ELIGIBLE", ex.getMessage());
    }

    @ExceptionHandler(DownstreamServiceException.class)
    public ResponseEntity<Map<String, Object>> handleDownstream(DownstreamServiceException ex) {
        return buildError(HttpStatus.SERVICE_UNAVAILABLE.value(), "DOWNSTREAM_UNAVAILABLE", ex.getMessage());
    }

    @ExceptionHandler(DuplicateTransactionException.class)
    public ResponseEntity<Map<String, Object>> handleDuplicate(DuplicateTransactionException ex) {
        return buildError(HttpStatus.CONFLICT.value(), "DUPLICATE_TRANSACTION", ex.getMessage());
    }

    @ExceptionHandler(BatchNotFoundException.class)
    public ResponseEntity<Map<String, Object>> handleBatchNotFound(BatchNotFoundException ex) {
        return buildError(HttpStatus.NOT_FOUND.value(), "SETTLEMENT_BATCH_NOT_FOUND", ex.getMessage());
    }

    @ExceptionHandler({CurrencyMismatchException.class, MethodArgumentNotValidException.class})
    public ResponseEntity<Map<String, Object>> handleBadRequest(Exception ex) {
        return buildError(HttpStatus.BAD_REQUEST.value(), "VALIDATION_ERROR", ex.getMessage());
    }

    private ResponseEntity<Map<String, Object>> buildError(int status, String error, String message) {
        return ResponseEntity.status(status).body(Map.of(
                "timestamp", Instant.now().toString(),
                "status", status,
                "error", error,
                "message", message
        ));
    }
}
