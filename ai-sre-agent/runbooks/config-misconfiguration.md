# Wrong Configuration After a Deploy

## Description
A service was started with a wrong or missing setting. The code is fine, but it was given a bad value. Settings come from `.env`, from `environment` in `docker-compose.yml`, and from default values in each `application.yaml`.

## Symptoms
- **Wrong database setting**: the service stops during startup, because it must connect to PostgreSQL and check its tables first. The container shows `Exited (1)` and `ServiceDown` fires.
- **Wrong Redis setting**: payment-service starts, but new authorizations return HTTP 500.
- **Wrong Kafka setting**: the service starts, but `Outbox publish failed` appears in the logs.
- **Wrong service URL**: refunds or settlement runs return `503 DOWNSTREAM_UNAVAILABLE`.
- The problem began exactly when the container was created.

## Root Cause
A configuration value is wrong, missing or not loaded. Common causes:
- `localhost` is used inside Docker. Inside a container it means the container itself. Use `postgres`, `redis`, `kafka:29092`, `payment-service` or `ledger-service`.
- The setting was changed, but the container was only restarted. `docker compose restart` does not load new values.
- `POSTGRES_PASSWORD` was changed in `.env` after the database was first created. PostgreSQL keeps the old password in its data volume, so login fails.
- A variable was added to `.env`, but not passed to the service in `docker-compose.yml`.

## Diagnosis Steps
To find the wrong configuration value:
1. Read the startup error: `docker logs --tail 80 fintech-payment-service`.
2. See the values the container really has:
   ```
   docker exec fintech-payment-service printenv DB_URL DB_USERNAME REDIS_HOST KAFKA_SERVERS LEDGER_SERVICE_URL
   ```
   If the container is stopped, use `docker inspect fintech-payment-service --format='{{json .Config.Env}}'`. This output includes the password, so do not share it.
3. See what Docker Compose would use now:
   ```
   docker compose --profile target config payment-service
   ```
4. See what changed: `git log -3 --stat -- docker-compose.yml` and `git diff HEAD~1 -- docker-compose.yml`. The `.env` file is not in Git, so compare it with `.env.example`.

## Fix
To correct a wrong configuration value:
1. **Immediate**: Correct the value in `.env` or `docker-compose.yml`. Then recreate the container so that it loads the new value:
   ```
   docker compose --profile target up -d payment-service
   ```
2. **Check**: `curl -fsS http://localhost:8081/actuator/health` should show `UP`, including `db` and `redis`.
3. **If the database password does not match**: Put the old password back in `.env`, or change it inside PostgreSQL with `ALTER USER`. Do not delete the data volume.
4. **Long-term**: Run `docker compose --profile target config -q` before each deploy, and review changes to configuration files like code.

## Related Alerts
- `ServiceDown` — the service could not start with the wrong setting.
- `HighHttp5xxRate` — the service runs, but calls that need the wrong setting fail.

## Affected Services
The settings that matter most for each service:
- payment-service — `DB_URL`, `REDIS_HOST`, `KAFKA_SERVERS`, `LEDGER_SERVICE_URL`.
- ledger-service — `DB_URL`, `KAFKA_SERVERS`, `PAYMENT_SERVICE_URL`, `LEDGER_DEFAULT_FEE_BPS`.
- clearing-service — `DB_URL`, `KAFKA_SERVERS`, `LEDGER_SERVICE_URL`.
