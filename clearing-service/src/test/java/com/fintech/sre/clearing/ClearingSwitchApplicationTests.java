package com.fintech.sre.clearing;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fintech.sre.clearing.client.LedgerReconciliationClient;
import com.fintech.sre.clearing.client.LedgerReconciliationClient.SettlementReconciliationSummary;
import com.fintech.sre.clearing.repository.ClearingBatchRepository;
import com.fintech.sre.clearing.repository.DlqRecordRepository;
import com.fintech.sre.clearing.repository.WebhookDeliveryRepository;
import com.fintech.sre.clearing.service.ClearingKafkaListeners;
import org.apache.kafka.clients.consumer.ConsumerRecord;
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
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@SpringBootTest(
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {
                "spring.datasource.url=jdbc:h2:mem:clearingdb;DB_CLOSE_DELAY=-1;MODE=PostgreSQL;INIT=CREATE SCHEMA IF NOT EXISTS clearing",
                "spring.datasource.driver-class-name=org.h2.Driver",
                "spring.datasource.username=sa",
                "spring.datasource.password=",
                "spring.jpa.hibernate.ddl-auto=create-drop",
                "spring.flyway.enabled=false",
                "spring.kafka.listener.auto-startup=false"
        }
)
class ClearingSwitchApplicationTests {

    @LocalServerPort
    int port;

    @MockitoBean
    KafkaTemplate<String, String> kafkaTemplate;

    @MockitoBean
    LedgerReconciliationClient ledgerReconciliationClient;

    @Autowired
    ClearingBatchRepository batchRepository;

    @Autowired
    DlqRecordRepository dlqRecordRepository;

    @Autowired
    WebhookDeliveryRepository webhookRepository;

    @Autowired
    ClearingKafkaListeners kafkaListeners;

    @Autowired
    ObjectMapper objectMapper;

    private final HttpClient http = HttpClient.newHttpClient();

    @BeforeEach
    void cleanDb() {
        webhookRepository.deleteAll();
        dlqRecordRepository.deleteAll();
        batchRepository.deleteAll();
    }

    @Test
    void validPacs008AcceptedAndAm17Rr05RejectionsRecorded() throws Exception {
        String validBody = """
                {
                  "msgId": "MSG-VALID-001",
                  "merchantId": "merch-001",
                  "currency": "EUR",
                  "debtorName": "Fintech Payments Ltd",
                  "debtorIban": "DE89370400440532013000",
                  "declaredControlSum": 250.50,
                  "transactions": [
                    { "endToEndId": "E2E-1", "amount": 100.25, "creditorIban": "GB29NWBK60161331926819" },
                    { "endToEndId": "E2E-2", "amount": 150.25, "creditorIban": "FR1420041010050500013M02606" }
                  ]
                }
                """;
        HttpResponse<String> okResp = post("/api/v1/clearing/send", validBody);
        assertEquals(201, okResp.statusCode());
        JsonNode okJson = objectMapper.readTree(okResp.body());
        assertEquals("ACCEPTED", okJson.get("status").asText());
        assertEquals("pacs.008", okJson.get("messageType").asText());
        assertTrue(okJson.get("payloadXml").asText().contains("<CtrlSum>250.50</CtrlSum>"));

        // AM17: declaredControlSum != sum(transactions)
        String am17Body = """
                {
                  "msgId": "MSG-AM17-001",
                  "merchantId": "merch-001",
                  "currency": "EUR",
                  "debtorName": "Fintech Payments Ltd",
                  "debtorIban": "DE89370400440532013000",
                  "declaredControlSum": 999.99,
                  "transactions": [
                    { "endToEndId": "E2E-3", "amount": 100.00, "creditorIban": "GB29NWBK60161331926819" }
                  ]
                }
                """;
        HttpResponse<String> am17Resp = post("/api/v1/clearing/send", am17Body);
        assertEquals(422, am17Resp.statusCode());
        assertEquals("AM17", objectMapper.readTree(am17Resp.body()).get("rejectionCode").asText());

        // RR05: missing debtor regulatory field / IBAN
        String rr05Body = """
                {
                  "msgId": "MSG-RR05-001",
                  "merchantId": "merch-001",
                  "currency": "EUR",
                  "debtorName": "",
                  "debtorIban": "INVALID",
                  "declaredControlSum": 100.00,
                  "transactions": [
                    { "endToEndId": "E2E-4", "amount": 100.00, "creditorIban": "GB29NWBK60161331926819" }
                  ]
                }
                """;
        HttpResponse<String> rr05Resp = post("/api/v1/clearing/send", rr05Body);
        assertEquals(422, rr05Resp.statusCode());
        assertEquals("RR05", objectMapper.readTree(rr05Resp.body()).get("rejectionCode").asText());
        assertEquals(3, batchRepository.count());
    }

    @Test
    void poisonOutboundRoutedToDlqAndListedViaApi() throws Exception {
        String poisonPayload = "{not-valid-json";
        kafkaListeners.onClearingOutbound(new ConsumerRecord<>("clearing.outbound", 0, 1L, "bad-key", poisonPayload));

        verify(kafkaTemplate).send(eq("clearing.dlq"), eq("bad-key"), eq(poisonPayload));

        kafkaListeners.onClearingDlq(new ConsumerRecord<>("clearing.dlq", 0, 7L, "bad-key", poisonPayload));

        HttpResponse<String> dlqResp = get("/api/v1/clearing/failed");
        assertEquals(200, dlqResp.statusCode());
        JsonNode list = objectMapper.readTree(dlqResp.body());
        assertEquals(1, list.size());
        assertEquals("clearing.dlq", list.get(0).get("topic").asText());
        assertEquals("PENDING_REVIEW", list.get(0).get("status").asText());

        // Webhook dispatch endpoint
        String webhookBody = """
                {
                  "targetUrl": "http://merchant.local/webhook",
                  "eventType": "CLEARING_SETTLED",
                  "payload": "{\\"batchId\\":\\"%s\\"}"
                }
                """.formatted(UUID.randomUUID());
        HttpResponse<String> hookResp = post("/api/v1/clearing/webhooks", webhookBody);
        assertEquals(202, hookResp.statusCode());
        assertEquals("DISPATCHED", objectMapper.readTree(hookResp.body()).get("status").asText());
    }

    @Test
    void outboundSettlementEventReconcilesViaLedgerApiAndBuildsPacs008() {
        UUID batchId = UUID.randomUUID();
        when(ledgerReconciliationClient.reconcileSettlementBatch(eq(batchId), any()))
                .thenReturn(new SettlementReconciliationSummary(
                        batchId, "merch-001", "Tp+1",
                        100000L, 1500L, 98500L,
                        true, 100000L, 100000L, true, "RECONCILED"));

        String outboundPayload = """
                {
                  "eventId": "%s",
                  "eventType": "CLEARING_BATCH_REQUESTED",
                  "batchId": "%s",
                  "merchantId": "merch-001",
                  "currency": "EUR",
                  "netPayoutMinor": 98500,
                  "settlementWindow": "Tp+1",
                  "correlationId": "corr-clear-sync-1"
                }
                """.formatted(UUID.randomUUID(), batchId);

        kafkaListeners.onClearingOutbound(new ConsumerRecord<>(
                "clearing.outbound", 0, 2L, batchId.toString(), outboundPayload));

        verify(ledgerReconciliationClient).reconcileSettlementBatch(eq(batchId), eq("corr-clear-sync-1"));
        assertEquals(1, batchRepository.count());
        assertEquals("ACCEPTED", batchRepository.findAll().get(0).getStatus().name());
    }

    private HttpResponse<String> post(String path, String jsonBody) throws Exception {
        HttpRequest req = HttpRequest.newBuilder()
                .uri(URI.create("http://localhost:" + port + path))
                .header("Content-Type", "application/json")
                .header("X-Correlation-Id", "test-corr-clearing")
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
