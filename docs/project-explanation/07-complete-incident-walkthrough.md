# 7. Putting it together: a complete incident walkthrough

Imagine Prometheus detects a spike in rejected ISO 20022 clearing messages and fires `Iso20022RejectionSpike`.

## 1. Detection and handoff

Prometheus evaluates the rule in `infra/prometheus/alerts.yml` and sends the firing alert to Alertmanager. Alertmanager posts it to Boss (`POST /alerts`). A developer can start the same kind of investigation from the dashboard or CLI.

## 2. Boss creates a shared incident context

`boss/server.py` converts Alertmanager fields into an incident. `boss/adapters.py` maps the alert to `clearing-service` when the service label is absent. A fingerprint lets the server reuse an existing active incident or avoid duplicate concurrent investigations.

## 3. Parallel evidence collection

The Boss workflow calls Investigator and Knowledge at the same time:

- Investigator checks current clearing-service metrics, logs, database clearing/DLQ state, and container status as applicable. Its output describes what is happening now.
- Knowledge searches the ISO 20022 rejection runbook and related internal documents. It provides steps and citations explaining codes such as `AM17` or `RR05`.

## 4. Diagnosis and confidence

Boss’s LLM synthesizes the findings into a typed diagnosis. Confidence logic also considers evidence quality and warnings. If confidence is medium, the critic can request a more targeted query, up to the configured limit. If an agent failed, Boss returns that gap rather than pretending it has evidence.

## 5. Human review and audit

The workflow saves the pending report and pauses. The dashboard shows the diagnosis, live evidence, runbook guidance, citations, and confidence. An engineer can approve, reject, or ask a follow-up. Boss records that decision and resumes/finalizes the workflow.

**Approval means the engineer accepts the plan.** The current flow records the decision; it does not automatically run remediation commands. Any repair is performed through the team’s normal operational process.

## What each audience should take away

- **Product managers:** the goal is faster and more consistent incident triage, with clear ownership and a human decision before repair.
- **Service developers:** business flow is split across payment, ledger, and clearing; events connect completed work, while synchronous calls guard steps that need an immediate answer.
- **SREs:** metrics identify patterns, logs and database/container checks add evidence, and runbooks provide known response paths.
- **AI/ML developers:** retrieval is hybrid and grounded; small local models embed and optionally rerank; an LLM structures explanations; typed outputs, citations, bounded retries, and audit records keep the workflow inspectable.

## A practical code-reading route for a live demo

1. `infra/prometheus/alerts.yml` — what condition raises the alert?
2. `ai-sre-agent/boss/server.py` — how does an alert enter the workflow?
3. `ai-sre-agent/boss/agent.py` and `adapters.py` — how are the agents called and joined?
4. `ai-sre-agent/investigator/agent.py` — where does live evidence come from?
5. `ai-sre-agent/knowledge/retriever.py` and `agent.py` — how do docs become grounded advice?
6. `ai-sre-agent/app.py` — how does the engineer review and decide?
7. `ai-sre-agent/boss/audit.py` — where is the decision recorded?
