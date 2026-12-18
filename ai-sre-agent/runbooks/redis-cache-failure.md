# Redis Failure — New Payments Cannot Be Authorized

## Description
Redis (container `fintech-redis`, port 6379) holds short locks that stop the same payment from being authorized twice at the same moment. Only payment-service uses Redis. It does not store user sessions or cached data.

There is no fallback. When Redis is down, new payment authorizations fail.

## Symptoms
- `POST /api/v1/payments/authorize` returns HTTP 500 for new payments.
- Capture, refund and payment lookup still work, because they do not use Redis.
- Repeating an authorization that already succeeded still works, because it is found in PostgreSQL first.
- payment-service logs show Redis connection errors.
- `http://localhost:8081/actuator/health` returns 503 and shows `redis` as `DOWN`.
- The `HighHttp5xxRate` alert fires for payment-service. `ServiceDown` does not fire, because the service itself is running.

## Root Cause
payment-service cannot reach Redis. Common causes:
- The `fintech-redis` container stopped or was killed. The Compose file has no restart policy, so it stays stopped.
- Redis is frozen or very slow. payment-service waits up to 5 seconds for an answer.
- Wrong `REDIS_HOST` or `REDIS_PORT` in payment-service.
- A Docker network problem.

## Diagnosis Steps
To confirm a Redis failure:
1. Check the container: `docker ps -a --filter name=fintech-redis`.
2. Test Redis. The answer should be `PONG`:
   ```
   docker exec fintech-redis redis-cli ping
   ```
3. Ask payment-service what it sees:
   ```
   curl -s http://localhost:8081/actuator/health
   ```
4. If Redis stopped, check why: `docker inspect fintech-redis --format='OOMKilled={{.State.OOMKilled}} Exit={{.State.ExitCode}}'` and `docker logs --tail 50 fintech-redis`.
5. If Redis works but payment-service cannot reach it, check the settings: `docker exec fintech-payment-service printenv REDIS_HOST REDIS_PORT`. The values should be `redis` and `6379`.

## Fix
To restore Redis and payment authorization:
1. **Immediate**: Start Redis. payment-service reconnects by itself.
   ```
   docker start fintech-redis
   docker exec fintech-redis redis-cli ping
   ```
2. **If the container was removed**: `docker compose --profile infra up -d redis`.
3. **Data loss**: Nothing important is lost. Locks live for 30 seconds at most. The permanent protection against duplicates is the unique `idempotency_key` column in `payment.payments`.
4. **Customers**: Failed authorizations can be repeated safely with the same `Idempotency-Key`.
5. **Long-term**: Add a restart policy for Redis, an alert for Redis being down, and a clear 503 error instead of a 500.

## Related Alerts
- `HighHttp5xxRate` — fires for payment-service when enough authorizations fail.
- There is no alert for Redis itself in `infra/prometheus/alerts.yml`.

## Affected Services
- payment-service (port 8081) — new authorizations fail.
- ledger-service and clearing-service do not use Redis and keep working.
