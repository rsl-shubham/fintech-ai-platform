# API Rate Limiting at the Nginx Edge

## Description
Nginx (container `fintech-nginx-edge`, port 80) is the front door for all API calls. It allows each client address 100 requests per second, plus a burst of 200 extra requests. Requests above that are rejected before they reach a service.

A rejected request gets HTTP 503, not 429. The answer is the same JSON that Nginx sends when a service is down, so the two problems are easy to confuse.

## Symptoms
- Clients receive HTTP 503 with `{"error":"SERVICE_UNAVAILABLE","message":"Upstream fintech service is temporarily unavailable."}`.
- Only some requests fail, and only during heavy traffic.
- The services are healthy, and direct calls to ports 8081, 8082 and 8083 work.
- Nginx logs contain `limiting requests, excess:`.
- No alert fires, because the rejected requests never reach the services.

## Root Cause
One client address sent more than 100 requests per second for longer than the burst allows. Common causes:
- A load test or a traffic script runs too fast.
- A client retries failed requests at once, without waiting.
- Many users share one address, for example behind a proxy. Nginx then counts them as one client.

## Diagnosis Steps
To tell rate limiting apart from a service that is down:
1. Search the Nginx log:
   ```
   docker logs --since 10m fintech-nginx-edge 2>&1 | grep "limiting requests"
   ```
   If lines appear, it is rate limiting. They include the client address.
2. If you see `connect() failed` or `upstream timed out` instead, a service is down or slow.
3. Call the service directly, without Nginx: `curl -fsS http://localhost:8081/actuator/health`.
4. Check the current limit: `grep limit_req infra/nginx/nginx.conf`.

## Fix
To stop rate limiting errors at Nginx:
1. **Immediate**: Slow down the client that sends too many requests.
2. **If the traffic is valid**: Raise `rate=100r/s` or `burst=200` in `infra/nginx/nginx.conf`. Check the file and load it:
   ```
   docker exec fintech-nginx-edge nginx -t
   docker exec fintech-nginx-edge nginx -s reload
   ```
   If the change does not appear inside the container, run `docker restart fintech-nginx-edge`.
3. **Before raising the limit**, check that the services can handle it. Each one has only 15 database connections.
4. **Long-term**: Clients should wait longer after each failed try. Set `limit_req_status 429;` in Nginx so that rate limiting has its own status code.

## Related Alerts
- No alert covers rate limiting. Prometheus does not collect data from Nginx in this project.
- If `ServiceDown` or `HighHttp5xxRate` is firing, the 503 errors probably come from a service problem, not from rate limiting.

## Affected Services
- All API paths that go through Nginx on port 80: payments, merchants, compliance, ledger, settlements and clearing.
- Calls between services are not affected, because they do not go through Nginx.
