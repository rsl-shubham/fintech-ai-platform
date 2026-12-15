package com.fintech.sre.payment.service;

import org.springframework.stereotype.Component;

/**
 * PCI-DSS guardrail that rejects raw cardholder PANs before persistence or logging.
 */
@Component
public class PanGuardrail {

    public boolean looksLikeRawPan(String value) {
        if (value == null || value.isBlank()) {
            return false;
        }
        String digitsOnly = value.replaceAll("[\\s-]", "");
        if (!digitsOnly.matches("\\d{13,19}")) {
            return false;
        }
        return passesLuhn(digitsOnly);
    }

    public static boolean passesLuhn(String digits) {
        int sum = 0;
        boolean doubleDigit = false;
        for (int i = digits.length() - 1; i >= 0; i--) {
            int digit = digits.charAt(i) - '0';
            if (doubleDigit) {
                digit *= 2;
                if (digit > 9) {
                    digit -= 9;
                }
            }
            sum += digit;
            doubleDigit = !doubleDigit;
        }
        return sum % 10 == 0;
    }
}
