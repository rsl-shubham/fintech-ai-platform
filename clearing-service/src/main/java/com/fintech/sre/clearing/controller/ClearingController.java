package com.fintech.sre.clearing.controller;

import com.fintech.sre.clearing.domain.ClearingBatchStatus;
import com.fintech.sre.clearing.dto.ClearingBatchResponse;
import com.fintech.sre.clearing.dto.DispatchWebhookRequest;
import com.fintech.sre.clearing.dto.DlqRecordResponse;
import com.fintech.sre.clearing.dto.SubmitIso20022Request;
import com.fintech.sre.clearing.dto.WebhookDeliveryResponse;
import com.fintech.sre.clearing.service.ClearingService;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.UUID;

@RestController
@RequestMapping("/api/v1")
@RequiredArgsConstructor
public class ClearingController {

    private final ClearingService clearingService;

    @PostMapping("/clearing/send")
    public ResponseEntity<ClearingBatchResponse> submitIso20022(
            @RequestHeader(value = "X-Correlation-Id", required = false) String correlationId,
            @Valid @RequestBody SubmitIso20022Request request
    ) {
        ClearingBatchResponse response = clearingService.submitIso20022(request, correlationId);
        int status = response.status() == ClearingBatchStatus.REJECTED ? 422 : HttpStatus.CREATED.value();
        return ResponseEntity.status(status).body(response);
    }

    @GetMapping("/clearing/batches/{id}")
    public ResponseEntity<ClearingBatchResponse> getBatch(@PathVariable UUID id) {
        return ResponseEntity.ok(clearingService.getBatch(id));
    }

    @PostMapping("/clearing/webhooks")
    public ResponseEntity<WebhookDeliveryResponse> dispatchWebhook(
            @RequestHeader(value = "X-Correlation-Id", required = false) String correlationId,
            @Valid @RequestBody DispatchWebhookRequest request
    ) {
        return ResponseEntity.status(HttpStatus.ACCEPTED)
                .body(clearingService.dispatchWebhook(request, correlationId));
    }

    @GetMapping("/clearing/failed")
    public ResponseEntity<List<DlqRecordResponse>> listDlqMessages() {
        return ResponseEntity.ok(clearingService.listDlqMessages());
    }
}
