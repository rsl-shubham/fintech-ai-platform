# PCI Violation — Unmasked Card Number Detected

## Description
A PAN is the full number on a payment card. PCI-DSS, the card security standard, does not allow it to be stored or logged in plain text. payment-service has a scanner that looks for full card numbers in text. When it finds one, the `PciPanViolationDetected` alert fires.

Treat this alert as a security incident, even if only one card number was found.

## Symptoms
- The `PciPanViolationDetected` alert fires and `fintech_compliance_pci_violations_total` goes up.
- payment-service logs show `PCI-DSS violation detected in source=... findings=...`.
- `GET /api/v1/compliance/pci-scan` returns `VIOLATIONS_DETECTED`.
- New rows with status `VIOLATION` appear in `compliance.pci_audit_scans`.

## Root Cause
Text that contains a full card number was sent to the scanner. It can arrive in two ways:
- Someone called `POST /api/v1/compliance/pci-scan` with text, such as a log extract, that contains a card number.
- A risk check received a card number in its data. The payment risk decision is then `BLOCK`.

The real problem is in the system that produced the text. Often a client sends card numbers instead of tokens, or a program writes them to its log.

A card number sent as `cardToken` to `/api/v1/payments/authorize` is rejected earlier, with HTTP 400 and `PCI_RAW_PAN_REJECTED`. That is counted in `fintech_payments_pan_rejected_total` and does not fire this alert.

## Diagnosis Steps
To find where the card number came from:
1. List the recent violations. Stored text is already masked as `<PAN_REDACTED>`, so it is safe to read:
   ```sql
   SELECT created_at, scanned_target, findings_count, left(details, 200) AS details
   FROM compliance.pci_audit_scans WHERE status = 'VIOLATION'
   ORDER BY created_at DESC LIMIT 20;
   ```
2. `scanned_target` shows the source. `risk-screen:<merchant>` means it came from a risk check for that merchant.
3. Check if clients also send card numbers as tokens: `increase(fintech_payments_pan_rejected_total[1h])`.
4. Check if this was only a test. The number `4111 1111 1111 1111` is a well-known test card, but stored text is masked, so ask the person who ran the scan.

## Fix
To handle an unmasked card number (PAN):
1. **Immediate**: Tell the security or compliance owner. Do not copy the card number into chat, tickets or an AI prompt.
2. **Stop the source**: Find the client or program that sends the card number, and stop it or correct it. It must send a token, such as `tok_visa_4242`.
3. **Clean up**: With the security owner, find other places where the original text was stored, such as source logs and Loki. Remove it following your company rules.
4. **Long-term**: Mask card numbers before they are logged, and run the scan on log samples regularly.

## Related Alerts
- `PciPanViolationDetected` — the number of violations went up in the last 5 minutes. The very first violation after a restart may not fire it, so also check the audit table.

## Affected Services
- payment-service (port 8081) — runs the scanner. It keeps working normally.
- The client or system that produced the text — this is where the fix is needed.
- ledger-service and clearing-service do not handle card numbers.
