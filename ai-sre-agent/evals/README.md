# Agent evaluation data contracts and replay fixtures

This folder defines how one evaluation case stores its inputs, expected results, and frozen tool/retrieval/model data. It is the offline contract for later LangSmith experiments and RAGAS scoring. It does not yet execute the Investigator, Knowledge, or Boss agents.

## Files

- `schemas.py` defines versioned Pydantic models for cases, fixture responses, retrieved sections, labels, and result summaries.
- `datasets/v1/*.json` contains portable case files. The first example is wholly synthetic and includes Prometheus, Loki failure, PostgreSQL not-called state, Docker, retrieved text, and canned model outputs.
- `datasets/v1/knowledge_candidates.jsonl` contains migrated answer and retrieval labels, all 8 configured alert families across 16 service combinations, and synthetic safety/ambiguity candidates. All 61 entries are candidates, not SRE-reviewed Gold data. Migrated retrieval rows retain the legacy heading-prefix matching rule; answer rows retain weak substring fact checks.
- `validate_cases.py` validates the case schema, checks unique IDs, and confirms a stable serialization fingerprint without calling a model or service.

Run the local data-only check from `ai-sre-agent/`:

```sh
python -m evals.validate_cases
```

To run the Boss workflow twice with fixture-backed Investigator and Knowledge adapters and an in-process scripted model, use:

```sh
python -m evals.validate_cases --replay
```

This exercises orchestration and compares stable report fields. It does not call real agent tools, the real Knowledge model/retriever, an external LLM, Redis, PostgreSQL, or LangSmith. It is an offline workflow replay, not a measure of model answer quality.

The dataset validator also loads every Knowledge candidate and checks its schema and unique case ID. It does not certify label correctness. Current candidates were migrated from `knowledge/evaluate_answers.py` and `knowledge/evaluate_reranking.py`; reviewers must check every document/section, fact, and abstention label before promoting any case to reviewed or Gold.

See [REVIEW.md](REVIEW.md) for candidate-to-reviewed/Gold rules and the current label limitations.
`python -m evals.export_review_queue` creates an editable CSV with a row for each candidate, assigned SRE/security reviewer labels, and blank sign-off columns.

## Case authoring rules

1. Keep `case_id` stable. Increment `dataset_version` when the dataset changes; do not recycle IDs for unrelated scenarios.
2. Set `scenario_source` accurately: synthetic, simulated, or approved real. The current example is synthetic and is not a gold label.
3. Freeze every data source needed for replay. Represent errors as fixtures too; never let a missing fixture fall through to a live query.
4. Store retrieval text only when it is synthetic or approved. Record stable document/section IDs, ranking position, and relevance labels for retrieval scoring.
5. Store model responses only as synthetic expected examples or approved captured outputs. Later replays should normally call the candidate model and use labels as grading references.
6. Keep secrets, PANs, customer/payment identifiers, raw production logs, unrestricted SQL/results, and unreviewed free-form text out of cases and LangSmith traces.

## LangSmith tracing

Tracing is off by default. When a trace is needed, set `LANGSMITH_TRACING=true` along with `LANGSMITH_API_KEY` and `LANGSMITH_PROJECT` in the root `.env`, then start or restart Boss. The normal LangSmith/LangChain integration records the real graph and model inputs and outputs, so traces can be used to inspect prompts, agent handoffs, retrieved context, tool results, and answers. Treat the project as containing sensitive operational information: only use it where this data sharing is approved, restrict workspace access, and review retention and usage limits. If Boss runs in Docker, restart the Boss container so it reloads `.env`. Set `LANGSMITH_TRACING=false` again when tracing is no longer needed.

Boss graph runs carry metadata for agent, operation, alert family, service, severity, configured model/provider, and a hash of the Boss synthesis prompt. Fixture replays additionally pass `eval_case_id` and `dataset_version` via `BossCoordinator.run_incident(..., trace_metadata=...)`. This helps group trace runs with evaluation cases without putting those labels into the user-facing incident report.

Boss invokes Investigator and Knowledge concurrently in worker threads. The dispatch node copies the LangGraph tracing context to both workers, and `@traceable` creates a named span around each agent call. This lets LangSmith nest agent spans below `dispatch_agents` when tracing is enabled. A real Boss API workflow verified the agent spans, three read-only tool spans, and four provider LLM spans in the remote trace. That run followed the `present_fix` path, so it did not include Critic.

The synthetic conflicting-evidence case exercises the `critic_review` branch with a scripted Critic response and produces a `critic_review` span. This verifies graph routing and trace structure, but not the real Critic model's judgment quality.

A separate controlled run used the configured Boss model and the synthetic fixture, with a test-only confidence override to force the Critic route. LangSmith showed the Critic span and two provider LLM calls. This verifies model and span wiring on synthetic evidence; normal confidence routing into Critic with live agent evidence remains unverified.
7. Have an SRE review labels before treating the case as Silver/Gold. Do not treat a model-generated label as ground truth.

## What this validates today

The validator proves the fixture file conforms to the schema and serializes deterministically. The optional replay proves that Boss can orchestrate fixture-backed agent results repeatably without live I/O. It does **not** prove that the real Investigator or Knowledge implementation can consume these fixtures; adding direct tool/retriever injection into those agents remains later work.
