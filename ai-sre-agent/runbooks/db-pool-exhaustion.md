# Database Connection Pool Exhaustion — HikariCP

## Description
Each Java service keeps a pool of database connections, managed by HikariCP. When every connection is busy, new requests must wait. In this project the pool holds 15 connections and a request waits at most 3 seconds (3000 ms). After that the request fails, normally with HTTP 500.

This is different from PostgreSQL itself running out of connections (SQLSTATE 53300, `too many clients already`). PostgreSQL allows 80 connections here, and the three pools together use up to 45.

## Symptoms
- Logs show `Connection is not available, request timed out after 3000ms`.
- The `HikariPoolExhaustionPending` alert fires: more than 3 requests were waiting for a connection for 30 seconds.
- In Prometheus, `hikaricp_connections_active` reaches `hikaricp_connections_max` (15).
- Requests take about 3 seconds longer, then return HTTP 500. `HighHttp5xxRate` may also fire.

## Root Cause
All database pool connections are busy and are not returned fast enough. Likely causes in this project:
- **A slow call to another service.** A refund in payment-service keeps its database connection while it waits for ledger-service (up to 5 seconds to read). Settlement runs and clearing messages do the same with their calls.
- **A lock in PostgreSQL.** A forgotten open transaction or a schema change blocks other queries.
- **A slow query**, for example because an index is missing.
- **More traffic** than 15 connections can serve.

## Diagnosis Steps
To find what is using the database connection pool:
1. In Prometheus, check `hikaricp_connections_pending`, `hikaricp_connections_active` and `hikaricp_connections_max` by `application`.
2. See what the connections are doing:
   ```sql
   SELECT pid, client_addr, state, wait_event_type, now() - query_start AS running_for, left(query, 80) AS query
   FROM pg_stat_activity
   WHERE datname = 'fintech' AND state <> 'idle'
   ORDER BY query_start;
   ```
3. `state = 'idle in transaction'` means a transaction was opened and not finished.
4. `wait_event_type = 'Lock'` means the query is blocked. Find the blocker with `SELECT pid, pg_blocking_pids(pid) FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid)) > 0;`
5. Check for slow calls between services: search Loki for `Downstream REST call`.

Run these with `docker exec -it fintech-postgres psql -U sre_readonly -d fintech`.

## Fix
To recover from database pool exhaustion:
1. **Immediate**: After a human approves, end the session that blocks the others. This needs the `fintech` user, because `sre_readonly` cannot do it. The blocked transaction is rolled back.
   ```
   docker exec -it fintech-postgres psql -U fintech -d fintech -c "SELECT pg_terminate_backend(<pid>);"
   ```
2. **If another service is slow**: Fix that service first. The pool recovers by itself when calls finish.
3. **Short-term**: Add `HIKARI_MAX_POOL_SIZE: 20` under `environment` for the service in `docker-compose.yml`, then run `docker compose --profile target up -d payment-service`. Keep the total of all three pools well below 80.
4. **Long-term**: Do not hold a database transaction open while calling another service. Add missing indexes and an `idle_in_transaction_session_timeout` in PostgreSQL.

## Related Alerts
- `HikariPoolExhaustionPending` — more than 3 requests waiting for a connection for 30 seconds.
- `HighHttp5xxRate` — may follow, because requests that cannot get a connection return HTTP 500.

## Affected Services
Each service has its own database pool of 15 connections:
- payment-service — schemas `payment` and `compliance`.
- ledger-service — schema `ledger`.
- clearing-service — schema `clearing`.
