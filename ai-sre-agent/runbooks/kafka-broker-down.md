# Kafka Broker Down

## Description
Kafka (container `fintech-kafka`, port 9092) carries events between the services. There is one broker, running in KRaft mode without ZooKeeper. When it is down, customers can still pay, but ledger postings, risk screening and bank clearing stop until Kafka returns.

Events are not lost, because each service first saves them in a database table called `outbox_events`.

## Symptoms
- payment-service logs show `Outbox publish failed for eventId=...`. ledger-service logs show `Ledger outbox publish failed for eventId=...`.
- The number of unpublished rows in `payment.outbox_events` and `ledger.outbox_events` grows.
- Authorize and capture still return success, but no new rows appear in `ledger.ledger_entries`.
- Refund logs may show `0 journal entries posted yet`.
- `/actuator/health` still shows `UP`, because it does not check Kafka.
- No alert fires for Kafka itself.

## Root Cause
The Kafka broker is not running or cannot be reached. Common causes:
- The container stopped or was killed for memory. Its Java heap is limited to 256 MB (`KAFKA_HEAP_OPTS`). There is no restart policy.
- The Docker disk is full.
- Port 9092 is used by another program, so the container cannot start.
- A service has the wrong `KAFKA_SERVERS` value. Inside Docker it must be `kafka:29092`.

## Diagnosis Steps
To confirm that the Kafka broker is down:
1. Check the container and its logs:
   ```
   docker ps -a --filter name=fintech-kafka
   docker logs --tail 50 fintech-kafka
   ```
2. Test the broker by listing topics:
   ```
   docker exec fintech-kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list
   ```
3. Count the events waiting to be sent:
   ```sql
   SELECT 'payment' AS service, count(*) FROM payment.outbox_events WHERE published = false
   UNION ALL
   SELECT 'ledger', count(*) FROM ledger.outbox_events WHERE published = false;
   ```
4. Check if it was killed for memory: `docker inspect fintech-kafka --format='OOMKilled={{.State.OOMKilled}} Exit={{.State.ExitCode}}'`.

## Fix
To bring the Kafka broker back:
1. **Immediate**: Start the same container again. Do not remove it.
   ```
   docker start fintech-kafka
   ```
2. **Wait**: The services reconnect by themselves. Each one sends up to 50 waiting events every 2 seconds. The unpublished count should fall to 0.
3. **Warning**: Kafka has no Docker volume. Running `docker compose down` or recreating the container deletes all topics and messages. Events already marked as published are not sent again.
4. **If it was killed for memory**: Raise `KAFKA_HEAP_OPTS` in `docker-compose.yml`. This recreates the container, so first make sure the consumers have read everything.
5. **Long-term**: Add a volume, a restart policy and an alert on the unpublished outbox count.

## Related Alerts
- There is no alert for the Kafka broker in `infra/prometheus/alerts.yml`.
- `ClearingDlqPileup` is a different problem. It means Kafka works, but clearing-service could not process a message.

## Affected Services
When the Kafka broker is down:
- payment-service (port 8081) — payments work, events wait in `payment.outbox_events`, and risk screening stops.
- ledger-service (port 8082) — receives no captured payments. Settlement events wait in `ledger.outbox_events`.
- clearing-service (port 8083) — receives no settlements to clear.
