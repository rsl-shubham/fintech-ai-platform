# Ledger Imbalance — Debits Not Equal to Credits

## Description
ledger-service uses double-entry bookkeeping: for every transaction, total debits must equal total credits. If they differ, it rejects the whole request with HTTP 422 and error `LEDGER_IMBALANCE`. Nothing is saved.

So the `LedgerImbalanceDetected` alert means a bad request was blocked. It does not mean that saved ledger data is wrong.

## Symptoms
- `POST /api/v1/ledger/entries` returns HTTP 422 with `"error": "LEDGER_IMBALANCE"`. The message looks like `Double-entry imbalance for transactionId=...: debits=5000, credits=4500`.
- The counter `fintech_ledger_imbalance_rejected_total` goes up and the `LedgerImbalanceDetected` alert fires.
- `GET /api/v1/ledger/reconcile` still returns `"balanced": true`, because the bad entries were never saved.

## Root Cause
Someone sent journal lines to `POST /api/v1/ledger/entries` where debits and credits do not match. Common causes:
- The caller calculated a fee, tax or split and rounded it differently on each side.
- The caller left out one line, such as the platform fee.
- A manual or test request used wrong amounts.

The built-in flows cannot cause a ledger imbalance in normal use. A captured payment posts the same amount on both sides. A settlement calculates the payout as gross minus fee, so rounding always balances.

## Diagnosis Steps
To investigate a ledger imbalance:
1. Check how many requests were rejected: `increase(fintech_ledger_imbalance_rejected_total[5m])`.
2. Get the response body from the caller. It contains the transaction ID and both totals. ledger-service does **not** write rejected imbalances to its log, so a Loki search in ledger-service finds nothing.
3. Compare the two totals. A difference of 1 usually means rounding. A larger difference usually means a missing line.
4. Confirm that the transaction was not saved. This should return an empty list:
   ```
   curl -s http://localhost:8082/api/v1/ledger/transactions/<transaction-id>
   ```
5. Confirm that saved data is balanced:
   ```
   curl -s http://localhost:8082/api/v1/ledger/reconcile
   ```

## Fix
To resolve a ledger imbalance:
1. **Immediate**: No ledger data needs repair, because the bad entry was rejected. Ask the caller to correct the amounts and send the request again. The same `transactionId` can be used, because nothing was saved.
2. **If `reconcile` returns `"balanced": false`**: This is serious and different. Stop manual postings and ask an engineer to investigate, because data was changed outside the service.
3. **Long-term**: In the calling code, calculate one side as total minus the other parts. Check that both sides match before sending.
4. **Better monitoring**: Add a warning log line in ledger-service when an imbalance is rejected. Today only the counter and the response show it.

## Related Alerts
- `LedgerImbalanceDetected` — the number of rejected requests went up in the last 5 minutes.

The counter appears in Prometheus only after the first rejection since the service started. Because of this, a single first rejection may not fire the alert, but the next one will.

## Affected Services
- ledger-service (port 8082) — rejects the request. It keeps working normally for other requests.
- The caller that sent the unbalanced entry — its posting is missing until it is corrected.
- payment-service and clearing-service are not affected by a rejected entry.
