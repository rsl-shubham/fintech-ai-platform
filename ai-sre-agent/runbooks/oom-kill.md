# OOM Kill — Container Exit Code 137

## Description
An OOM (out of memory) kill happens when Linux stops a container because memory ran out. Docker shows exit code 137 and `OOMKilled: true`. In this project `docker-compose.yml` sets no restart policy, so a killed service stays stopped until someone starts it again.

Exit code 137 alone does not prove an out of memory kill. `docker kill` also gives 137. Always check the `OOMKilled` flag.

## Symptoms
- `docker ps -a` shows the container, for example `fintech-payment-service`, as `Exited (137)`.
- The `ServiceDown` alert fires after the service has been unreachable for 30 seconds.
- `HighJvmHeapUsage` may have fired shortly before the out of memory kill.
- The last log lines stop suddenly, with no normal shutdown messages.
- Calls through Nginx return HTTP 503 with `SERVICE_UNAVAILABLE`.

## Root Cause
The container was killed because memory ran out. Common causes:
- The Docker host or Docker Desktop virtual machine ran out of memory. The Compose file sets no memory limit per container, so this is the most likely cause today.
- Someone added a container memory limit that is too close to the Java heap size. Java also needs memory outside the heap for threads, class data and buffers.
- A memory leak or a very large query result in the application.

Each Java service runs with `JAVA_TOOL_OPTIONS: "-Xms64m -Xmx192m"`. If only the Java heap is full, the usual result is `java.lang.OutOfMemoryError: Java heap space` in the logs, not exit code 137.

## Diagnosis Steps
To confirm an out of memory (OOM) kill:
1. Check the flag, exit code and memory limit (0 means no limit):
   ```
   docker inspect fintech-payment-service --format='OOMKilled={{.State.OOMKilled}} Exit={{.State.ExitCode}} Limit={{.HostConfig.Memory}}'
   ```
2. Read the last log lines:
   ```
   docker logs --tail 100 fintech-payment-service
   ```
3. In Prometheus, look at heap use before the kill: `sum(jvm_memory_used_bytes{area="heap"}) by (application)`.
4. Check memory use of the other containers with `docker stats --no-stream`.
5. In Loki, search `{service="payment-service"} |= "OutOfMemoryError"`.

## Fix
To recover from an out of memory (OOM) kill:
1. **Immediate**: Start the service again and check its health.
   ```
   docker start fintech-payment-service
   curl -fsS http://localhost:8081/actuator/health
   ```
2. **If the host ran out of memory**: Give Docker Desktop more memory, or stop containers you do not need.
3. **If a container limit is set too low**: Raise the limit in `docker-compose.yml`. Keep `-Xmx` at about 75% of the limit or lower. Then run `docker compose --profile target up -d payment-service`.
4. **Long-term**: Add `-XX:+HeapDumpOnOutOfMemoryError` to `JAVA_TOOL_OPTIONS` to help find heap leaks, and review code that loads large results into memory.

## Related Alerts
- `ServiceDown` — fires when Prometheus cannot reach the service for 30 seconds.
- `HighJvmHeapUsage` — fires when heap use is above 85% for 1 minute. This is an early warning for memory problems.

## Affected Services
An out of memory kill can affect any Java service:
- payment-service (container `fintech-payment-service`, port 8081). New payments, captures and refunds stop. Settlement runs in ledger-service return 503.
- ledger-service (container `fintech-ledger-service`, port 8082). Refunds return 503, and clearing messages are sent to the DLQ.
- clearing-service (container `fintech-clearing-service`, port 8083). Bank clearing waits in Kafka until it returns.
