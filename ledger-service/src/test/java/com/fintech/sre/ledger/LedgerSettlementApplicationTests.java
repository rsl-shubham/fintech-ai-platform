package com.fintech.sre.ledger;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fintech.sre.ledger.client.PaymentServiceClient;
import com.fintech.sre.ledger.client.PaymentServiceClient.MerchantRiskSummary;
import com.fintech.sre.ledger.domain.OutboxEvent;
import com.fintech.sre.ledger.repository.AccountRepository;
import com.fintech.sre.ledger.repository.LedgerEntryRepository;
import com.fintech.sre.ledger.repository.OutboxEventRepository;
import com.fintech.sre.ledger.repository.SettlementBatchRepository;
import com.fintech.sre.ledger.service.PaymentCapturedListener;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.List;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@SpringBootTest(
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {
                "spring.datasource.url=jdbc:h2:mem:ledgerdb;DB_CLOSE_DELAY=-1;MODE=PostgreSQL;INIT=CREATE SCHEMA IF NOT EXISTS ledger",
                "spring.datasource.driver-class-name=org.h2.Driver",
                "spring.datasource.username=sa",
                "spring.datasource.password=",
                "spring.jpa.hibernate.ddl-auto=create-drop",
                "spring.flyway.enabled=false",
                "spring.kafka.listener.auto-startup=false",
                "ledger.outbox.enabled=false"
        }
)
class LedgerSettlementApplicationTests {

    @LocalServerPort
    int port;

    @MockitoBean
    KafkaTemplate<String, String> kafkaTemplate;

    @MockitoBean
    PaymentServiceClient paymentServiceClient;

    @Autowired
    LedgerEntryRepository ledgerEntryRepository;

    @Autowired
    AccountRepository accountRepository;

    @Autowired
    SettlementBatchRepository settlementBatchRepository;

    @Autowired
    OutboxEventRepository outboxEventRepository;

    @Autowired
    PaymentCapturedListener paymentCapturedListener;

    @Autowired
    ObjectMapper objectMapper;

    private final HttpClient http = HttpClient.newHttpClient();

    @BeforeEach
    void cleanDb() {
        outboxEventRepository.deleteAll();
        settlementBatchRepository.deleteAll();
        ledgerEntryRepository.deleteAll();
        accountRepository.deleteAll();

        when(paymentServiceClient.fetchMerchantProfile(eq("zomato"), any()))
                .thenReturn(new MerchantRiskSummary(
                        UUID.randomUUID(), "zomato", "Zomato Hyperpure Pvt Ltd",
                        "LOW", 50_000_000L, 30, "Tp+1"));
    }

    @Test
    void doubleEntryEnforcesBalanceAndRejectsImbalance() throws Exception {
        UUID txId = UUID.randomUUID();
        String balancedBody = """
                {
                  "transactionId": "%s",
                  "currency": "INR",
                  "description": "Balanced capture test",
                  "lines": [
                    {
                      "accountCode": "CARD_RECEIVABLE:INR",
                      "accountType": "CUSTOMER",
                      "entryType": "DEBIT",
                      "amountMinor": 50000
                    },
                    {
                      "accountCode": "MERCHANT_BALANCE:zomato:INR",
                      "accountType": "MERCHANT_ESCROW",
                      "merchantId": "zomato",
                      "entryType": "CREDIT",
                      "amountMinor": 50000
                    }
                  ]
                }
                """.formatted(txId);

        HttpResponse<String> okResp = post("/api/v1/ledger/entries", balancedBody);
        assertEquals(201, okResp.statusCode());
        assertEquals(2, objectMapper.readTree(okResp.body()).size());

        // Duplicate transactionId rejected with 409
        HttpResponse<String> dupResp = post("/api/v1/ledger/entries", balancedBody);
        assertEquals(409, dupResp.statusCode());

        // Imbalanced posting rejected with 422 and zero entries persisted
        UUID badTxId = UUID.randomUUID();
        String imbalancedBody = """
                {
                  "transactionId": "%s",
                  "currency": "INR",
                  "description": "Unbalanced test",
                  "lines": [
                    {
                      "accountCode": "CARD_RECEIVABLE:INR",
                      "accountType": "CUSTOMER",
                      "entryType": "DEBIT",
                      "amountMinor": 50000
                    },
                    {
                      "accountCode": "MERCHANT_BALANCE:zomato:INR",
                      "accountType": "MERCHANT_ESCROW",
                      "merchantId": "zomato",
                      "entryType": "CREDIT",
                      "amountMinor": 49900
                    }
                  ]
                }
                """.formatted(badTxId);

        HttpResponse<String> badResp = post("/api/v1/ledger/entries", imbalancedBody);
        assertEquals(422, badResp.statusCode());
        assertEquals("LEDGER_IMBALANCE", objectMapper.readTree(badResp.body()).get("error").asText());
        assertFalse(ledgerEntryRepository.existsByTransactionId(badTxId));

        // Global reconcile confirms debits == credits
        HttpResponse<String> reconResp = get("/api/v1/ledger/reconcile");
        assertEquals(200, reconResp.statusCode());
        JsonNode recon = objectMapper.readTree(reconResp.body());
        assertTrue(recon.get("balanced").asBoolean());
        assertEquals(50000L, recon.get("totalDebitsMinor").asLong());
        assertEquals(50000L, recon.get("totalCreditsMinor").asLong());
    }

    @Test
    void settlementBatchComputesExactMathPostsJournalAndReconciles() throws Exception {
        String batchBody = """
                {
                  "merchantId": "zomato",
                  "currency": "INR",
                  "settlementWindow": "Tp+1",
                  "grossAmountMinor": 100000,
                  "feeBps": 150
                }
                """;

        HttpResponse<String> runResp = post("/api/v1/settlements/run", batchBody);
        assertEquals(201, runResp.statusCode());
        verify(paymentServiceClient).fetchMerchantProfile(eq("zomato"), any());
        JsonNode batch = objectMapper.readTree(runResp.body());
        String batchId = batch.get("id").asText();
        assertEquals(1500L, batch.get("feeMinor").asLong());
        assertEquals(98500L, batch.get("netPayoutMinor").asLong());

        HttpResponse<String> reconResp = get("/api/v1/settlements/" + batchId + "/reconcile");
        assertEquals(200, reconResp.statusCode());
        JsonNode recon = objectMapper.readTree(reconResp.body());
        assertTrue(recon.get("payoutMathValid").asBoolean());
        assertTrue(recon.get("ledgerBalanced").asBoolean());
        assertEquals("RECONCILED", recon.get("status").asText());

        List<OutboxEvent> outbox = outboxEventRepository.findAll();
        assertEquals(1, outbox.size());
        assertEquals("clearing.outbound", outbox.get(0).getTopic());
    }

    @Test
    void kafkaCapturedListenerIsIdempotent() {
        UUID paymentId = UUID.randomUUID();
        String eventJson = """
                {
                  "eventId": "%s",
                  "eventType": "PAYMENT_CAPTURED",
                  "paymentId": "%s",
                  "merchantId": "swiggy",
                  "amountMinor": 75000,
                  "currency": "INR",
                  "status": "CAPTURED",
                  "correlationId": "corr-kafka-1",
                  "occurredAt": "2026-12-01T12:00:00Z"
                }
                """.formatted(UUID.randomUUID(), paymentId);

        paymentCapturedListener.onPaymentCaptured(eventJson);
        paymentCapturedListener.onPaymentCaptured(eventJson);

        assertEquals(2, ledgerEntryRepository.findByTransactionIdOrderByCreatedAtAsc(paymentId).size());
        assertEquals(75000L, accountRepository.findByAccountCode("MERCHANT_BALANCE:swiggy:INR")
                .orElseThrow().getBalanceMinor());
    }

    private HttpResponse<String> post(String path, String jsonBody) throws Exception {
        HttpRequest req = HttpRequest.newBuilder()
                .uri(URI.create("http://localhost:" + port + path))
                .header("Content-Type", "application/json")
                .header("X-Correlation-Id", "test-corr-ledger")
                .POST(HttpRequest.BodyPublishers.ofString(jsonBody))
                .build();
        return http.send(req, HttpResponse.BodyHandlers.ofString());
    }

    private HttpResponse<String> get(String path) throws Exception {
        HttpRequest req = HttpRequest.newBuilder()
                .uri(URI.create("http://localhost:" + port + path))
                .GET()
                .build();
        return http.send(req, HttpResponse.BodyHandlers.ofString());
    }
}
