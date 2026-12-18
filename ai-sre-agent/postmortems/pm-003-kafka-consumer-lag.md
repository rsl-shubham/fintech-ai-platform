# Post-Mortem: Ledger Fell Behind Because of an Open Database Transaction

**Incident ID:** PM-003
**Date:** 2024-11-02

## Incident Summary
Simulated incident, written as training data for the AI SRE project.

PM-003, November 2, 2024, 4 hours 30 minutes, severity P2. ledger-service stopped processing captured payments, because a forgotten database session held a lock. Kafka consumer lag grew to about 2,400 messages. Customers could still pay, but the ledger was not up to date.

## Timeline
Kafka consumer lag in ledger-service, all times in UTC:
- **04:30** — During maintenance, an engineer starts a transaction in `psql` as the `fintech` user, updates a row in `ledger.accounts`, and leaves the session open.
- **04:31** — ledger-service waits for that row. No new rows are added to `ledger.ledger_entries`.
- **04:36** — The consumer takes too long, and Kafka removes it from `ledger-service-group`. Lag keeps growing. No alert fires.
- **08:20** — Support asks why refund logs show `0 journal entries posted yet`.
- **08:35** — `kafka-consumer-groups.sh` shows a lag of about 2,400 on `payment.captured`.
- **08:45** — `pg_stat_activity` shows a session that is `idle in transaction` for more than 4 hours and blocks ledger-service.
- **08:50** — The session is ended with `pg_terminate_backend`.
- **09:00** — The lag is 0. The ledger is complete.

## Root Cause Analysis
Every captured payment updates the same account row, `CARD_RECEIVABLE:INR`. One open transaction on that row blocks all postings for that currency.

It took hours to notice, because nothing measured it. There is no alert for consumer lag. The `LedgerImbalanceDetected` alert did not fire, because the saved entries were still balanced. They were only incomplete.

## Impact
- Ledger entries for about 2,400 payments were late by up to 4 hours 30 minutes.
- Payments and captures were not affected.
- Refunds still worked, with a warning that no ledger entries were found.
- No entries were lost or saved twice. ledger-service skips a payment that it has already saved.

## Resolution
The blocking database session was ended by the `fintech` user. Its unfinished change was rolled back. ledger-service then processed all waiting messages from Kafka by itself.

## Lessons Learned
From the ledger consumer lag:
- A balanced ledger is not always a complete ledger. Compare the number of captured payments with the number of ledger transactions.
- `idle in transaction` sessions are dangerous, even when they look harmless.
- Kafka kept every message, so no manual repair was needed.
- Use `sre_readonly` for investigations. It cannot lock rows by updating them.

## Action Items
1. Set `idle_in_transaction_session_timeout` in PostgreSQL.
2. Add an alert for Kafka consumer lag on `ledger-service-group`.
3. Add a regular check that every captured payment has ledger entries.
