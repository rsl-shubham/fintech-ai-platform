# Kafka DLQ Pileup — Clearing Messages Failing

## Description
clearing-service reads settlement messages from the Kafka topic `clearing.outbound`. When it cannot process a message, it moves it to `clearing.dlq`, the dead letter queue (DLQ). It then saves a copy in the table `clearing.dlq_records`.

A DLQ pileup means several messages are failing. The merchant payouts in those messages have not been sent to the bank.

## Symptoms
- The `ClearingDlqPileup` alert fires and `fintech_clearing_dlq_routed_total` goes up.
- `GET /api/v1/clearing/failed` returns a growing list.
- clearing-service logs show `Routing poison message to clearing.dlq key=... reason=...`.
- No new rows appear in `clearing.clearing_batches` for the affected settlements.

## Root Cause
The reason in the clearing-service log shows why a message went to the DLQ:
- `Malformed clearing.outbound payload: ...` — the message is not valid JSON, **or any other error happened**. This includes ledger-service being down or slow, so a healthy message can also land in the DLQ.
- `Missing mandatory clearing.outbound fields` — `batchId`, `merchantId`, `currency` or `netPayoutMinor` is missing.
- `Invalid non-positive netPayoutMinor` — the payout amount is zero or negative.
- `Settlement batch failed ledger reconciliation` — ledger-service says the batch does not balance.

## Diagnosis Steps
To find why clearing messages go to the DLQ:
1. Read the real reason in Loki: `{service="clearing-service"} |= "Routing poison message"`.
2. Do not rely on `error_reason` in the database. The code always saves the text `Routed to clearing.dlq` there.
3. List the failed messages and their content:
   ```sql
   SELECT created_at, message_key, left(raw_payload, 200) AS payload
   FROM clearing.dlq_records WHERE status = 'PENDING_REVIEW'
   ORDER BY created_at DESC LIMIT 20;
   ```
4. Check if ledger-service was down at that time: look for a `ServiceDown` alert, and for `Downstream REST reconciliation call to ledger-service failed` in the log.
5. If the message format is wrong, check if ledger-service was deployed recently.

## Fix
To recover from a clearing DLQ pileup:
1. **Immediate**: Fix the cause first. Start ledger-service if it is down, or roll back a bad ledger-service release.
2. **Send the messages again**: There is no automatic replay. After a human approves, check that no row exists in `clearing.clearing_batches` with `msg_id` equal to `PACS008-` plus the first 8 characters of the batch ID. Then start a producer and paste the original `raw_payload` as one line:
   ```
   docker exec -it fintech-kafka /opt/kafka/bin/kafka-console-producer.sh --bootstrap-server localhost:9092 --topic clearing.outbound
   ```
3. **If the message itself is wrong**: Do not send it again. Correct the settlement in ledger-service.
4. **Long-term**: Retry when ledger-service is unavailable instead of using the DLQ at once. Save the real reason in `error_reason`.

## Related Alerts
- `ClearingDlqPileup` — at least one more message went to the DLQ in the last 5 minutes. The very first one after a restart may not fire it.
- `ServiceDown` — if it fired for ledger-service (port 8082), that is the likely cause.
- `Iso20022RejectionSpike` is a different problem: the bank format check rejected a batch. Those do not go to the DLQ.

## Affected Services
- clearing-service (port 8083) — cannot process the failed messages, but continues with the next ones.
- ledger-service (port 8082) — sends the messages, and is called to check each settlement batch.
- Merchants — their payouts wait until the messages are handled.
