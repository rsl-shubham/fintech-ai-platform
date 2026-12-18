# Unhealthy or Flapping Health Checks

## Description
Docker checks each Java service every 10 seconds by calling `/actuator/health`. A container is marked `unhealthy` after 24 failed checks in a row, which takes about 4 minutes. The first 60 seconds after a start are not counted.

`Flapping` means the state changes back and forth between healthy and unhealthy. Docker Compose only marks the container. It does **not** restart an unhealthy container.

## Symptoms
- `docker ps` shows `(unhealthy)` for a service that is still running.
- `/actuator/health` returns HTTP 503 and `DOWN`.
- `docker compose up` waits or fails with `dependency failed to start`, because PostgreSQL, Redis or Kafka is not healthy yet.
- The `ServiceDown` alert may not fire, because Prometheus uses a different address, `/actuator/prometheus`.

## Root Cause
The health check fails because something the service needs is not working, or the service is too slow to answer:
- `db` is down: PostgreSQL cannot be reached, or the connection pool is full.
- `redis` is down. This check exists only in payment-service.
- `diskSpace` is down: almost no disk space is left.
- The service needs more than 10 seconds to answer, for example because of memory pressure.

Kafka and the other Java services are not part of this health check. A service can be `healthy` while Kafka is down.

## Diagnosis Steps
To find which health check fails:
1. See the state of each part:
   ```
   curl -s http://localhost:8081/actuator/health | python3 -m json.tool
   ```
2. See the results of the last checks:
   ```
   docker inspect fintech-payment-service --format='{{json .State.Health}}' | python3 -m json.tool
   ```
3. See if the container really restarted or only changed state:
   ```
   docker inspect fintech-payment-service --format='Started={{.State.StartedAt}} Restarts={{.RestartCount}} Exit={{.State.ExitCode}}'
   ```
4. If `db` is down, check `hikaricp_connections_pending` and `docker ps --filter name=fintech-postgres`.

## Fix
To fix an unhealthy or flapping service:
1. **Immediate**: Repair the part that shows `DOWN`. For example, start Redis with `docker start fintech-redis`. The service becomes healthy by itself after the next successful check.
2. **If the service itself is stuck**: `docker restart fintech-payment-service`.
3. **If startup is slow**: Raise `start_period: 60s` for the service in `docker-compose.yml`, then run `docker compose --profile target up -d payment-service`.
4. **Do not** remove checks only to make the container look healthy. That hides the real problem.
5. **Long-term**: Add an alert for unhealthy containers, and decide if a restart policy is wanted. A restart policy restarts stopped containers, not unhealthy ones.

## Related Alerts
- There is no alert for unhealthy or flapping containers.
- `ServiceDown` — fires if the service does not answer Prometheus for 30 seconds.
- `HikariPoolExhaustionPending` — may explain a failing `db` check.

## Affected Services
- payment-service (port 8081) — checks the database, Redis and disk space.
- ledger-service (port 8082) and clearing-service (port 8083) — check the database and disk space.
- `fintech-postgres`, `fintech-redis` and `fintech-kafka` have their own checks. The Java services wait for them at startup.
