package com.fintech.sre.payment.controller;

import com.fintech.sre.payment.dto.AuthorizePaymentRequest;
import com.fintech.sre.payment.dto.PaymentResponse;
import com.fintech.sre.payment.dto.RefundPaymentRequest;
import com.fintech.sre.payment.service.PaymentService;
import com.fintech.sre.payment.service.PaymentService.AuthorizeResult;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.*;

import java.util.UUID;

@RestController
@RequestMapping("/api/v1/payments")
@Validated
@RequiredArgsConstructor
public class PaymentController {

    private final PaymentService paymentService;

    @PostMapping("/authorize")
    public ResponseEntity<PaymentResponse> authorize(
            @RequestHeader("Idempotency-Key") @NotBlank(message = "Idempotency-Key header is required") String idempotencyKey,
            @RequestHeader(value = "X-Correlation-Id", required = false) String correlationId,
            @Valid @RequestBody AuthorizePaymentRequest request
    ) {
        AuthorizeResult result = paymentService.authorize(idempotencyKey, request, correlationId);
        HttpStatus status = result.created() ? HttpStatus.CREATED : HttpStatus.OK;
        return ResponseEntity.status(status).body(result.response());
    }

    @PostMapping("/{id}/capture")
    public ResponseEntity<PaymentResponse> capture(
            @PathVariable UUID id,
            @RequestHeader(value = "X-Correlation-Id", required = false) String correlationId
    ) {
        return ResponseEntity.ok(paymentService.capture(id, correlationId));
    }

    @PostMapping("/{id}/refund")
    public ResponseEntity<PaymentResponse> refund(
            @PathVariable UUID id,
            @RequestHeader(value = "X-Correlation-Id", required = false) String correlationId,
            @Valid @RequestBody(required = false) RefundPaymentRequest request
    ) {
        Long amountMinor = request != null ? request.amountMinor() : null;
        return ResponseEntity.ok(paymentService.refund(id, amountMinor, correlationId));
    }

    @GetMapping("/{id}")
    public ResponseEntity<PaymentResponse> getPayment(@PathVariable UUID id) {
        return ResponseEntity.ok(paymentService.getPayment(id));
    }
}
