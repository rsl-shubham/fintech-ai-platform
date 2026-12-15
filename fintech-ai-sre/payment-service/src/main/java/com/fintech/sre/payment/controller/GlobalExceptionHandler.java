package com.fintech.sre.payment.controller;

import com.fintech.sre.payment.compliance.service.ComplianceService.MerchantNotFoundException;
import com.fintech.sre.payment.service.PaymentExceptions.DownstreamServiceException;
import com.fintech.sre.payment.service.PaymentExceptions.IdempotencyConflictException;
import com.fintech.sre.payment.service.PaymentExceptions.InvalidPaymentStateException;
import com.fintech.sre.payment.service.PaymentExceptions.PaymentNotFoundException;
import com.fintech.sre.payment.service.PaymentExceptions.RawPanRejectedException;
import jakarta.validation.ConstraintViolationException;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.MissingRequestHeaderException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

import java.time.Instant;
import java.util.Map;

@RestControllerAdvice
public class GlobalExceptionHandler {

    @ExceptionHandler(PaymentNotFoundException.class)
    public ResponseEntity<Map<String, Object>> handleNotFound(PaymentNotFoundException ex) {
        return buildError(HttpStatus.NOT_FOUND, "PAYMENT_NOT_FOUND", ex.getMessage());
    }

    @ExceptionHandler(MerchantNotFoundException.class)
    public ResponseEntity<Map<String, Object>> handleMerchantNotFound(MerchantNotFoundException ex) {
        return buildError(HttpStatus.NOT_FOUND, "MERCHANT_NOT_FOUND", ex.getMessage());
    }

    @ExceptionHandler(IdempotencyConflictException.class)
    public ResponseEntity<Map<String, Object>> handleIdempotencyConflict(IdempotencyConflictException ex) {
        return buildError(HttpStatus.CONFLICT, "IDEMPOTENCY_CONFLICT", ex.getMessage());
    }

    @ExceptionHandler(InvalidPaymentStateException.class)
    public ResponseEntity<Map<String, Object>> handleInvalidState(InvalidPaymentStateException ex) {
        return buildError(HttpStatus.CONFLICT, "INVALID_PAYMENT_STATE", ex.getMessage());
    }

    @ExceptionHandler(RawPanRejectedException.class)
    public ResponseEntity<Map<String, Object>> handleRawPan(RawPanRejectedException ex) {
        return buildError(HttpStatus.BAD_REQUEST, "PCI_RAW_PAN_REJECTED", ex.getMessage());
    }

    @ExceptionHandler(DownstreamServiceException.class)
    public ResponseEntity<Map<String, Object>> handleDownstream(DownstreamServiceException ex) {
        return buildError(HttpStatus.SERVICE_UNAVAILABLE, "DOWNSTREAM_UNAVAILABLE", ex.getMessage());
    }

    @ExceptionHandler({
            MethodArgumentNotValidException.class,
            MissingRequestHeaderException.class,
            ConstraintViolationException.class
    })
    public ResponseEntity<Map<String, Object>> handleValidation(Exception ex) {
        return buildError(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", ex.getMessage());
    }

    private ResponseEntity<Map<String, Object>> buildError(HttpStatus status, String error, String message) {
        return ResponseEntity.status(status).body(Map.of(
                "timestamp", Instant.now().toString(),
                "status", status.value(),
                "error", error,
                "message", message
        ));
    }
}
