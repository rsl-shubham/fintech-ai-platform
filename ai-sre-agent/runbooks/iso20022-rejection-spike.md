# ISO 20022 Rejection Spike — AM17 and RR05

## Description
ISO 20022 is the message format that banks use. clearing-service builds a payment message (`pacs.008`) and checks it. If the check fails, the batch is saved as `REJECTED` with a reason code, and the caller gets HTTP 422. The bank is simulated in this project, so the rejection comes from clearing-service itself.

There are two codes:
- `AM17` — the declared total does not match the sum of the transactions.
- `RR05` — the debtor name is missing, or the debtor IBAN is missing or has a wrong format.

## Symptoms
- The `Iso20022RejectionSpike` alert fires: more than 3 rejections with the same code in 5 minutes.
- `POST /api/v1/clearing/send` returns HTTP 422 with `rejectionCode`.
- clearing-service logs show `ISO 20022 pacs.002 rejection msgId=... code=...`.
- Rows with status `REJECTED` appear in `clearing.clearing_batches`.

## Root Cause
The request sent to `POST /api/v1/clearing/send` was wrong:
- `AM17`: the caller calculated the total wrongly, left out a transaction, or rounded amounts.
- `RR05`: the caller sent an empty debtor name, or an IBAN with spaces, small letters or missing characters.

Settlements that arrive through Kafka do not normally cause these rejections. clearing-service fills in the total, the debtor name and the IBAN itself.

## Diagnosis Steps
To investigate ISO 20022 rejections:
1. Count the rejections by code: `sum(increase(fintech_clearing_rejections_total[5m])) by (code)`.
2. List the rejected batches:
   ```sql
   SELECT created_at, msg_id, merchant_id, rejection_code, control_sum, tx_count, debtor_iban, correlation_id
   FROM clearing.clearing_batches WHERE status = 'REJECTED'
   ORDER BY created_at DESC LIMIT 20;
   ```
3. For `AM17`, compare `control_sum` with the amounts in `payload_xml` of the same row.
4. For `RR05`, look at `debtor_iban`. It must start with two capital letters and two digits, with no spaces.
5. Check if all rejections have the same merchant or caller. Use `correlation_id` to find the request in Loki.

## Fix
To resolve ISO 20022 rejections:
1. **Immediate**: Tell the caller which field is wrong. `AM17` means correct the total. `RR05` means correct the debtor name or IBAN.
2. **Send again**: Use a new `msgId`, or leave it empty so that one is created. The rejected batch keeps the old `msgId`, so using it again returns HTTP 409 `DUPLICATE_MSG_ID`.
3. **Rejected batches** stay in the table as a record. They are not repaired or retried automatically.
4. **Long-term**: Check the total and the IBAN in the calling system before sending.

## Related Alerts
- `Iso20022RejectionSpike` — more than 3 rejections with the same code in 5 minutes.
- `ClearingDlqPileup` is a different problem. It is about Kafka messages that could not be processed.

## Affected Services
- clearing-service (port 8083) — rejects the batch and keeps working.
- The system that calls `/api/v1/clearing/send` — must correct its data.
- Merchants in the rejected batch — their payout is not sent until it is corrected.
