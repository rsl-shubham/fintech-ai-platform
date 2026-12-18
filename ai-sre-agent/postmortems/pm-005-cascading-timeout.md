# Post-Mortem: A Table Lock in the Ledger Broke Refunds and Clearing

**Incident ID:** PM-005
**Date:** 2024-12-01

## Incident Summary
Simulated incident, written as training data for the AI SRE project.

PM-005, December 1, 2024, 35 minutes plus cleanup, severity P1. A manual schema change locked the table `ledger.ledger_entries`. ledger-service stopped answering. Refunds in payment-service failed, and clearing-service sent healthy settlements to the dead letter queue (DLQ).

## Timeline
Timeout cascade from the ledger lock, all times in UTC:
- **09:15** — An engineer runs `ALTER TABLE ledger.ledger_entries ...` by hand. It waits for a long report query. All other queries on the table now wait behind it.
- **09:16** — All 15 database connections of ledger-service are busy.
- **09:17** — `HikariPoolExhaustionPending` fires for ledger-service.
- **09:18** — Refunds return 503 `DOWNSTREAM_UNAVAILABLE` after 5 seconds. `HighHttp5xxRate` fires for payment-service.
- **09:19** — `ClearingDlqPileup` fires. clearing-service cannot check settlements with ledger-service.
- **09:40** — The engineer sorts the alerts by time and sees that ledger-service was first.
- **09:47** — `pg_blocking_pids` shows the report query and the waiting `ALTER TABLE`.
- **09:50** — Both sessions are ended. ledger-service recovers within a minute.
- **11:10** — The last of 14 settlements from the DLQ has been sent again by hand.

## Root Cause Analysis
`ALTER TABLE` needs a full lock on the table. While it waited for the report query, it also blocked every new read and write. ledger-service used up its database connections, and the services that call it failed too.

clearing-service does not retry. Any failed call to ledger-service sends the message to `clearing.dlq`, even when the message is correct.

## Impact
- Refunds and settlement runs failed for 35 minutes.
- New payments and captures still worked.
- 14 merchant payouts were delayed by up to 2 hours, because they had to be sent again by hand.
- No payment or ledger data was lost.

## Resolution
The report query and the schema change were stopped with `pg_terminate_backend`. The 14 DLQ messages were checked against `clearing.clearing_batches` and sent to `clearing.outbound` again. The schema change was done later through a Flyway migration, with `lock_timeout` set.

## Lessons Learned
From the timeout cascade:
- Three alerts had one cause. The first alert showed the right place.
- When the service is healthy again, the incident is not finished. Check the DLQ too.
- `ServiceDown` did not fire, because ledger-service was still running.

## Action Items
1. Change database tables only with Flyway migrations, and set `lock_timeout`.
2. Retry in clearing-service before a message goes to the DLQ.
3. Add a circuit breaker to calls between services.
4. Create a tool to send DLQ messages again safely.
