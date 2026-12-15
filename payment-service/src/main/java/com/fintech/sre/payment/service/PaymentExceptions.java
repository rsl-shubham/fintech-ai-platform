package com.fintech.sre.payment.service;

public class PaymentExceptions {

    public static class PaymentNotFoundException extends RuntimeException {
        public PaymentNotFoundException(String message) {
            super(message);
        }
    }

    public static class IdempotencyConflictException extends RuntimeException {
        public IdempotencyConflictException(String message) {
            super(message);
        }
    }

    public static class InvalidPaymentStateException extends RuntimeException {
        public InvalidPaymentStateException(String message) {
            super(message);
        }
    }

    public static class RawPanRejectedException extends RuntimeException {
        public RawPanRejectedException(String message) {
            super(message);
        }
    }

    public static class DownstreamServiceException extends RuntimeException {
        public DownstreamServiceException(String message, Throwable cause) {
            super(message, cause);
        }
    }
}
