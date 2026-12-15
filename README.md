# Fintech AI Platform

A fintech microservices platform (payments, double-entry ledger, bank clearing) paired with observability and an AI SRE agent system for automated incident investigation.

For architecture diagrams, service internals, and agent documentation, see [`docs/`](docs/README.md).

---

## Prerequisites

- **Docker Desktop** (running)
- **Java 17+** (to build the Spring Boot services)
- **Python 3.11+** (to run the AI SRE agent and traffic script)

---

## 1. Build and Start the Services

Run all commands from the repository root (`fintech-ai-platform/`).

1. **Create the local environment file** (copies default database, port, and password settings):
   ```zsh
   cp -n .env.example .env
   ```

2. **Make the Gradle wrapper executable and build the service JARs:**
   ```zsh
   chmod +x ./gradlew
   ./gradlew bootJar --no-daemon
   ```

3. **Build and start all containers** (Postgres, Redis, Kafka, Nginx, the 3 Java services, Prometheus, Alertmanager, Loki, Alloy, and Grafana):
   ```zsh
   docker compose --profile target --profile observability up -d --build
   ```

4. **Check that all containers are running and healthy:**
   ```zsh
   docker compose --profile target --profile observability ps
   ```

5. **Verify service health endpoints:**
   ```zsh
   curl -fsS http://localhost:80/nginx-health
   curl -fsS http://localhost:8081/actuator/health
   curl -fsS http://localhost:8082/actuator/health
   curl -fsS http://localhost:8083/actuator/health
   ```

### Hybrid Mode (Run Java Services Locally Without Docker)

If you want to run only Postgres, Redis, Kafka, and Nginx in Docker and launch the Java services on your host machine:

```zsh
# Start only backing infrastructure and Nginx
docker compose --profile infra up -d --wait

# Build JARs and start payment (:8081), ledger (:8082), and clearing (:8083) locally (Windows PowerShell)
.\gradlew.bat bootJar --no-daemon
.\start-local.ps1
```

Stop local Java services with `.\stop-local.ps1`.

### Dashboards & Monitoring UIs

- **Grafana:** `http://localhost:3000` (login: `admin` / `admin`)
- **Prometheus:** `http://localhost:9090`
- **Alertmanager:** `http://localhost:9093`
- **Loki Labels API:** `http://localhost:3100/loki/api/v1/labels`

---

## 2. Generate Traffic and Smoke Test

1. **Run the traffic & fault generator** (sends sample payments, settlements, clearing requests, and simulated errors through Nginx every second):
   ```zsh
   python3 scripts/traffic_generator.py --interval 1.0 --failure-rate 0.3 --count 30
   ```

2. **Or run a quick manual payment flow** (authorizes, captures, and partially refunds a test payment):
   ```zsh
   AUTH_ID=$(curl -fsS -X POST http://localhost:80/api/v1/payments/authorize \
     -H "Content-Type: application/json" \
     -H "Idempotency-Key: smoke-$(date +%s)" \
     -d '{"merchantId":"zomato","amountMinor":12500,"currency":"INR","cardToken":"tok_visa_4242"}' \
     | python3 -c "import sys, json; print(json.load(sys.stdin)['id'])")

   curl -fsS -X POST "http://localhost:80/api/v1/payments/${AUTH_ID}/capture"
   sleep 3
   curl -fsS -X POST "http://localhost:80/api/v1/payments/${AUTH_ID}/refund" \
     -H "Content-Type: application/json" -d '{"amountMinor":2500}'
   ```

---

## 3. Run the AI SRE Agent (`investigator`)

1. **Create the Python virtual environment and install dependencies** (first time only):
   ```zsh
   cd ai-sre-agent
   python3.12 -m venv .venv
   source .venv/bin/activate
   pip install --upgrade pip
   pip install -r requirements.txt
   ```

2. **Run in deterministic mode** (checks Prometheus, Loki, PostgreSQL, and Docker in parallel; no API key required):
   ```zsh
   .venv/bin/python -m investigator.agent --service payment-service --minutes 15
   .venv/bin/python -m investigator.agent --alert LedgerImbalanceDetected
   ```

3. **Run in LLM mode (`--llm`)** (lets the model choose follow-up diagnostic tools; requires `GEMINI_API_KEY`, `GROQ_API_KEY`, or `OPENAI_API_KEY` in `.env`):
   ```zsh
   .venv/bin/python -m investigator.agent --llm --alert HikariPoolExhaustionPending --service payment-service
   .venv/bin/python -m investigator.agent --llm --hint "Check payment statuses and container health for payment-service"
   ```

4. **Test detecting a real service outage:**
   ```zsh
   docker stop fintech-payment-service
   sleep 12
   .venv/bin/python -m investigator.agent --alert ServiceDown --service payment-service
   docker start fintech-payment-service
   ```

---

## 4. Run Automated Tests

1. **Java unit & integration tests** (builds and tests `payment-service`, `ledger-service`, and `clearing-service`):
   ```zsh
   ./gradlew clean build --no-daemon
   ```

2. **Python agent unit tests** (runs mocked unit tests without Docker or an API key):
   ```zsh
   cd ai-sre-agent
   .venv/bin/pytest -v
   ```

---

## 5. Inspect Logs & Database

- **Tail live logs from a service container:**
  ```zsh
  docker logs -f --tail 50 fintech-payment-service
  ```
- **Query PostgreSQL with the read-only SRE role:**
  ```zsh
  docker exec -it fintech-postgres psql -U sre_readonly -d fintech -c "SELECT status, COUNT(*) FROM payment.payments GROUP BY status;"
  ```
- **Check active Prometheus alerts:**
  ```zsh
  curl -fsS http://localhost:9090/api/v1/alerts | python3 -m json.tool
  ```

---

## 6. Stop and Undeploy

Run from the repository root (`fintech-ai-platform/`):

- **Pause containers** (keeps database and metrics volumes):
  ```zsh
  docker compose --profile infra --profile target --profile observability stop
  ```
  Resume later with `docker compose --profile target --profile observability start`.

- **Remove containers and network** (keeps stored database/Grafana volumes):
  ```zsh
  docker compose --profile infra --profile target --profile observability down --remove-orphans
  ```

- **Full undeploy** (removes containers, network, and all stored data volumes):
  ```zsh
  docker compose --profile infra --profile target --profile observability down -v --remove-orphans
  ```

- **Clean local build artifacts and Python environment (optional):**
  ```zsh
  rm -rf payment-service/build ledger-service/build clearing-service/build .gradle
  rm -rf ai-sre-agent/.venv ai-sre-agent/.pytest_cache
  ```

---

## Documentation

See [`docs/README.md`](docs/README.md) for:
- Platform architecture and plain-language glossary
- Per-service architecture docs (`payment-service`, `ledger-service`, `clearing-service`, `infrastructure`)
- Per-agent docs (`investigator-agent`, `knowledge-agent`, `boss-agent`)
- Documentation TODO and formatting guidelines for contributors and AI agents
