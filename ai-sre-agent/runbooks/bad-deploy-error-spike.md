# Bad Deploy — HTTP 5xx Error Rate Spike

## Description
After a new version of a service is deployed, more than 5% of its requests return HTTP 5xx errors. The new code or its configuration is the likely cause.

## Symptoms
- The `HighHttp5xxRate` alert fires for one `application`, soon after a deploy.
- New exceptions or stack traces appear in the Loki logs.
- `/actuator/health` can still return 200, because it does not test every feature.
- Only some operations fail. For example, authorize works but refund fails.
- If the new version cannot start at all, the container exits and `ServiceDown` fires instead.

## Root Cause
Something in the new deploy is wrong. Common causes:
- A bug in a new code path, such as a null pointer exception.
- A database migration that does not match the code. The services check tables at startup and stop if they do not match.
- A wrong or missing environment variable.
- A changed REST response or Kafka message that another service does not understand.

Not every 5xx spike is a bad deploy. If Redis, PostgreSQL or another service is down, the same alert fires without a deploy.

## Diagnosis Steps
To check if a bad deploy caused the error spike:
1. Find the failing service and endpoint in Prometheus: `sum(rate(http_server_requests_seconds_count{status=~"5.."}[1m])) by (application, uri, status)`.
2. See when the container was created and compare it with the start of the errors:
   ```
   docker inspect fintech-payment-service --format='{{.Created}}'
   git log --oneline -5
   ```
3. Read the errors in Loki: `{service="payment-service"} |= "ERROR"`.
4. Look at the status code. `503 DOWNSTREAM_UNAVAILABLE` means another service is the problem, not this deploy. `500` usually means an error in this service.
5. Check the migrations: `SELECT version, description, success FROM payment.flyway_schema_history ORDER BY installed_rank DESC LIMIT 3;`

## Fix
To roll back a bad deploy:
1. **Immediate**: Go back to the last good commit, build the JAR, then rebuild the container. The Dockerfile copies a JAR that is already built, so `--build` alone would package the bad version again.
   ```
   git checkout <last-good-commit>
   ./gradlew :payment-service:bootJar --no-daemon
   docker compose --profile target up -d --build payment-service
   ```
2. **If the deploy included a database migration**: Ask an engineer before rolling back. The old code may not work with the new tables.
3. **Check**: The 5xx rate should fall within a few minutes, and `curl http://localhost:8081/actuator/health` should return `UP`.
4. **Long-term**: Add a test for the failing case, and run `./gradlew clean build` before each deploy.

## Related Alerts
- `HighHttp5xxRate` — more than 5% of requests return 5xx for 1 minute.
- `ServiceDown` — fires if the new version crashes or does not start.
- `HikariPoolExhaustionPending` — may follow if the new code holds database connections too long.

## Affected Services
- The service that was deployed: payment-service, ledger-service or clearing-service.
- Services that call it. Refunds need ledger-service, settlement runs need payment-service, and clearing needs ledger-service.
