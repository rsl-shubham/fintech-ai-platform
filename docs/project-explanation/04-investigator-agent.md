# 4. The Investigator Agent: what is happening now?

## Job and output

The Investigator collects current evidence about an alert. It is read-only. Its report contains findings, a summary, and errors or gaps. It is not the component that approves or executes a repair.

The flow starts at `ai-sre-agent/investigator/agent.py`. The agent resolves an alert/service context, gathers evidence through tools, and packages the result in a typed report. Tool implementations live in `investigator/tools.py`; integrations are separated into `prometheus.py`, `loki.py`, `database.py`, and `docker.py`.

## Evidence sources

- **Prometheus:** service health and time-series metrics around the incident window.
- **Loki:** matching structured log lines.
- **PostgreSQL:** read-only business and operational records, such as failed clearing/DLQ state.
- **Docker:** whether a local service container is running.

No single source is treated as the complete truth. For example, a service can be “up” while an application endpoint is returning errors, so the agent collects multiple signals.

## Deterministic mode and optional LLM mode

Boss defaults to deterministic Investigator mode (`BOSS_INVESTIGATOR_MODE=deterministic`). This means code-selected diagnostics gather a predictable set of signals. The CLI also supports an LLM-assisted investigation mode, which can choose tools iteratively within a configured limit. That option is useful for flexible exploration, but the deterministic path is easier to reproduce and inspect.

The environment default for the optional Investigator LLM is `gemini-3.5-flash-lite`; provider/model can be configured, with Groq and OpenAI also supported. Model access is used for interpreting evidence and selecting tool calls, not as a replacement for the underlying metrics/log/database observations.

## Why make it read-only?

Incident diagnosis should not accidentally change a payment, ledger entry, or clearing record. Keeping the agent's database identity read-only and giving it evidence-gathering tools limits the impact of a bad query or model suggestion. The human and normal operational processes remain responsible for repairs.

## Trace it in code

Read `investigator/agent.py` first, then `investigator/tools.py` and the source-specific modules. `investigator/config.py` supplies URLs, timeouts, the read-only database DSN, and optional model settings. `tests/investigator/` covers those components.
