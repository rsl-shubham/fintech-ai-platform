package com.fintech.sre.clearing.controller;

import com.fintech.sre.clearing.service.ClearingService.BatchNotFoundException;
import com.fintech.sre.clearing.service.ClearingService.DuplicateMsgIdException;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

import java.time.Instant;
import java.util.Map;

@RestControllerAdvice
public class GlobalExceptionHandler {

    @ExceptionHandler(BatchNotFoundException.class)
    public ResponseEntity<Map<String, Object>> handleNotFound(BatchNotFoundException ex) {
        return buildError(HttpStatus.NOT_FOUND, "CLEARING_BATCH_NOT_FOUND", ex.getMessage());
    }

    @ExceptionHandler(DuplicateMsgIdException.class)
    public ResponseEntity<Map<String, Object>> handleDuplicate(DuplicateMsgIdException ex) {
        return buildError(HttpStatus.CONFLICT, "DUPLICATE_MSG_ID", ex.getMessage());
    }

    @ExceptionHandler(MethodArgumentNotValidException.class)
    public ResponseEntity<Map<String, Object>> handleValidation(MethodArgumentNotValidException ex) {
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
