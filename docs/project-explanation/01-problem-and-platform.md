# 1. The problem and the whole platform

## The business problem

A payment is not one database write. It passes through several stages: a merchant asks to authorize it, the payment may later be captured, accounting must record where the money moved, and a clearing message may be sent to a bank. At the same time, teams must avoid duplicate charges, protect card data, preserve balanced books, and notice operational failures quickly.

The operations problem is separate but connected: when an alert fires, an engineer needs to answer two questions quickly: **what is happening in the running system?** and **what does our team normally do about it?** Logs and metrics alone do not explain the business context; a runbook alone cannot prove that its expected symptoms are happening now.

## What we built

This repository is a working fintech and SRE learning platform, not just a chatbot:

```text
Customer/API → Nginx → Payment → Ledger → Clearing → Bank-style message
                            │          │          │
                            └──── PostgreSQL + Kafka events ────┘

Metrics/logs → Prometheus/Loki → Alertmanager → Boss
                                           ├─ Investigator: live evidence
                                           └─ Knowledge: runbooks and prior incidents
                                                     ↓
                                      diagnosis → human decision
```

## Start with the repository map

- `payment-service/`, `ledger-service/`, `clearing-service/`: Java 17 Spring Boot applications. Each owns its API, business rules, data tables, and migrations.
- `ai-sre-agent/investigator/`: Python live-diagnostics agent.
- `ai-sre-agent/knowledge/`: Python document ingestion, retrieval, and grounded-answer agent.
- `ai-sre-agent/boss/`: Python workflow coordinator, confidence/critic logic, audit, and HTTP API.
- `ai-sre-agent/app.py`: Streamlit user interface for opening incidents and making decisions.
- `infra/` and `docker-compose.yml`: local runtime, edge proxy, messaging, metrics, logs, alerts, and dashboards.
- `scripts/traffic_generator.py`: creates normal and faulty traffic for demos.

## Why this shape?

Payment, accounting, and clearing have different responsibilities and different failure modes. Separate services let each own its rules and storage boundary while exchanging explicit APIs and events. This also gives the SRE demo realistic signals to observe.

The AI work is split by job. One agent reads live systems, one searches approved internal knowledge, and one coordinates and presents the result. That separation makes evidence and recommendations easier to inspect and test than one large prompt that tries to do everything.

## A note about “agents”

Here an agent is a software component with a defined input and output. The Investigator and Knowledge Agent do focused tasks. The Boss is the workflow owner that calls them and manages the incident conversation. They are connected through Python adapter interfaces in `boss/adapters.py`; in the default setup they are in-process calls, not three independent network services.
