# Investigator Agent

The **Investigator Agent** (`ai-sre-agent/investigator/`) is a read-only Python agent that gathers live diagnostic evidence from **Prometheus**, **Loki**, **PostgreSQL**, and **Docker** when an alert fires or an engineer asks about an issue. By default it runs a fixed set of checks. In language-model mode, the model chooses which evidence to request.

---

## 1. Architecture

```text
Caller / CLI (alert_name, service, query_hint)
        │
        ▼
investigator/agent.py
  ├── Deterministic mode (default): runs relevant checks in parallel (no LLM needed)
  └── LLM mode (--llm):             LangGraph StateGraph + ToolNode loop using @tools
        │
        ├──► prometheus.py  ──► Prometheus (:9090)   [metrics & firing alerts]
        ├──► loki.py        ──► Loki (:3100)         [service logs & stack traces]
        ├──► database.py    ──► PostgreSQL (:5433)   [read-only SQL via sre_readonly]
        └──► docker.py      ──► Docker Engine        [container status, OOM, tail logs]
        │
        ▼
InvestigationReport (Pydantic JSON: agent_name="investigator", findings, summary, evidence, errors)
```

---

## 2. Two Execution Modes

1. **Deterministic Mode (`investigate()`, default):**
   - Infers the target service from `--service`, `--alert`, or `--hint`.
   - Queries Prometheus, Loki, PostgreSQL, and Docker in parallel via `ThreadPoolExecutor`.
   - Summarizes anomalies using Python rules. Fast and works without an LLM API key.

2. **LLM Tool-Calling Mode (`investigate_with_llm()`, `--llm`):**
   - Builds a LangGraph `StateGraph` (`agent` <-> `tools` using `ToolNode` and `tools_condition`).
   - Gives the LLM 12 read-only `@tool` functions from `tools.py` so it can inspect initial signals and call follow-up tools when needed.
   - Enforces a circuit-breaker cap via `INVESTIGATOR_MAX_TOOL_ITERATIONS` (default `6`) so the LLM never loops indefinitely.

---

## 3. Read-Only Safety Model

Financial systems must never be modified automatically by an investigation agent:

- **PostgreSQL (`database.py`):** Connects as the `sre_readonly` role with `default_transaction_read_only=on` and a statement timeout. Before executing any query, `validate_readonly_sql()` blocks multiple statements and any keyword other than a single `SELECT` or `WITH`.
- **Prometheus & Loki (`prometheus.py`, `loki.py`):** Uses HTTP `GET` read endpoints only.
- **Docker (`docker.py`):** Only lists, inspects, and tails logs (never stops, restarts, or removes containers).

---

## 4. Module & Tool Reference

| Module | Responsibility | Exposed `@tool` Functions (`tools.py`) |
| :--- | :--- | :--- |
| `config.py` | `InvestigatorConfig` and `load_investigator_config()` reading root `.env` | — |
| `prometheus.py` | Instant/range PromQL queries, active alerts, service metric snapshots | `check_prometheus_metrics`, `query_prometheus_promql`, `query_prometheus_trend` |
| `loki.py` | LogQL range queries, ECS JSON log parsing, filtering out `INFO` noise | `check_service_error_logs`, `check_recent_service_logs` |
| `database.py` | Connection activity (`pg_stat_activity`), ledger balance, DLQ, outbox/PCI checks, safe SQL | `check_db_connections`, `check_ledger_balance`, `check_clearing_dlq`, `check_outbox_and_payments`, `run_readonly_sql` |
| `docker.py` | Container health, `OOMKilled`, exit code, restart count, image tag, crash tail logs | `check_docker_container`, `check_container_crash_logs` |
| `agent.py` | `InvestigationReport`, deterministic runner, LangGraph `--llm` loop, CLI | — |

---

## 5. How the Investigator Handles Failure Scenarios

| Alert / Scenario | Signals Checked | Concrete Evidence Collected |
| :--- | :--- | :--- |
| **`ServiceDown`** (OOM Kill / Crash) | Docker + Prometheus + Loki | `oom_killed: true`, `exit_code: 137`, `up == 0`, `jvm_heap_ratio`, `crash_tail_logs` |
| **`HikariPoolExhaustionPending`** | Prometheus + PostgreSQL + Loki | `hikaricp_connections_pending > 3`, active/blocked queries in `pg_stat_activity`, timeout errors |
| **`LedgerImbalanceDetected`** | Prometheus + PostgreSQL + Loki | `fintech_ledger_imbalance_rejected_total`, `DEBIT != CREDIT` rows in `ledger.ledger_entries` |
| **`ClearingDlqPileup`** | Prometheus + PostgreSQL + Loki | `fintech_clearing_dlq_routed_total`, counts and `error_reason` in `clearing.dlq_records` |
| **`HighHttp5xxRate`** | Prometheus + Docker + Loki | 5xx error ratio `> 5%`, container image/start time, recent error stack traces |

---

## 6. Configuration & Usage

### Environment Variables (`.env`)
- `PROMETHEUS_URL` (default `http://localhost:9090`)
- `LOKI_URL` (default `http://localhost:3100`)
- `PG_HOST`, `POSTGRES_HOST_PORT`, `POSTGRES_DB`, `SRE_READONLY_USER`, `SRE_READONLY_PASSWORD` (or `PG_READONLY_DSN`)
- `INVESTIGATOR_TIMEOUT_SECONDS` (default `5.0`)
- `INVESTIGATOR_MAX_TOOL_ITERATIONS` (default `6`)
- Optional for `--llm`: `GEMINI_API_KEY`, `GROQ_API_KEY`, or `OPENAI_API_KEY`, plus `INVESTIGATOR_LLM_PROVIDER` (`auto|gemini|groq|openai`) and `INVESTIGATOR_LLM_MODEL`

### CLI & Tests (`ai-sre-agent/`)

```zsh
# Unit tests (tests/investigator/test_investigator_*.py)
.venv/bin/pytest tests/investigator -v

# Deterministic investigation
.venv/bin/python -m investigator.agent --service payment-service --minutes 15
.venv/bin/python -m investigator.agent --alert LedgerImbalanceDetected

# LLM-driven investigation
.venv/bin/python -m investigator.agent --llm --alert HikariPoolExhaustionPending --service payment-service
```

---

## 7. Key Terms Explained

- **PromQL:** Prometheus Query Language, used to query time-series numbers such as error rates, active connections, and JVM heap usage.
- **LogQL:** Loki Query Language, used to filter log streams by label (`{service="payment-service"}`) and text patterns.
- **LangGraph `StateGraph` & `ToolNode`:** A state-machine framework for LLM workflows where the model alternates between calling tools (`ToolNode`) and reasoning over the tool results until it has enough evidence.
- **OOM Kill (`Exit Code 137`):** When a container uses more memory than its limit, Linux terminates it with signal `9` (`128 + 9 = 137`) and sets Docker's `OOMKilled` flag to `true`.
