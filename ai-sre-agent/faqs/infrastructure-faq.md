# Infrastructure — Common Errors and Quick Fixes

## Q: Which containers and ports does the platform use?
- `fintech-nginx-edge` — port 80, the entry point for all API calls.
- `fintech-payment-service` — port 8081.
- `fintech-ledger-service` — port 8082.
- `fintech-clearing-service` — port 8083.
- `fintech-postgres` — port 5433 on the computer, 5432 inside Docker.
- `fintech-redis` — port 6379.
- `fintech-kafka` — port 9092 on the computer, 29092 inside Docker.
- `fintech-prometheus` — port 9090. `fintech-alertmanager` — port 9093.
- `fintech-loki` — port 3100. `fintech-grafana` — port 3000.
- `fintech-alloy` — collects the logs and sends them to Loki.

## Q: Should I use the container name or the service name in a command?
It depends on the command:
- `docker` commands (`logs`, `exec`, `inspect`, `restart`) need the container name, such as `fintech-payment-service`.
- `docker compose` commands need the service name, such as `payment-service`.
- Loki searches use the service name: `{service="payment-service"}`.

Most Compose commands also need a profile, for example `docker compose --profile target up -d payment-service`.

## Q: Docker says "port is already allocated". How do I fix it?
Another program or container uses the same port.
1. Find it: `lsof -i :8081`
2. If it is an old container, see `docker ps` and stop that one.
3. If it is another program, stop it.

PostgreSQL and Nginx ports can be changed in `.env` with `POSTGRES_HOST_PORT` and `EDGE_PORT`.

## Q: PostgreSQL says "too many clients already". What do I do?
PostgreSQL allows 80 connections in this project. The three services use up to 15 each, so 45 in total. Something else is using the rest.
1. See who is connected:
   ```sql
   SELECT usename, client_addr, application_name, state, count(*)
   FROM pg_stat_activity GROUP BY 1, 2, 3, 4 ORDER BY 5 DESC;
   ```
2. Close tools and scripts that you do not need.
3. If the pool size was raised, check that the sum of all pools stays well below 80.
4. To allow more, change `max_connections=80` in `docker-compose.yml` and recreate PostgreSQL. This interrupts all services.

## Q: Kafka consumer lag keeps growing. How do I check it?
Lag means messages arrive faster than they are handled.
```
docker exec fintech-kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 --describe --all-groups
```
The groups are `payment-compliance-group`, `ledger-service-group`, `clearing-service-group` and `clearing-service-group-dlq`. If one group has a growing `LAG`, check that service: is it running, does it log errors, and is its database blocked? There is no alert for lag.

## Q: A container stopped. How do I find out why?
Check its exit code:
```
docker inspect fintech-ledger-service --format='Exit={{.State.ExitCode}} OOMKilled={{.State.OOMKilled}} Finished={{.State.FinishedAt}}'
```
- `0` or `143` — it was stopped normally.
- `1` — the application failed. Read `docker logs --tail 100 fintech-ledger-service`.
- `137` — it was killed. If `OOMKilled` is true, memory ran out. See `oom-kill.md`.

Containers do not restart by themselves, because no restart policy is set. Start it with `docker start fintech-ledger-service`.

## Q: Prometheus shows no data for a service. What is wrong?
1. Open `http://localhost:9090/targets` and look at the job `fintech-microservices`.
2. Test the address: `curl -s http://localhost:8081/actuator/prometheus | head`
3. Prometheus reaches the services through `host.docker.internal`, so ports 8081 to 8083 must be open on your computer. Do not change the targets to `localhost`.
4. Some counters, such as `fintech_ledger_imbalance_rejected_total`, appear only after the event happens for the first time.

## Q: Which alerts exist?
There are 8 alerts in `infra/prometheus/alerts.yml`:
- `ServiceDown`, `HighHttp5xxRate`, `HikariPoolExhaustionPending`, `HighJvmHeapUsage`
- `LedgerImbalanceDetected`, `Iso20022RejectionSpike`, `ClearingDlqPileup`, `PciPanViolationDetected`

There are no alerts for Redis, Kafka, PostgreSQL, Nginx, disk space or certificates. See the active alerts at `http://localhost:9090/alerts`.

## Q: How do I check all services at once?
```
docker ps -a --filter name=fintech --format "{{.Names}}: {{.Status}}"
for p in 8081 8082 8083; do curl -s -o /dev/null -w "$p: %{http_code}\n" http://localhost:$p/actuator/health; done
docker exec fintech-postgres pg_isready -U fintech
docker exec fintech-redis redis-cli ping
curl -fsS http://localhost/nginx-health
```

## Q: How do I connect to PostgreSQL to investigate a problem?
Use the read-only user, so that you cannot change data by mistake:
```
docker exec -it fintech-postgres psql -U sre_readonly -d fintech
```
From your computer: `psql -h localhost -p 5433 -U sre_readonly -d fintech`.

To see the queries of other users in `pg_stat_activity`, `sre_readonly` needs the role `pg_read_all_stats`. New databases get it from `init.sql`. An older database needs it once: `GRANT pg_read_all_stats TO sre_readonly;` as the `fintech` user.

## Q: I changed a setting, but nothing happened. Why?
`docker compose restart` and `docker restart` keep the old settings. Recreate the container instead:
```
docker compose --profile target up -d payment-service
```
If you changed Java code, build the JAR first with `./gradlew :payment-service:bootJar`, then add `--build` to the command above.

## Q: Which Docker commands can delete data?
- `docker compose down -v` deletes all volumes: payments, ledger, logs and dashboards.
- `docker system prune --volumes` and `docker volume prune` can delete volumes that are not in use.
- `docker compose down` without `-v` keeps PostgreSQL data, but deletes all Kafka messages, because Kafka has no volume.

To pause everything safely, use `docker compose --profile target --profile observability stop`.

## Q: Does the platform use HTTPS or certificates?
No. Nginx listens on port 80 with plain HTTP, and the services talk to each other with plain HTTP. Certificate problems cannot happen in this setup. If HTTPS is added later, it needs its own runbook.
