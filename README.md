# Fintech AI Platform

A fintech microservices platform (payments, double-entry ledger, bank clearing) paired with observability and an AI SRE agent system for automated incident investigation.

For architecture diagrams, service internals, and agent documentation, see [`docs/`](docs/README.md).

---

## Prerequisites

- **Docker Desktop** (running)
- **Java 17+** (to build the Spring Boot services)
- **Python 3.12** (to run the AI SRE agents and traffic script)

---

## 1. Initial Setup (One-Time)

1. **Clone the repository and enter the project folder:**
   ```zsh
   git clone <your-repo-url> fintech-ai-platform
   cd fintech-ai-platform
   ```

2. **Create the local environment file and add your Gemini API key** (`GEMINI_API_KEY` is needed for the Knowledge and Boss agents):
   ```zsh
   cp -n .env.example .env
   ```
   Open `.env` and set `GEMINI_API_KEY=your_key_here`.

3. **Build the Java microservice JARs:**
   ```zsh
   chmod +x ./gradlew
   ./gradlew bootJar --no-daemon
   ```

4. **Create the Python virtual environment and install dependencies:**
   ```zsh
   cd ai-sre-agent
   python3.12 -m venv .venv
   source .venv/bin/activate

   # Apple Silicon Macs (M1/M2/M3/M4)
   pip install -r requirements.txt

   # Intel Macs (x86_64) — avoids building cryptography from source
   pip install --only-binary=cryptography -r requirements.txt
   cd ..
   ```

---

## 2. Start the Platform & Load Knowledge Docs

Run these commands from the repository root (`fintech-ai-platform/`):

1. **Start all microservices, databases, and observability containers:**
   ```zsh
   docker compose --profile target --profile observability up -d --build
   ```

2. **Check that all containers are healthy:**
   ```zsh
   docker compose --profile target --profile observability ps
   ```

3. **Verify the service health endpoints:**
   ```zsh
   curl -fsS http://localhost:80/nginx-health
   curl -fsS http://localhost:8081/actuator/health
   curl -fsS http://localhost:8082/actuator/health
   curl -fsS http://localhost:8083/actuator/health
   ```

4. **Load runbooks and docs into PostgreSQL** (run inside your activated virtual environment; repeat whenever docs change):
   ```zsh
   cd ai-sre-agent
   source .venv/bin/activate
   python -m knowledge.store
   ```

### Monitoring UIs
- **Grafana:** `http://localhost:3000` (login: `admin` / `admin`)
- **Prometheus:** `http://localhost:9090`
- **Alertmanager:** `http://localhost:9093`
- **Loki Labels API:** `http://localhost:3100/loki/api/v1/labels`

### Optional: Hybrid Mode (Run Java Services Locally Without Docker)
If you want only Postgres, Redis, Kafka, and Nginx in Docker and want to run the Java services on your host machine:

```zsh
docker compose --profile infra up -d --wait
.\gradlew.bat bootJar --no-daemon
.\start-local.ps1
```

Stop local Java services with `.\stop-local.ps1`.

---

## 3. Generate Sample Traffic & Errors

Run one of these from the repository root (`fintech-ai-platform/`) so logs, metrics, and database rows exist before testing the agents:

- **Option A — Run the traffic & fault generator** (mixes valid payments/settlements with simulated errors):
  ```zsh
  python3 scripts/traffic_generator.py --interval 1.0 --failure-rate 0.3 --count 30
  ```

- **Option B — Run a quick manual payment flow** (authorizes, captures, and partially refunds one payment):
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

## 4. Test the App via Streamlit UI

1. **Start the Boss server and Streamlit dashboard:**
   Run the local commands inside your activated virtual environment (`source .venv/bin/activate` from `ai-sre-agent/`):

   - **Option A — Run locally in two terminals:**
     ```zsh
     # Terminal 1 (from ai-sre-agent/)
     source .venv/bin/activate
     python -m boss.server

     # Terminal 2 (from ai-sre-agent/)
     source .venv/bin/activate
     streamlit run app.py
     ```

   - **Option B — Run both in Docker (`agents` profile from repo root):**
     ```zsh
     docker compose --profile agents up -d --build
     ```
     *(If running Boss in Docker, update `infra/alertmanager/alertmanager.yml` to `http://boss-agent:8090/alerts`.)*

2. **Test the incident approval flow in your browser (`http://localhost:8501`):**
   - Open `http://localhost:8501` and check that the sidebar says **Online (`http://localhost:8090`)**.
   - Pick an alert (such as `Iso20022RejectionSpike`) or paste an error log in **Error Log Snippet / Hint**, then click **Investigate**.
   - Review the **Confidence Score**, **Investigator Evidence**, and **Knowledge Agent Guidance**.
   - Click **Approve Fix**, **Reject**, or **Ask Follow-Up** to test the Human-in-the-Loop approval flow.

---

## 5. Test the App via Terminal

### Flow A — Test Boss HTTP API (`curl`)
1. Start the Boss server inside your activated virtual environment:
   ```zsh
   cd ai-sre-agent
   source .venv/bin/activate
   python -m boss.server
   ```

2. In another terminal, trigger an incident, inspect it, and approve it:
   ```zsh
   # Check server health
   curl -fsS http://localhost:8090/health

   # Trigger an incident and save its thread_id
   THREAD_ID=$(curl -fsS -X POST http://localhost:8090/incidents \
     -H "Content-Type: application/json" \
     -d '{"alert_name":"Iso20022RejectionSpike","service":"clearing-service","query_hint":"RR05 and AM17 rejections"}' \
     | python3 -c "import sys, json; print(json.load(sys.stdin)['thread_id'])")

   # Read the paused diagnosis report
   curl -fsS "http://localhost:8090/incidents/${THREAD_ID}" | python3 -m json.tool

   # Approve the paused incident
   curl -fsS -X POST "http://localhost:8090/incidents/${THREAD_ID}/decision" \
     -H "Content-Type: application/json" \
     -d '{"decision":"approve","comment":"Verified manually","decided_by":"dev"}' | python3 -m json.tool
   ```

### Flow B — Test Boss CLI Directly
Run these commands inside your activated virtual environment (`source .venv/bin/activate` from `ai-sre-agent/`):

```zsh
# Run Boss against live Redis, Postgres, Investigator, and Knowledge
python -m boss.agent --alert Iso20022RejectionSpike --service clearing-service

# Run Boss offline with static placeholders and in-memory state (no Docker needed)
python -m boss.agent --alert ServiceDown --service payment-service --memory --placeholders
```

### Flow C — Test Investigator & Knowledge Agents Individually
Run these commands inside your activated virtual environment (`source .venv/bin/activate` from `ai-sre-agent/`):

```zsh
# Investigator deterministic mode (no API key needed)
python -m investigator.agent --service payment-service --minutes 15

# Investigator LLM mode
python -m investigator.agent --llm --alert Iso20022RejectionSpike --service clearing-service

# Knowledge Agent (searches pgvector runbooks with citations)
python -m knowledge.agent --alert Iso20022RejectionSpike --service clearing-service
```

To test a real container outage (`ServiceDown`):
```zsh
docker stop fintech-payment-service
sleep 12
python -m investigator.agent --alert ServiceDown --service payment-service
docker start fintech-payment-service
```

---

## 6. Run Automated Tests

1. **Java unit & integration tests** (from repo root):
   ```zsh
   ./gradlew clean build --no-daemon
   ```

2. **Python unit tests** (run inside your activated virtual environment; no Docker or API key required):
   ```zsh
   cd ai-sre-agent
   source .venv/bin/activate
   pytest -v
   ```

---

## 7. Inspect Logs & Database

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

## 8. Stop and Undeploy

Run from the repository root (`fintech-ai-platform/`):

- **Pause containers** (keeps database and metrics volumes):
  ```zsh
  docker compose --profile infra --profile target --profile observability --profile agents stop
  ```
  Resume later with `docker compose --profile target --profile observability start`.

- **Remove containers and network** (keeps stored database/Grafana volumes):
  ```zsh
  docker compose --profile infra --profile target --profile observability --profile agents down --remove-orphans
  ```

- **Full undeploy** (removes containers, network, and all stored data volumes):
  ```zsh
  docker compose --profile infra --profile target --profile observability --profile agents down -v --remove-orphans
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
