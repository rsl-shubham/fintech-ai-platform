# Post-Mortem: Payment Service Did Not Start After a Wrong Database Setting

**Incident ID:** PM-002
**Date:** 2024-10-08

## Incident Summary
Simulated incident, written as training data for the AI SRE project.

PM-002, October 8, 2024, 42 minutes, severity P1. A deploy changed the `DB_URL` setting of payment-service to a wrong host name. The service could not reach PostgreSQL and stopped during startup. All payment requests failed with HTTP 503 until the setting was corrected.

## Timeline
Wrong `DB_URL` deploy, all times in UTC:
- **14:30** — payment-service is deployed with `DB_URL` pointing to the host `postgres-staging`.
- **14:31** — The container stops with exit code 1. Nginx starts to return 503 for payments.
- **14:32** — `ServiceDown` fires for port 8081.
- **14:36** — The engineer runs `docker compose restart payment-service`. It fails again.
- **14:45** — `HighHttp5xxRate` fires for ledger-service, because settlement runs return `DOWNSTREAM_UNAVAILABLE`.
- **14:55** — The startup log shows `UnknownHostException: postgres-staging`.
- **15:05** — `DB_URL` is corrected in `docker-compose.yml`, but the engineer only restarts the container. The old value is still used.
- **15:11** — `docker compose --profile target up -d payment-service` recreates the container.
- **15:12** — payment-service is healthy. Payments work again.

## Root Cause Analysis
A staging value was copied into `docker-compose.yml` and nobody noticed it in the review. payment-service checks its database tables at startup, so it cannot start without PostgreSQL.

Fixing it took longer because `restart` does not load new settings. The container must be recreated with `up -d`.

## Impact
- All new payments, captures and refunds failed for 42 minutes.
- Settlement runs in ledger-service failed with 503, because it could not read merchant profiles.
- No data was lost. Clients repeated their requests with the same `Idempotency-Key`, so no customer was charged twice.

## Resolution
The correct `DB_URL` with the host `postgres` was restored, and the container was recreated with `docker compose --profile target up -d payment-service`.

## Lessons Learned
From the wrong database setting in payment-service:
- `ServiceDown` worked well and fired within 2 minutes.
- Read the startup log first. It showed the cause directly, but was opened only after 23 minutes.
- After changing a setting, use `up -d`, not `restart`.
- An alert on ledger-service was only a side effect. The first alert pointed to the real problem.

## Action Items
1. Run `docker compose --profile target config -q` and review the settings before each deploy.
2. Add the difference between `restart` and `up -d` to the runbook `config-misconfiguration.md`.
3. Test `/actuator/health` automatically after each deploy.
