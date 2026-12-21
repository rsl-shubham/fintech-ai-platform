# Timeout Cascade Between Services

## Description
One slow service makes other services slow or failing too. This is called a cascade. In this project the services call each other directly in three places:
- Refund: payment-service calls ledger-service.
- Settlement run: ledger-service calls payment-service.
- Clearing: clearing-service calls ledger-service.

Each call waits up to 2 seconds to connect and 5 seconds for an answer. There are no retries and no circuit breaker.

## Symptoms
- Refunds or settlement runs return HTTP 503 with `DOWNSTREAM_UNAVAILABLE` after about 5 seconds.
- Logs show `Downstream REST call to ledger-service failed` or `Downstream REST call to payment-service failed`.
- Alerts fire for more than one service within a few minutes.
- `fintech_downstream_calls_total{status="error"}` goes up.
- Messages appear in `clearing.dlq` while ledger-service is slow.
- CPU use can be low, because requests are only waiting.

## Root Cause
A cascade starts with one slow part, and spreads because others wait for it:
- PostgreSQL is blocked by a lock or a slow query. All three services share the same database server.
- ledger-service is down, overloaded or has no free database connections.
- While a service waits for another service, it keeps its own database connection busy. With only 15 connections, a few slow calls can use them all.
- clearing-service treats a failed call to ledger-service as a bad message and sends it to the DLQ.

## Diagnosis Steps
To find where a timeout cascade started:
1. See which service calls fail: `sum(rate(fintech_downstream_calls_total{status="error"}[5m])) by (application, target)`. The `target` is the service to check first.
2. Compare the health of all services:
   ```
   for p in 8081 8082 8083; do curl -s -o /dev/null -w "$p: %{http_code} %{time_total}s\n" http://localhost:$p/actuator/health; done
   ```
3. Check the database connection pools: `hikaricp_connections_pending` by `application`.
4. Look for blocked queries in PostgreSQL:
   ```sql
   SELECT pid, pg_blocking_pids(pid) AS blocked_by, now() - query_start AS waiting, left(query, 80) AS query
   FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid)) > 0;
   ```
5. Put the alerts in time order. The first one is usually closest to the cause.

## Fix
To stop a timeout cascade:
1. **Immediate**: Fix the first slow part, not the services that wait for it. They recover by themselves.
2. **If a query blocks the database**: After a human approves, end it as the `fintech` user with `SELECT pg_terminate_backend(<pid>);`.
3. **If ledger-service is stuck**: `docker restart fintech-ledger-service`.
4. **Afterwards**: Check `GET /api/v1/clearing/failed`. Healthy settlements that landed in the DLQ must be sent again by hand. See `kafka-dlq-pileup.md`.
5. **Long-term**: Call other services before opening a database transaction. Add a circuit breaker, and retry clearing messages before using the DLQ.

## Related Alerts
- `HighHttp5xxRate` — fires for the service that waits, because it returns 503.
- `HikariPoolExhaustionPending` — fires when the database connections run out.
- `ClearingDlqPileup` — fires when clearing-service cannot reach ledger-service.
- `ServiceDown` — fires only if a service stops answering Prometheus.

## Affected Services
In a timeout cascade, the effect depends on which service is slow:
- ledger-service slow — refunds in payment-service fail, and clearing messages go to the DLQ.
- payment-service slow — settlement runs in ledger-service fail.
- clearing-service slow — no other service waits for it. Messages wait in Kafka.
- PostgreSQL slow — all three services are affected.
