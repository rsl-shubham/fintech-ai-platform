# Post-Mortem: New Payments Failed While Redis Was Down

**Incident ID:** PM-004
**Date:** 2024-11-18

## Incident Summary
Simulated incident, written as training data for the AI SRE project.

PM-004, November 18, 2024, 25 minutes, severity P1. The Redis container was killed because the Docker host ran out of memory. payment-service needs Redis to authorize payments, so every new payment failed with HTTP 500. Captures and refunds kept working.

## Timeline
Redis outage, all times in UTC:
- **11:00** — The host runs out of memory. Linux kills `fintech-redis` with exit code 137.
- **11:00** — New authorizations start to fail with HTTP 500.
- **11:02** — `HighHttp5xxRate` fires for payment-service.
- **11:06** — The engineer suspects a bad deploy, but the last deploy was 3 days ago.
- **11:15** — `/actuator/health` shows `redis: DOWN`.
- **11:18** — `docker ps -a` shows `fintech-redis` as `Exited (137)`, and `docker inspect` shows `OOMKilled=true`.
- **11:22** — Unused containers are stopped to free memory.
- **11:24** — `docker start fintech-redis`.
- **11:25** — Authorizations work again, without a restart of payment-service.

## Root Cause Analysis
The host had too little memory for all containers, because a load test was running on it. Redis was one of the processes that Linux chose to kill.

The container did not come back, because `docker-compose.yml` has no restart policy. payment-service has no other way to take its lock, so it cannot authorize payments without Redis.

## Impact
- All new authorizations failed for 25 minutes.
- Captures, refunds and payment lookups worked.
- No customer was charged twice. Redis only holds locks for 30 seconds. The permanent check is the unique `idempotency_key` in PostgreSQL.

## Resolution
Memory was freed on the host and the Redis container was started again. payment-service reconnected by itself.

## Lessons Learned
From the Redis outage:
- A 5xx spike is not always a bad deploy. Check `/actuator/health` first. It named the cause directly.
- If authorize fails but capture works, suspect Redis.
- There is no alert for Redis, so the first signal came from payment-service.

## Action Items
1. Add `restart: unless-stopped` for Redis in `docker-compose.yml`.
2. Add an alert for Redis being down.
3. Return a clear 503 error instead of 500 when Redis is not available.
4. Do not run load tests on the same host without checking the memory.
