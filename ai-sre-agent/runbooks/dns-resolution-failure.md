# DNS Resolution Failure Between Containers

## Description
Inside Docker, services find each other by name, such as `postgres`, `kafka`, `redis` and `ledger-service`. Docker runs a small DNS server that turns these names into addresses. When a name cannot be found, the service cannot connect, even if the other container is healthy.

Nginx, Prometheus and Alertmanager work differently. They reach the services through the name `host.docker.internal`.

## Symptoms
- Logs show `java.net.UnknownHostException: postgres` or the name of another service.
- A service fails at startup because it cannot find the database host.
- Refunds or settlement runs return `503 DOWNSTREAM_UNAVAILABLE`, although the other service is healthy.
- Prometheus shows all three services as down while `docker ps` shows them running. This points to `host.docker.internal`.

## Root Cause
A container name cannot be resolved. Common causes:
- The host name in a setting is wrong, for example `DB_URL` with `localhost`. Inside a container, `localhost` means the container itself.
- The target container is stopped. Docker removes the name of a stopped container.
- The container is not on the shared `fintech-network`.
- The Docker DNS server has a problem after the computer slept or changed network.

## Diagnosis Steps
To check DNS between the containers:
1. Look up the names from inside a service:
   ```
   docker exec fintech-payment-service getent hosts postgres redis kafka ledger-service
   ```
   Each running container should be listed with an address.
2. Check that the target is running: `docker ps --format "{{.Names}}: {{.Status}}"`.
3. Check that all containers are on the same network:
   ```
   docker network ls --filter name=fintech-network
   docker network inspect <network-name> --format='{{range .Containers}}{{.Name}} {{end}}'
   ```
4. Check the configured names: `docker exec fintech-payment-service printenv DB_URL REDIS_HOST KAFKA_SERVERS LEDGER_SERVICE_URL`.

## Fix
To restore DNS resolution between containers:
1. **If the target container is stopped**: Start it, for example `docker start fintech-postgres`. Its name works again at once.
2. **If a host name is wrong**: Correct it in `docker-compose.yml`, then run `docker compose --profile target up -d payment-service`. A plain `docker compose restart` does not load the new value.
3. **If the network is broken**: Restart Docker Desktop. Then start the containers again, because there is no restart policy:
   ```
   docker compose --profile target --profile observability up -d
   ```
4. Do not write fixed IP addresses in the configuration. They change when containers are recreated.

## Related Alerts
- `ServiceDown` — fires if a service stops, or if Prometheus cannot resolve `host.docker.internal`.
- `HighHttp5xxRate` — fires if calls fail because a name cannot be found.
- There is no alert for DNS itself.

## Affected Services
- payment-service — needs `postgres`, `redis`, `kafka` and `ledger-service`.
- ledger-service — needs `postgres`, `kafka` and `payment-service`.
- clearing-service — needs `postgres`, `kafka` and `ledger-service`.
