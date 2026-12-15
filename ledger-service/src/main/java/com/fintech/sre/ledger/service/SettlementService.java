package com.fintech.sre.ledger.service;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fintech.sre.ledger.client.PaymentServiceClient;
import com.fintech.sre.ledger.client.PaymentServiceClient.MerchantRiskSummary;
import com.fintech.sre.ledger.domain.AccountType;
import com.fintech.sre.ledger.domain.EntryType;
import com.fintech.sre.ledger.domain.OutboxEvent;
import com.fintech.sre.ledger.domain.SettlementBatch;
import com.fintech.sre.ledger.domain.SettlementStatus;
import com.fintech.sre.ledger.dto.ClearingOutboundPayload;
import com.fintech.sre.ledger.dto.JournalEntryRequest;
import com.fintech.sre.ledger.dto.JournalLineRequest;
import com.fintech.sre.ledger.dto.ReconciliationResponse;
import com.fintech.sre.ledger.dto.RunSettlementBatchRequest;
import com.fintech.sre.ledger.dto.SettlementBatchResponse;
import com.fintech.sre.ledger.dto.SettlementReconciliationResponse;
import com.fintech.sre.ledger.repository.OutboxEventRepository;
import com.fintech.sre.ledger.repository.SettlementBatchRepository;
import com.fintech.sre.ledger.service.LedgerExceptions.BatchNotFoundException;
import com.fintech.sre.ledger.service.LedgerExceptions.MerchantNotEligibleException;
import io.micrometer.core.instrument.MeterRegistry;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

/**
 * Computes merchant settlement fees/net payouts, posts settlement journal lines,
 * and emits clearing.outbound events for clearing-switch.
 */
@Service
@Slf4j
public class SettlementService {

    public static final String TOPIC_CLEARING_OUTBOUND = "clearing.outbound";
    private static final BigDecimal BPS_DIVISOR = BigDecimal.valueOf(10_000L);

    private final SettlementBatchRepository batchRepository;
    private final OutboxEventRepository outboxEventRepository;
    private final LedgerService ledgerService;
    private final PaymentServiceClient paymentServiceClient;
    private final ObjectMapper objectMapper;
    private final MeterRegistry meterRegistry;
    private final int defaultFeeBps;

    public SettlementService(
            SettlementBatchRepository batchRepository,
            OutboxEventRepository outboxEventRepository,
            LedgerService ledgerService,
            PaymentServiceClient paymentServiceClient,
            ObjectMapper objectMapper,
            MeterRegistry meterRegistry,
            @Value("${ledger.settlement.default-fee-bps:150}") int defaultFeeBps
    ) {
        this.batchRepository = batchRepository;
        this.outboxEventRepository = outboxEventRepository;
        this.ledgerService = ledgerService;
        this.paymentServiceClient = paymentServiceClient;
        this.objectMapper = objectMapper;
        this.meterRegistry = meterRegistry;
        this.defaultFeeBps = defaultFeeBps;
    }

    @Transactional
    public SettlementBatchResponse runBatch(RunSettlementBatchRequest request, String correlationId) {
        MerchantRiskSummary merchantProfile = paymentServiceClient.fetchMerchantProfile(
                request.merchantId(), correlationId);
        if (merchantProfile == null || "BLOCKED".equalsIgnoreCase(merchantProfile.riskTier())) {
            throw new MerchantNotEligibleException("Merchant is not eligible for settlement: " + request.merchantId());
        }
        log.info("Verified merchant={} riskTier={} settlementSla={} via payment-service API correlationId={}",
                merchantProfile.merchantCode(), merchantProfile.riskTier(),
                merchantProfile.settlementSla(), correlationId);

        int effectiveFeeBps = request.feeBps() != null ? request.feeBps() : defaultFeeBps;
        long feeMinor = BigDecimal.valueOf(request.grossAmountMinor())
                .multiply(BigDecimal.valueOf(effectiveFeeBps))
                .divide(BPS_DIVISOR, 0, RoundingMode.HALF_UP)
                .longValueExact();
        long netPayoutMinor = request.grossAmountMinor() - feeMinor;

        UUID batchId = UUID.randomUUID();
        Instant now = Instant.now();
        Instant cutoffAt = "Tp+0".equals(request.settlementWindow())
                ? now.plus(4, ChronoUnit.HOURS)
                : now.plus(24, ChronoUnit.HOURS);

        List<JournalLineRequest> lines = new ArrayList<>();
        lines.add(new JournalLineRequest(
                "MERCHANT_BALANCE:" + request.merchantId() + ":" + request.currency(),
                AccountType.MERCHANT_ESCROW,
                request.merchantId(),
                EntryType.DEBIT,
                request.grossAmountMinor()
        ));
        if (feeMinor > 0) {
            lines.add(new JournalLineRequest(
                    "PLATFORM_FEE:" + request.currency(),
                    AccountType.FEE_REVENUE,
                    null,
                    EntryType.CREDIT,
                    feeMinor
            ));
        }
        if (netPayoutMinor > 0) {
            lines.add(new JournalLineRequest(
                    "MERCHANT_PAYOUT_DUE:" + request.merchantId() + ":" + request.currency(),
                    AccountType.SETTLEMENT_PAYABLE,
                    request.merchantId(),
                    EntryType.CREDIT,
                    netPayoutMinor
            ));
        }

        ledgerService.postJournalEntries(
                new JournalEntryRequest(
                        batchId,
                        request.currency(),
                        "Settlement batch " + request.settlementWindow() + " for merchant " + request.merchantId(),
                        lines
                ),
                correlationId
        );

        SettlementBatch batch = new SettlementBatch();
        batch.setId(batchId);
        batch.setMerchantId(request.merchantId());
        batch.setCurrency(request.currency());
        batch.setSettlementWindow(request.settlementWindow());
        batch.setTotalGrossMinor(request.grossAmountMinor());
        batch.setFeeMinor(feeMinor);
        batch.setNetPayoutMinor(netPayoutMinor);
        batch.setStatus(SettlementStatus.CREATED);
        batch.setCutoffAt(cutoffAt);
        batch.setCreatedAt(now);

        SettlementBatch saved = batchRepository.save(batch);
        queueClearingEvent(saved, correlationId, now);

        meterRegistry.counter("fintech.settlements.batches.total", "window", saved.getSettlementWindow()).increment();
        log.info("Created settlement batch id={} merchant={} gross={} fee={} net={} window={} correlationId={}",
                saved.getId(), saved.getMerchantId(), saved.getTotalGrossMinor(),
                saved.getFeeMinor(), saved.getNetPayoutMinor(), saved.getSettlementWindow(), correlationId);

        return SettlementBatchResponse.from(saved);
    }

    @Transactional
    public SettlementReconciliationResponse reconcileBatch(UUID batchId) {
        SettlementBatch batch = batchRepository.findById(batchId)
                .orElseThrow(() -> new BatchNotFoundException("Settlement batch not found: " + batchId));

        boolean payoutMathValid = (batch.getFeeMinor() + batch.getNetPayoutMinor()) == batch.getTotalGrossMinor();
        ReconciliationResponse ledgerRecon = ledgerService.reconcileTransaction(batchId);
        boolean allValid = payoutMathValid && ledgerRecon.balanced() && ledgerRecon.totalDebitsMinor() > 0;

        batch.setStatus(allValid ? SettlementStatus.RECONCILED : SettlementStatus.IMBALANCED);
        batchRepository.save(batch);

        return new SettlementReconciliationResponse(
                batch.getId(),
                batch.getMerchantId(),
                batch.getSettlementWindow(),
                batch.getTotalGrossMinor(),
                batch.getFeeMinor(),
                batch.getNetPayoutMinor(),
                payoutMathValid,
                ledgerRecon.totalDebitsMinor(),
                ledgerRecon.totalCreditsMinor(),
                ledgerRecon.balanced(),
                batch.getStatus(),
                batch.getCutoffAt()
        );
    }

    private void queueClearingEvent(SettlementBatch batch, String correlationId, Instant now) {
        UUID eventId = UUID.randomUUID();
        ClearingOutboundPayload payload = new ClearingOutboundPayload(
                eventId,
                "CLEARING_BATCH_REQUESTED",
                batch.getId(),
                batch.getMerchantId(),
                batch.getCurrency(),
                batch.getNetPayoutMinor(),
                batch.getSettlementWindow(),
                correlationId,
                now.toString()
        );

        OutboxEvent event = new OutboxEvent();
        event.setId(eventId);
        event.setAggregateType("SETTLEMENT_BATCH");
        event.setAggregateId(batch.getId());
        event.setTopic(TOPIC_CLEARING_OUTBOUND);
        event.setEventType("CLEARING_BATCH_REQUESTED");
        event.setPayload(serialize(payload));
        event.setPublished(false);
        event.setCreatedAt(now);
        outboxEventRepository.save(event);
    }

    private String serialize(ClearingOutboundPayload payload) {
        try {
            return objectMapper.writeValueAsString(payload);
        } catch (JsonProcessingException ex) {
            throw new IllegalStateException("Failed to serialize clearing.outbound event", ex);
        }
    }
}
