package com.fintech.sre.ledger.service;

import com.fintech.sre.ledger.domain.Account;
import com.fintech.sre.ledger.domain.AccountType;
import com.fintech.sre.ledger.domain.EntryType;
import com.fintech.sre.ledger.domain.LedgerEntry;
import com.fintech.sre.ledger.dto.JournalEntryRequest;
import com.fintech.sre.ledger.dto.JournalEntryResponse;
import com.fintech.sre.ledger.dto.JournalLineRequest;
import com.fintech.sre.ledger.dto.ReconciliationResponse;
import com.fintech.sre.ledger.repository.AccountRepository;
import com.fintech.sre.ledger.repository.LedgerEntryRepository;
import com.fintech.sre.ledger.service.LedgerExceptions.CurrencyMismatchException;
import com.fintech.sre.ledger.service.LedgerExceptions.DuplicateTransactionException;
import com.fintech.sre.ledger.service.LedgerExceptions.LedgerImbalanceException;
import io.micrometer.core.instrument.MeterRegistry;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

/**
 * Enforces double-entry accounting invariants (sum(debits) == sum(credits))
 * in integer minor units and reconciles transaction or global ledger balances.
 */
@Service
@RequiredArgsConstructor
@Slf4j
public class LedgerService {

    private final AccountRepository accountRepository;
    private final LedgerEntryRepository ledgerEntryRepository;
    private final MeterRegistry meterRegistry;

    @Transactional
    public List<JournalEntryResponse> postJournalEntries(JournalEntryRequest request, String correlationId) {
        if (ledgerEntryRepository.existsByTransactionId(request.transactionId())) {
            throw new DuplicateTransactionException(
                    "Journal entries already posted for transactionId=" + request.transactionId());
        }
        return persistBalancedLines(request, correlationId);
    }

    @Transactional
    public void recordCapturedPayment(
            UUID paymentId,
            String merchantId,
            long amountMinor,
            String currency,
            String correlationId
    ) {
        if (ledgerEntryRepository.existsByTransactionId(paymentId)) {
            log.debug("Skipping duplicate payment.captured event for paymentId={}", paymentId);
            return;
        }

        JournalEntryRequest request = new JournalEntryRequest(
                paymentId,
                currency,
                "Payment capture posting for merchant " + merchantId,
                List.of(
                        new JournalLineRequest(
                                "CARD_RECEIVABLE:" + currency,
                                AccountType.CUSTOMER,
                                null,
                                EntryType.DEBIT,
                                amountMinor
                        ),
                        new JournalLineRequest(
                                "MERCHANT_BALANCE:" + merchantId + ":" + currency,
                                AccountType.MERCHANT_ESCROW,
                                merchantId,
                                EntryType.CREDIT,
                                amountMinor
                        )
                )
        );
        persistBalancedLines(request, correlationId);
    }

    @Transactional(readOnly = true)
    public List<JournalEntryResponse> getTransactionEntries(UUID transactionId) {
        return ledgerEntryRepository.findByTransactionIdOrderByCreatedAtAsc(transactionId)
                .stream()
                .map(JournalEntryResponse::from)
                .toList();
    }

    @Transactional(readOnly = true)
    public ReconciliationResponse reconcileGlobal() {
        long debits = ledgerEntryRepository.sumAmountByEntryType(EntryType.DEBIT);
        long credits = ledgerEntryRepository.sumAmountByEntryType(EntryType.CREDIT);
        long diff = debits - credits;
        return new ReconciliationResponse(null, debits, credits, diff, diff == 0L);
    }

    @Transactional(readOnly = true)
    public ReconciliationResponse reconcileTransaction(UUID transactionId) {
        long debits = ledgerEntryRepository.sumAmountByTransactionIdAndEntryType(transactionId, EntryType.DEBIT);
        long credits = ledgerEntryRepository.sumAmountByTransactionIdAndEntryType(transactionId, EntryType.CREDIT);
        long diff = debits - credits;
        return new ReconciliationResponse(transactionId, debits, credits, diff, diff == 0L);
    }

    private List<JournalEntryResponse> persistBalancedLines(JournalEntryRequest request, String correlationId) {
        long debits = 0L;
        long credits = 0L;
        for (JournalLineRequest line : request.lines()) {
            if (line.entryType() == EntryType.DEBIT) {
                debits = Math.addExact(debits, line.amountMinor());
            } else {
                credits = Math.addExact(credits, line.amountMinor());
            }
        }

        if (debits != credits) {
            meterRegistry.counter("fintech.ledger.imbalance.rejected.total").increment();
            throw new LedgerImbalanceException(
                    "Double-entry imbalance for transactionId=" + request.transactionId()
                            + ": debits=" + debits + ", credits=" + credits);
        }

        Instant now = Instant.now();
        List<LedgerEntry> savedEntries = new ArrayList<>(request.lines().size());
        for (JournalLineRequest line : request.lines()) {
            Account account = resolveOrCreateAccount(line, request.currency(), now);
            if (!account.getCurrency().equals(request.currency())) {
                throw new CurrencyMismatchException(
                        "Account " + account.getAccountCode() + " currency " + account.getCurrency()
                                + " does not match posting currency " + request.currency());
            }

            long delta = line.entryType() == EntryType.CREDIT ? line.amountMinor() : -line.amountMinor();
            account.setBalanceMinor(Math.addExact(account.getBalanceMinor(), delta));
            account.setUpdatedAt(now);
            accountRepository.save(account);

            LedgerEntry entry = new LedgerEntry();
            entry.setId(UUID.randomUUID());
            entry.setTransactionId(request.transactionId());
            entry.setAccount(account);
            entry.setEntryType(line.entryType());
            entry.setAmountMinor(line.amountMinor());
            entry.setCurrency(request.currency());
            entry.setDescription(request.description());
            entry.setCorrelationId(correlationId);
            entry.setCreatedAt(now);
            savedEntries.add(ledgerEntryRepository.save(entry));
        }

        meterRegistry.counter("fintech.ledger.journal.posted.total", "currency", request.currency()).increment();
        log.info("Posted {} balanced journal entries for transactionId={} amountMinor={} currency={} correlationId={}",
                savedEntries.size(), request.transactionId(), debits, request.currency(), correlationId);

        return savedEntries.stream().map(JournalEntryResponse::from).toList();
    }

    private Account resolveOrCreateAccount(JournalLineRequest line, String currency, Instant now) {
        return accountRepository.findByAccountCode(line.accountCode())
                .orElseGet(() -> {
                    Account created = new Account();
                    created.setId(UUID.randomUUID());
                    created.setAccountCode(line.accountCode());
                    created.setAccountType(line.accountType());
                    created.setMerchantId(line.merchantId());
                    created.setCurrency(currency);
                    created.setBalanceMinor(0L);
                    created.setCreatedAt(now);
                    created.setUpdatedAt(now);
                    return accountRepository.save(created);
                });
    }
}
