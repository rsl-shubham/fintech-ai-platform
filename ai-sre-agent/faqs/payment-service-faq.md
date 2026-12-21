# Payment Service — Common Errors and Quick Fixes

## Q: A refund returns HTTP 503 DOWNSTREAM_UNAVAILABLE. What do I check first?
payment-service could not get an answer from ledger-service, which it calls before every refund. Nothing was refunded, so it is safe to try again later.
1. Check ledger-service: `curl -fsS http://localhost:8082/actuator/health`
2. If it is stopped, start it: `docker start fintech-ledger-service`
3. If it is running but slow, check its database connections and look for locks. See `connection-timeout-cascades.md`.

## Q: Payments succeed, but the ledger has no entries for them. What is wrong?
The payment event did not reach ledger-service. Check in this order:
1. Is Kafka running? `docker ps --filter name=fintech-kafka`
2. Are events waiting in payment-service? `SELECT count(*) FROM payment.outbox_events WHERE published = false;`
3. Is ledger-service behind?
   ```
   docker exec fintech-kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 --describe --group ledger-service-group
   ```
   A growing `LAG` means messages are waiting.
4. Search Loki: `{service="ledger-service"} |= "Failed to process payment.captured"`

Only captured payments create ledger entries. An authorized payment that was not captured has none. A refund does not create entries either.

## Q: I get HTTP 409 on a payment request. What does it mean?
Look at the `error` field:
- `INVALID_PAYMENT_STATE` on capture: the payment is not `AUTHORIZED`. It was probably captured already.
- `INVALID_PAYMENT_STATE` on refund: the payment is not `CAPTURED`, or the refund is larger than the amount that is left.
- `IDEMPOTENCY_CONFLICT` on authorize: the same `Idempotency-Key` was used before with different data, or the first request is still running. Use a new key for a new payment.

Check the current state with `GET /api/v1/payments/{id}`.

## Q: New payments return HTTP 500, but captures work. Why?
Redis is probably down. Only authorize uses Redis.
1. `docker exec fintech-redis redis-cli ping` should return `PONG`.
2. If it does not, run `docker start fintech-redis`.

If captures fail as well, PostgreSQL is the more likely cause. See `redis-cache-failure.md`.

## Q: I see "Connection is not available, request timed out after 3000ms". What do I do?
All 15 database connections of this service are busy. Look for a blocked query, an open transaction, or a slow call to another service. Do not only raise the pool size. See `db-pool-exhaustion.md` for the steps.

## Q: Payment requests are slow. What do I check?
1. Database connections: `hikaricp_connections_pending` should be 0.
2. Blocked or slow queries in `pg_stat_activity`.
3. For slow refunds only: the response time of ledger-service.
4. For slow authorizations only: Redis. payment-service waits up to 5 seconds for it.
5. Memory: the heap use and `jvm_gc_pause_seconds_max`.

## Q: The same customer was charged twice. How did this happen?
The client probably sent two requests with two different `Idempotency-Key` values. With the same key, a second payment cannot be created, because the key is unique in the database.

Find possible duplicates:
```sql
SELECT merchant_id, card_token, amount_minor, count(*), min(created_at), max(created_at)
FROM payment.payments
WHERE created_at > now() - interval '1 day'
GROUP BY merchant_id, card_token, amount_minor HAVING count(*) > 1;
```
Two equal payments can also be correct, so confirm with the merchant. Then refund the extra one with `POST /api/v1/payments/{id}/refund`.

## Q: The health check of payment-service returns 503, but the service is running. Why?
One part that it needs is down. See which one:
```
curl -s http://localhost:8081/actuator/health | python3 -m json.tool
```
Look for `DOWN` next to `db`, `redis` or `diskSpace`. Kafka is not checked here. See `health-check-flapping.md`.

## Q: A payment is AUTHORIZED, but the customer was not charged. Is that normal?
Yes. Authorize only approves the payment. The money is taken when you call `POST /api/v1/payments/{id}/capture`. Authorizations do not expire or cancel by themselves in this project.

## Q: How do I trace one payment through all three services?
Use the correlation ID. Nginx adds one to every request in the `X-Correlation-Id` header, and the services write it to their logs.
1. Find it: `SELECT correlation_id, status FROM payment.payments WHERE id = '<payment-id>';`
2. Search all logs in Loki: `{service=~"payment-service|ledger-service|clearing-service"} |= "<correlation-id>"`
3. Ledger entries: `GET http://localhost:8082/api/v1/ledger/transactions/<payment-id>`

Clearing belongs to a settlement batch, not to one payment. It has the correlation ID of the settlement request.

## Q: A payment was accepted although the risk decision is BLOCK. Is that a bug?
No. The risk check runs after the payment is authorized and only saves its decision. It does not stop the payment. Read the reason with:
```sql
SELECT decision, reason, created_at FROM compliance.risk_assessments WHERE payment_id = '<payment-id>';
```
