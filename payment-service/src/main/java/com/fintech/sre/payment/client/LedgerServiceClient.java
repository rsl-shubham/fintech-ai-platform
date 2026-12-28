package com.fintech.sre.payment.client;

import com.fintech.sre.payment.service.PaymentExceptions.DownstreamServiceException;
import io.micrometer.core.instrument.MeterRegistry;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

import java.time.Duration;
import java.util.Collections;
import java.util.List;
import java.util.UUID;

/**
 * Synchronous REST client for verifying captured payment ledger entries in ledger-service.
 */
@Component
@Slf4j
public class LedgerServiceClient {

    private static final ParameterizedTypeReference<List<LedgerEntrySummary>> ENTRY_LIST_TYPE =
            new ParameterizedTypeReference<>() {
            };

    private final RestClient restClient;
    private final MeterRegistry meterRegistry;

    public record LedgerEntrySummary(
            UUID id,
            UUID transactionId,
            String accountCode,
            String entryType,
            long amountMinor,
            String currency,
            String correlationId
    ) {
    }

    public LedgerServiceClient(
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

    public List<LedgerEntrySummary> fetchTransactionEntries(UUID paymentId, String correlationId) {
        try {
            RestClient.RequestHeadersSpec<?> request = restClient.get()
                    .uri("/api/v1/ledger/transactions/{transactionId}", paymentId);
            if (correlationId != null && !correlationId.isBlank()) {
                request = request.header("X-Correlation-Id", correlationId);
            }
            List<LedgerEntrySummary> entries = request.retrieve().body(ENTRY_LIST_TYPE);
            meterRegistry.counter("fintech.downstream.calls.total", "target", "ledger-service", "status", "ok")
                    .increment();
            return entries != null ? entries : Collections.emptyList();
        } catch (RestClientException ex) {
            meterRegistry.counter("fintech.downstream.calls.total", "target", "ledger-service", "status", "error")
                    .increment();
            log.error("Downstream REST call to ledger-service failed for paymentId={} correlationId={}: {}",
                    paymentId, correlationId, ex.getMessage());
            throw new DownstreamServiceException(
                    "ledger-service unavailable while verifying payment " + paymentId, ex);
        }
    }
}
