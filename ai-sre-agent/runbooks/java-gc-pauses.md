# High JVM Heap Usage and Java GC Pauses

## Description
Java cleans up unused memory by itself. This is called garbage collection (GC). When the heap is almost full, Java cleans more often and may pause the whole service while it does. Requests become slow or time out.

Each service here has a small heap: at most 192 MB, set by `JAVA_TOOL_OPTIONS: "-Xms64m -Xmx192m"`.

## Symptoms
- The `HighJvmHeapUsage` alert fires: heap use is above 85% for 1 minute.
- Response times jump for a moment, then return to normal, again and again.
- Calls from other services to this one time out. They wait 5 seconds at most.
- CPU use of the container is high with little traffic.
- In the worst case the logs show `java.lang.OutOfMemoryError: Java heap space`.

## Root Cause
The Java heap is too full. Common causes:
- The heap of 192 MB is too small for the current traffic.
- A memory leak: objects are kept and never released.
- One request or job loads too much data at once.

## Diagnosis Steps
To check heap usage and GC pauses:
1. Heap use by service in Prometheus:
   ```
   sum(jvm_memory_used_bytes{area="heap"}) by (application) / sum(jvm_memory_max_bytes{area="heap"}) by (application)
   ```
2. Time spent in GC pauses: `rate(jvm_gc_pause_seconds_sum[5m])`. The longest recent pause: `jvm_gc_pause_seconds_max`.
3. Look at the shape of the heap chart. If the low points after each cleanup keep rising, it is probably a memory leak. If it only rises with traffic, the heap is too small.
4. See what the service is doing: `curl -s http://localhost:8081/actuator/threaddump`.
5. Search Loki for `{service="payment-service"} |= "OutOfMemoryError"`.

The containers use a Java runtime without developer tools, so `jcmd` and `jmap` are not available inside them.

## Fix
To reduce high heap usage and GC pauses:
1. **Immediate**: Restart the service. This clears the heap but does not fix a leak.
   ```
   docker restart fintech-payment-service
   ```
2. **If the heap is too small**: Change `-Xmx192m` to `-Xmx384m` in `JAVA_TOOL_OPTIONS` in `docker-compose.yml`. Then run `docker compose --profile target up -d payment-service`. First check that Docker has enough free memory.
3. **If it is a leak**: Add `-XX:+HeapDumpOnOutOfMemoryError -XX:HeapDumpPath=/tmp` to `JAVA_TOOL_OPTIONS`. After the next error, copy the file out with `docker cp` and analyze it.
4. **Long-term**: Load large results in pages, and fix the code that keeps the objects.

## Related Alerts
- `HighJvmHeapUsage` — heap use above 85% for 1 minute.
- `HighHttp5xxRate` — may follow if requests start to fail.
- There is no alert for the length of GC pauses.

## Affected Services
High heap usage can affect any of the Java services:
- payment-service (port 8081), ledger-service (port 8082) and clearing-service (port 8083).
- Services that call the slow one also suffer. Refunds wait for ledger-service, and settlement runs wait for payment-service.
