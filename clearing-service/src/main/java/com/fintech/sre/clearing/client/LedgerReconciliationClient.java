package com.fintech.sre.clearing.client;

import io.micrometer.core.instrument.MeterRegistry;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

import java.time.Duration;
import java.util.UUID;

/**
 * Synchronous REST client for reconciling outbound settlement batches with ledger-service
 * before formatting ISO 20022 pacs.008 clearing messages.
 */
@Component
@Slf4j
public class LedgerReconciliationClient {

    private final RestClient restClient;
    private final MeterRegistry meterRegistry;

    public record SettlementReconciliationSummary(
            UUID batchId,
            String merchantId,
            String settlementWindow,
            long totalGrossMinor,
            long feeMinor,
            long netPayoutMinor,
            boolean payoutMathValid,
            long totalDebitsMinor,
            long totalCreditsMinor,
            boolean ledgerBalanced,
            String status
    ) {
    }

    public LedgerReconciliationClient(
            MeterRegistry meterRegistry,
            @Value("${fintech.services.ledger-service-url:http://localhost:8082}") String baseUrl
    ) {
        SimpleClientHttpRequestFactory requestFactory = new SimpleClientHttpRequestFactory();
        requestFactory.setConnectTimeout(Duration.ofSeconds(2));
        requestFactory.setReadTimeout(Duration.ofSeconds(5));

        this.restClient = RestClient.builder()
                .baseUrl(baseUrl)
                .requestFactory(requestFactory)
                .build();
        this.meterRegistry = meterRegistry;
    }

    public SettlementReconciliationSummary reconcileSettlementBatch(UUID batchId, String correlationId) {
        try {
            RestClient.RequestHeadersSpec<?> request = restClient.get()
                    .uri("/api/v1/settlements/{id}/reconcile", batchId);
            if (correlationId != null && !correlationId.isBlank()) {
                request = request.header("X-Correlation-Id", correlationId);
            }
            SettlementReconciliationSummary summary = request.retrieve().body(SettlementReconciliationSummary.class);
            meterRegistry.counter("fintech.downstream.calls.total", "target", "ledger-service", "status", "ok")
                    .increment();
            return summary;
        } catch (RestClientException ex) {
            meterRegistry.counter("fintech.downstream.calls.total", "target", "ledger-service", "status", "error")
                    .increment();
            log.warn("Downstream REST reconciliation call to ledger-service failed for batchId={} correlationId={}: {}",
                    batchId, correlationId, ex.getMessage());
            throw ex;
        }
    }
}
