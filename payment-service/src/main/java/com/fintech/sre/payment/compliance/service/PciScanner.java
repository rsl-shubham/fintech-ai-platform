package com.fintech.sre.payment.compliance.service;

import com.fintech.sre.payment.service.PanGuardrail;
import org.springframework.stereotype.Component;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Detects and redacts unmasked Luhn-valid payment card numbers (PANs)
 * in payloads and logs for PCI-DSS compliance auditing.
 */
@Component
public class PciScanner {

    private static final Pattern PAN_CANDIDATE = Pattern.compile(
            "(?<![0-9a-fA-F-])(?:\\d[ -]?){12,18}\\d(?![0-9a-fA-F-])"
    );

    public record ScanResult(int findingsCount, String redactedText) {
    }

    public ScanResult scanAndRedact(String input) {
        if (input == null || input.isBlank()) {
            return new ScanResult(0, "");
        }

        Matcher matcher = PAN_CANDIDATE.matcher(input);
        StringBuilder sb = new StringBuilder();
        int count = 0;

        while (matcher.find()) {
            String raw = matcher.group();
            String digits = raw.replaceAll("[\\s-]", "");
            if (digits.length() >= 13 && digits.length() <= 19 && PanGuardrail.passesLuhn(digits)) {
                count++;
                matcher.appendReplacement(sb, "<PAN_REDACTED>");
            } else {
                matcher.appendReplacement(sb, Matcher.quoteReplacement(raw));
            }
        }
        matcher.appendTail(sb);
        return new ScanResult(count, sb.toString());
    }
}
