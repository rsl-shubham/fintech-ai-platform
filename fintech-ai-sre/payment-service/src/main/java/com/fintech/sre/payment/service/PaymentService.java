package com.fintech.sre.payment.service;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fintech.sre.payment.client.LedgerServiceClient;
import com.fintech.sre.payment.client.LedgerServiceClient.LedgerEntrySummary;
import com.fintech.sre.payment.domain.OutboxEvent;
import com.fintech.sre.payment.domain.Payment;
import com.fintech.sre.payment.domain.PaymentStatus;
import com.fintech.sre.payment.dto.AuthorizePaymentRequest;
import com.fintech.sre.payment.dto.PaymentEventPayload;
import com.fintech.sre.payment.dto.PaymentResponse;
import com.fintech.sre.payment.repository.OutboxEventRepository;
import com.fintech.sre.payment.repository.PaymentRepository;
import com.fintech.sre.payment.service.PaymentExceptions.IdempotencyConflictException;
import com.fintech.sre.payment.service.PaymentExceptions.InvalidPaymentStateException;
import com.fintech.sre.payment.service.PaymentExceptions.PaymentNotFoundException;
import com.fintech.sre.payment.service.PaymentExceptions.RawPanRejectedException;
import io.micrometer.core.instrument.MeterRegistry;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;

import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

/**
 * Handles payment authorization, capture, and refund with Redis idempotency locking,
 * PCI-DSS PAN rejection, and transactional outbox event creation.
 */
@Service
@Slf4j
public class PaymentService {

    public static final String TOPIC_AUTHORIZED = "payment.authorized";
    public static final String TOPIC_CAPTURED = "payment.captured";
    public static final String TOPIC_REFUNDED = "payment.refunded";

    private static final String LOCK_PREFIX = "idempotency:payment:";

    private final PaymentRepository paymentRepository;
    private final OutboxEventRepository outboxEventRepository;
    private final StringRedisTemplate redisTemplate;
    private final TransactionTemplate transactionTemplate;
    private final PanGuardrail panGuardrail;
    private final LedgerServiceClient ledgerServiceClient;
    private final ObjectMapper objectMapper;
    private final MeterRegistry meterRegistry;
    private final long lockTtlSeconds;

    public PaymentService(
            PaymentRepository paymentRepository,
            OutboxEventRepository outboxEventRepository,
            StringRedisTemplate redisTemplate,
            TransactionTemplate transactionTemplate,
            PanGuardrail panGuardrail,
            LedgerServiceClient ledgerServiceClient,
            ObjectMapper objectMapper,
            MeterRegistry meterRegistry,
            @Value("${payment.idempotency.lock-ttl-seconds:30}") long lockTtlSeconds
    ) {
        this.paymentRepository = paymentRepository;
        this.outboxEventRepository = outboxEventRepository;
        this.redisTemplate = redisTemplate;
        this.transactionTemplate = transactionTemplate;
        this.panGuardrail = panGuardrail;
        this.ledgerServiceClient = ledgerServiceClient;
        this.objectMapper = objectMapper;
        this.meterRegistry = meterRegistry;
        this.lockTtlSeconds = lockTtlSeconds;
    }

    public record AuthorizeResult(PaymentResponse response, boolean created) {
    }

    public AuthorizeResult authorize(String idempotencyKey, AuthorizePaymentRequest request, String correlationId) {
        if (panGuardrail.looksLikeRawPan(request.cardToken())) {
            meterRegistry.counter("fintech.payments.pan_rejected.total").increment();
            throw new RawPanRejectedException("Raw 16-digit PANs are forbidden; pass a tokenized cardToken instead.");
        }

        Optional<Payment> fastHit = paymentRepository.findByIdempotencyKey(idempotencyKey);
        if (fastHit.isPresent()) {
            return replayOrConflict(fastHit.get(), request);
        }

        String lockKey = LOCK_PREFIX + idempotencyKey;
        Boolean acquired = redisTemplate.opsForValue()
                .setIfAbsent(lockKey, "1", Duration.ofSeconds(lockTtlSeconds));
        if (!Boolean.TRUE.equals(acquired)) {
            throw new IdempotencyConflictException("Concurrent authorization in progress for Idempotency-Key");
        }

        try {
            return transactionTemplate.execute(status -> {
                Optional<Payment> existing = paymentRepository.findByIdempotencyKey(idempotencyKey);
                if (existing.isPresent()) {
                    return replayOrConflict(existing.get(), request);
                }

                Instant now = Instant.now();
                Payment payment = new Payment();
                payment.setId(UUID.randomUUID());
                payment.setIdempotencyKey(idempotencyKey);
                payment.setMerchantId(request.merchantId());
                payment.setAmountMinor(request.amountMinor());
                payment.setCurrency(request.currency());
                payment.setCardToken(request.cardToken());
                payment.setStatus(PaymentStatus.AUTHORIZED);
                payment.setRefundedAmountMinor(0L);
                payment.setCorrelationId(correlationId);
                payment.setCreatedAt(now);
                payment.setUpdatedAt(now);

                Payment saved = paymentRepository.save(payment);
                queueOutboxEvent(saved, TOPIC_AUTHORIZED, "PAYMENT_AUTHORIZED", saved.getAmountMinor());

                meterRegistry.counter("fintech.payments.authorized.total", "currency", saved.getCurrency()).increment();
                log.info("Authorized payment id={} merchant={} amountMinor={} currency={} correlationId={}",
                        saved.getId(), saved.getMerchantId(), saved.getAmountMinor(), saved.getCurrency(), correlationId);

                return new AuthorizeResult(PaymentResponse.from(saved), true);
            });
        } finally {
            redisTemplate.delete(lockKey);
        }
    }

    @Transactional
    public PaymentResponse capture(UUID paymentId, String correlationId) {
        Payment payment = loadPayment(paymentId);
        if (payment.getStatus() != PaymentStatus.AUTHORIZED) {
            throw new InvalidPaymentStateException(
                    "Cannot capture payment in status " + payment.getStatus());
        }

        payment.setStatus(PaymentStatus.CAPTURED);
        payment.setCorrelationId(effectiveCorrelationId(correlationId, payment));
        payment.setUpdatedAt(Instant.now());

        Payment saved = paymentRepository.save(payment);
        queueOutboxEvent(saved, TOPIC_CAPTURED, "PAYMENT_CAPTURED", saved.getAmountMinor());
        meterRegistry.counter("fintech.payments.captured.total", "currency", saved.getCurrency()).increment();
        log.info("Captured payment id={} amountMinor={} correlationId={}",
                saved.getId(), saved.getAmountMinor(), saved.getCorrelationId());

        return PaymentResponse.from(saved);
    }

    @Transactional
    public PaymentResponse refund(UUID paymentId, Long requestedAmountMinor, String correlationId) {
        Payment payment = loadPayment(paymentId);
        if (payment.getStatus() != PaymentStatus.CAPTURED) {
            throw new InvalidPaymentStateException(
                    "Cannot refund payment in status " + payment.getStatus());
        }

        long remaining = payment.getAmountMinor() - payment.getRefundedAmountMinor();
        long refundAmount = requestedAmountMinor != null ? requestedAmountMinor : remaining;
        if (refundAmount <= 0 || refundAmount > remaining) {
            throw new InvalidPaymentStateException(
                    "Refund amount " + refundAmount + " exceeds remaining refundable amount " + remaining);
        }

        String effectiveCorr = effectiveCorrelationId(correlationId, payment);
        List<LedgerEntrySummary> ledgerEntries = ledgerServiceClient.fetchTransactionEntries(paymentId, effectiveCorr);
        if (ledgerEntries.isEmpty()) {
            log.warn("Verified ledger-service API reachable but 0 journal entries posted yet for paymentId={} correlationId={}",
                    paymentId, effectiveCorr);
        } else {
            log.info("Verified {} journal entries via ledger-service API before refund paymentId={} correlationId={}",
                    ledgerEntries.size(), paymentId, effectiveCorr);
        }

        payment.setRefundedAmountMinor(payment.getRefundedAmountMinor() + refundAmount);
        if (payment.getRefundedAmountMinor() == payment.getAmountMinor()) {
            payment.setStatus(PaymentStatus.REFUNDED);
        }
        payment.setCorrelationId(effectiveCorr);
        payment.setUpdatedAt(Instant.now());

        Payment saved = paymentRepository.save(payment);
        queueOutboxEvent(saved, TOPIC_REFUNDED, "PAYMENT_REFUNDED", refundAmount);
        meterRegistry.counter("fintech.payments.refunded.total", "currency", saved.getCurrency()).increment();
        log.info("Refunded payment id={} refundAmountMinor={} status={} correlationId={}",
                saved.getId(), refundAmount, saved.getStatus(), saved.getCorrelationId());

        return PaymentResponse.from(saved);
    }

    @Transactional(readOnly = true)
    public PaymentResponse getPayment(UUID paymentId) {
        return PaymentResponse.from(loadPayment(paymentId));
    }

    private Payment loadPayment(UUID paymentId) {
        return paymentRepository.findById(paymentId)
                .orElseThrow(() -> new PaymentNotFoundException("Payment not found: " + paymentId));
    }

    private AuthorizeResult replayOrConflict(Payment existing, AuthorizePaymentRequest request) {
        boolean matches = existing.getMerchantId().equals(request.merchantId())
                && existing.getAmountMinor() == request.amountMinor()
                && existing.getCurrency().equals(request.currency())
                && existing.getCardToken().equals(request.cardToken());
        if (!matches) {
            throw new IdempotencyConflictException(
                    "Idempotency-Key already used with different payment parameters");
        }
        meterRegistry.counter("fintech.payments.idempotency.hits.total").increment();
        return new AuthorizeResult(PaymentResponse.from(existing), false);
    }

    private void queueOutboxEvent(Payment payment, String topic, String eventType, long eventAmountMinor) {
        UUID eventId = UUID.randomUUID();
        Instant now = Instant.now();
        PaymentEventPayload payload = new PaymentEventPayload(
                eventId,
                eventType,
                payment.getId(),
                payment.getMerchantId(),
                eventAmountMinor,
                payment.getCurrency(),
                payment.getStatus().name(),
                payment.getCorrelationId(),
                now.toString()
        );

        OutboxEvent event = new OutboxEvent();
        event.setId(eventId);
        event.setAggregateType("PAYMENT");
        event.setAggregateId(payment.getId());
        event.setTopic(topic);
        event.setEventType(eventType);
        event.setPayload(serializePayload(payload));
        event.setPublished(false);
        event.setCreatedAt(now);
        outboxEventRepository.save(event);
    }

    private String serializePayload(PaymentEventPayload payload) {
        try {
            return objectMapper.writeValueAsString(payload);
        } catch (JsonProcessingException ex) {
            throw new IllegalStateException("Failed to serialize payment event payload", ex);
        }
    }

    private String effectiveCorrelationId(String incoming, Payment existing) {
        return (incoming != null && !incoming.isBlank()) ? incoming : existing.getCorrelationId();
    }
}
