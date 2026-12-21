# Disk Space Full

## Description
The disk used by Docker has no free space. All containers share it, so many things can fail at once: PostgreSQL cannot save data, Kafka can stop, and logs and metrics are lost.

On a Mac or Windows computer, Docker Desktop has its own virtual disk. It can be full even when the computer still has free space.

## Symptoms
- Logs or Docker show `No space left on device`.
- PostgreSQL shows `could not extend file` errors, and payments return HTTP 500.
- The `fintech-kafka` container stops.
- Grafana charts show gaps, and new logs do not reach Loki.
- Docker cannot build images or start containers.

## Root Cause
Something used all the Docker disk space. Likely causes in this project:
- **Old images and build cache**, because images are rebuilt with `--build`.
- **Loki logs**. No retention time is set in `infra/loki/loki-config.yml`, so logs are kept forever.
- **Container log files**. Docker does not limit their size in this setup.
- **PostgreSQL data** that grows with traffic.
- **Prometheus data**. It is kept for 15 days by default.

## Diagnosis Steps
To find what filled the disk:
1. See what Docker uses in total: `docker system df`.
2. See the size of each volume and image: `docker system df -v`. The data volumes end with `postgres-data`, `loki-data`, `prometheus-data` and `grafana-data`.
3. Check free space as PostgreSQL sees it:
   ```
   docker exec fintech-postgres df -h /var/lib/postgresql/data
   ```
4. Find the largest database tables:
   ```sql
   SELECT schemaname, relname, pg_size_pretty(pg_total_relation_size(relid)) AS size
   FROM pg_catalog.pg_statio_user_tables
   ORDER BY pg_total_relation_size(relid) DESC LIMIT 10;
   ```

## Fix
To free disk space safely:
1. **Immediate**: Remove the build cache and unused image layers. This does not touch data.
   ```
   docker builder prune -f
   docker image prune -f
   ```
2. **Warning**: Do not run `docker system prune --volumes`, `docker volume prune` or `docker compose down -v` to free space. They can delete the PostgreSQL data, including payments and the ledger.
3. **If that is not enough**: Increase the disk size in the Docker Desktop settings.
4. **Start what stopped**: `docker compose --profile target --profile observability up -d`. Then check the health of each service.
5. **Long-term**: Set a retention time in Loki, limit container logs with the `max-size` and `max-file` logging options, and add a disk space alert.

## Related Alerts
- There is no disk space alert in `infra/prometheus/alerts.yml`.
- `HighHttp5xxRate` — may fire when database writes fail.
- `ServiceDown` — may fire if a service stops.

## Affected Services
A full disk affects everything that runs in Docker:
- PostgreSQL — all three services depend on it to save data.
- Kafka — events wait in the `outbox_events` tables until it is back.
- Loki and Prometheus — evidence about the incident may be missing.
