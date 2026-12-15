package com.fintech.sre.ledger.service;

public class LedgerExceptions {

    public static class LedgerImbalanceException extends RuntimeException {
        public LedgerImbalanceException(String message) {
            super(message);
        }
    }

    public static class DuplicateTransactionException extends RuntimeException {
        public DuplicateTransactionException(String message) {
            super(message);
        }
    }

    public static class BatchNotFoundException extends RuntimeException {
        public BatchNotFoundException(String message) {
            super(message);
        }
    }

    public static class CurrencyMismatchException extends RuntimeException {
        public CurrencyMismatchException(String message) {
            super(message);
        }
    }

    public static class MerchantNotEligibleException extends RuntimeException {
        public MerchantNotEligibleException(String message) {
            super(message);
        }
    }

    public static class DownstreamServiceException extends RuntimeException {
        public DownstreamServiceException(String message, Throwable cause) {
            super(message, cause);
        }
    }
}
