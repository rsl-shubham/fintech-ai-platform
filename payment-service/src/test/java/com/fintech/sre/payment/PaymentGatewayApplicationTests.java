package com.fintech.sre.payment;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fintech.sre.payment.client.LedgerServiceClient;
import com.fintech.sre.payment.compliance.repository.MerchantProfileRepository;
import com.fintech.sre.payment.compliance.repository.PciAuditScanRepository;
import com.fintech.sre.payment.compliance.repository.RiskAssessmentRepository;
import com.fintech.sre.payment.compliance.service.PaymentAuthorizedListener;
import com.fintech.sre.payment.domain.OutboxEvent;
import com.fintech.sre.payment.domain.PaymentStatus;
import com.fintech.sre.payment.repository.OutboxEventRepository;
import com.fintech.sre.payment.repository.PaymentRepository;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.ValueOperations;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.List;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@SpringBootTest(
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {
                "spring.datasource.url=jdbc:h2:mem:paymentdb;DB_CLOSE_DELAY=-1;MODE=PostgreSQL;INIT=RUNSCRIPT FROM 'classpath:test-schemas.sql'",
                "spring.datasource.driver-class-name=org.h2.Driver",
                "spring.datasource.username=sa",
                "spring.datasource.password=",
                "spring.jpa.hibernate.ddl-auto=create-drop",
                "spring.flyway.enabled=false",
                "spring.kafka.listener.auto-startup=false",
                "payment.outbox.enabled=false"
        }
)
class PaymentGatewayApplicationTests {

    @LocalServerPort
    int port;

    @MockitoBean
    StringRedisTemplate redisTemplate;

    @MockitoBean
    KafkaTemplate<String, String> kafkaTemplate;

    @MockitoBean
    LedgerServiceClient ledgerServiceClient;

    @Autowired
    PaymentRepository paymentRepository;

    @Autowired
    OutboxEventRepository outboxEventRepository;

    @Autowired
    MerchantProfileRepository merchantRepository;

    @Autowired
    RiskAssessmentRepository assessmentRepository;

    @Autowired
    PciAuditScanRepository pciScanRepository;

    @Autowired
    PaymentAuthorizedListener paymentAuthorizedListener;

    @Autowired
    ObjectMapper objectMapper;

    private final HttpClient http = HttpClient.newHttpClient();

    @BeforeEach
    void setupMocksAndCleanDb() {
        outboxEventRepository.deleteAll();
        paymentRepository.deleteAll();
        pciScanRepository.deleteAll();
        assessmentRepository.deleteAll();
        merchantRepository.deleteAll();

        @SuppressWarnings("unchecked")
        ValueOperations<String, String> valueOps = mock(ValueOperations.class);
        when(redisTemplate.opsForValue()).thenReturn(valueOps);
        when(valueOps.setIfAbsent(anyString(), anyString(), any(Duration.class))).thenReturn(true);
        when(ledgerServiceClient.fetchTransactionEntries(any(), any())).thenReturn(List.of());
    }

    @Test
    void authorizeCaptureRefundLifecycleAndIdempotencyWork() throws Exception {
        String idemKey = "idem-" + UUID.randomUUID();
        String body = """
                {
                  "merchantId": "merch-001",
                  "amountMinor": 25000,
                  "currency": "INR",
                  "cardToken": "tok_visa_4242"
                }
                """;

        // 1. Fresh authorize -> 201 Created
        HttpResponse<String> authResp = post("/api/v1/payments/authorize", body, idemKey);
        assertEquals(201, authResp.statusCode());
        JsonNode created = objectMapper.readTree(authResp.body());
        String paymentId = created.get("id").asText();
        assertEquals(PaymentStatus.AUTHORIZED.name(), created.get("status").asText());

        // 2. Idempotent replay with same key & payload -> 200 OK, same paymentId, single row
        HttpResponse<String> replayResp = post("/api/v1/payments/authorize", body, idemKey);
        assertEquals(200, replayResp.statusCode());
        JsonNode replayed = objectMapper.readTree(replayResp.body());
        assertEquals(paymentId, replayed.get("id").asText());
        assertEquals(1, paymentRepository.count());

        // 3. Same key with mismatched amount -> 409 Conflict
        String tamperedBody = """
                {
                  "merchantId": "merch-001",
                  "amountMinor": 99999,
                  "currency": "INR",
                  "cardToken": "tok_visa_4242"
                }
                """;
        HttpResponse<String> conflictResp = post("/api/v1/payments/authorize", tamperedBody, idemKey);
        assertEquals(409, conflictResp.statusCode());

        // 4. Capture -> 200 OK, status CAPTURED
        HttpResponse<String> captureResp = post("/api/v1/payments/" + paymentId + "/capture", "", null);
        assertEquals(200, captureResp.statusCode());
        assertEquals("CAPTURED", objectMapper.readTree(captureResp.body()).get("status").asText());

        // 5. Full refund -> 200 OK, status REFUNDED, and calls ledger-service REST client
        HttpResponse<String> refundResp = post("/api/v1/payments/" + paymentId + "/refund", "", null);
        assertEquals(200, refundResp.statusCode());
        assertEquals("REFUNDED", objectMapper.readTree(refundResp.body()).get("status").asText());
        verify(ledgerServiceClient).fetchTransactionEntries(eq(UUID.fromString(paymentId)), anyString());

        // 6. Invalid capture after refund -> 409 Conflict
        HttpResponse<String> badCaptureResp = post("/api/v1/payments/" + paymentId + "/capture", "", null);
        assertEquals(409, badCaptureResp.statusCode());

        // 7. Outbox recorded all 3 lifecycle events
        List<OutboxEvent> events = outboxEventRepository.findAll();
        assertEquals(3, events.size());
        assertTrue(events.stream().anyMatch(e -> "payment.authorized".equals(e.getTopic())));
        assertTrue(events.stream().anyMatch(e -> "payment.captured".equals(e.getTopic())));
        assertTrue(events.stream().anyMatch(e -> "payment.refunded".equals(e.getTopic())));
    }

    @Test
    void rawPanIsRejectedByPciGuardrail() throws Exception {
        String body = """
                {
                  "merchantId": "merch-001",
                  "amountMinor": 1000,
                  "currency": "USD",
                  "cardToken": "4111-1111-1111-1111"
                }
                """;
        HttpResponse<String> resp = post("/api/v1/payments/authorize", body, "idem-pan-test");
        assertEquals(400, resp.statusCode());
        assertEquals("PCI_RAW_PAN_REJECTED", objectMapper.readTree(resp.body()).get("error").asText());
        assertEquals(0, paymentRepository.count());
    }

    @Test
    void riskScreeningVelocityAndDailyLimitAndPciBlockWork() throws Exception {
        String merchantBody = """
                {
                  "merchantCode": "merch-vel-01",
                  "name": "Velocity Test Merchant",
                  "riskTier": "LOW",
                  "dailyLimitMinor": 50000,
                  "maxVelocityPerMinute": 2,
                  "settlementSla": "Tp+1"
                }
                """;
        HttpResponse<String> merchResp = post("/api/v1/merchants", merchantBody, null);
        assertEquals(201, merchResp.statusCode());

        HttpResponse<String> ok1 = post("/api/v1/compliance/risk-screen", screenJson("merch-vel-01", 10000, "tok_ok"), null);
        assertEquals(200, ok1.statusCode());
        assertEquals("APPROVE", objectMapper.readTree(ok1.body()).get("decision").asText());

        HttpResponse<String> overLimit = post("/api/v1/compliance/risk-screen", screenJson("merch-vel-01", 75000, "tok_ok"), null);
        assertEquals(200, overLimit.statusCode());
        JsonNode overJson = objectMapper.readTree(overLimit.body());
        assertEquals("BLOCK", overJson.get("decision").asText());
        assertTrue(overJson.get("reason").asText().startsWith("DAILY_LIMIT_EXCEEDED"));

        HttpResponse<String> velBlock = post("/api/v1/compliance/risk-screen", screenJson("merch-vel-01", 1000, "tok_ok"), null);
        assertEquals("BLOCK", objectMapper.readTree(velBlock.body()).get("decision").asText());
        assertTrue(objectMapper.readTree(velBlock.body()).get("reason").asText().startsWith("VELOCITY_LIMIT_EXCEEDED"));
    }

    @Test
    void pciScannerDetectsRedactsPanAndGeneratesAuditReport() throws Exception {
        String logScanBody = """
                {
                  "source": "payment-service-debug-log",
                  "content": "Charging payment id=11111111-1111-1111-1111-111111111101 pan=4111-1111-1111-1111 status=OK"
                }
                """;
        HttpResponse<String> scanResp = post("/api/v1/compliance/pci-scan", logScanBody, null);
        assertEquals(200, scanResp.statusCode());
        JsonNode scanJson = objectMapper.readTree(scanResp.body());
        assertEquals("VIOLATION", scanJson.get("status").asText());
        assertEquals(1, scanJson.get("findingsCount").asInt());
        assertTrue(scanJson.get("redactedPreview").asText().contains("<PAN_REDACTED>"));
        assertTrue(scanJson.get("redactedPreview").asText().contains("11111111-1111-1111-1111-111111111101"));

        HttpResponse<String> reportResp = get("/api/v1/compliance/pci-scan");
        assertEquals(200, reportResp.statusCode());
        JsonNode reportJson = objectMapper.readTree(reportResp.body());
        assertEquals("VIOLATIONS_DETECTED", reportJson.get("overallStatus").asText());
        assertEquals(1L, reportJson.get("violationScans").asLong());
    }

    @Test
    void kafkaAuthorizedListenerScreensPayment() {
        UUID paymentId = UUID.randomUUID();
        String eventJson = """
                {
                  "eventId": "%s",
                  "eventType": "PAYMENT_AUTHORIZED",
                  "paymentId": "%s",
                  "merchantId": "merch-kafka-01",
                  "amountMinor": 15000,
                  "currency": "INR",
                  "status": "AUTHORIZED",
                  "correlationId": "corr-auth-1",
                  "occurredAt": "2026-12-01T12:00:00Z"
                }
                """.formatted(UUID.randomUUID(), paymentId);

        paymentAuthorizedListener.onPaymentAuthorized(eventJson);
        assertEquals(1, assessmentRepository.count());
    }

    private String screenJson(String merchantCode, long amountMinor, String cardToken) {
        return """
                {
                  "paymentId": "%s",
                  "merchantCode": "%s",
                  "amountMinor": %d,
                  "currency": "INR",
                  "cardToken": "%s"
                }
                """.formatted(UUID.randomUUID(), merchantCode, amountMinor, cardToken);
    }

    private HttpResponse<String> post(String path, String jsonBody, String idempotencyKey) throws Exception {
        HttpRequest.Builder builder = HttpRequest.newBuilder()
                .uri(URI.create("http://localhost:" + port + path))
                .header("Content-Type", "application/json")
                .header("X-Correlation-Id", "test-corr-123")
                .POST(HttpRequest.BodyPublishers.ofString(jsonBody));

        if (idempotencyKey != null) {
            builder.header("Idempotency-Key", idempotencyKey);
        }
        return http.send(builder.build(), HttpResponse.BodyHandlers.ofString());
    }

    private HttpResponse<String> get(String path) throws Exception {
        HttpRequest req = HttpRequest.newBuilder()
                .uri(URI.create("http://localhost:" + port + path))
                .GET()
                .build();
        return http.send(req, HttpResponse.BodyHandlers.ofString());
    }
}
