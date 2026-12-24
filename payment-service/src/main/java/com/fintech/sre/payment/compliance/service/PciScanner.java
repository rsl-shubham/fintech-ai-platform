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
        StringBuilder redactedText = new StringBuilder();
        int findingsCount = 0;

        while (matcher.find()) {
            // The pattern limits candidates to 13–19 digits separated by spaces or hyphens.
            String digits = matcher.group().replace(" ", "").replace("-", "");
            if (PanGuardrail.passesLuhn(digits)) {
                findingsCount++;
                matcher.appendReplacement(redactedText, "<PAN_REDACTED>");
            }
        }
        matcher.appendTail(redactedText);
        return new ScanResult(findingsCount, redactedText.toString());
    }
}
