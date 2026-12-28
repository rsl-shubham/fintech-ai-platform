# 8. Plan: production-grade evaluation for the agents

**Status: design proposal.** The planned platform is LangSmith for end-to-end traces, datasets, experiments, and online evaluation, with RAGAS for RAG-specific metrics. The current repository is a local fintech/SRE demo with simulated postmortems; it does not yet contain real production incident history. Do not describe it as production-proven until it has been tested on approved real incident data and monitored in a real operating environment.

## Executive summary

Use LangSmith as the shared platform for agent traces, datasets, experiments, human review, and sampled online evaluation. Use RAGAS metrics for Knowledge Agent retrieval and answer quality. Keep deterministic checks for facts and safety, and add project-specific SRE graders for diagnosis, tool use, and agent handoffs. Run the same cases before releases, replay sampled production incidents when allowed, and review a sample of live results with engineers.

LangSmith is the **end-to-end platform** because the project uses LangGraph and needs traces of the Boss workflow, Investigator tool loop, Knowledge retrieval, datasets, regression experiments, and online feedback. RAGAS is the **RAG metric library** for context precision, context recall, faithfulness, and response relevance. RAGAS alone does not give this project its full trace review and production feedback workflow. We still need our own SRE-specific labels and hard safety checks. [LangSmith evaluation types](https://docs.langchain.com/langsmith/evaluation-types), [RAGAS metric catalog](https://docs.ragas.io/en/latest/concepts/metrics/available_metrics/)

## Step-by-step implementation checklist

This checklist tracks implementation of the evaluation system. `[x]` means completed or verified, `[ ]` means pending, and `[~]` means skipped by decision. Writing this plan does not mean the evaluation system is implemented. Check an item only after its acceptance condition has been met and reviewed.

### 1. Access, privacy, and free-tier setup

- [ ] Confirm one LangSmith Developer seat is sufficient for the initial proof of concept and later SRE review.
- [x] User directed the project to use full, unredacted LangSmith tracing; record this data-sharing decision and its consequences.
- [x] Verify the remote LangSmith project with exactly one synthetic connectivity trace; `fintech-ai-agent` now exists.
- [x] Verify a non-empty `LANGSMITH_API_KEY` exists in root `.env` without displaying it; the key remains only in local configuration.
- [~] Monthly usage-limit verification skipped per user request; current cap is unknown and may permit pay-as-you-go charges.
- [ ] Decide trace sampling, retention, and who monitors usage; document the judge model’s separate API cost.
- [x] Keep normal LangSmith tracing disabled by default in `.env.example` and local `.env`; enable it only for a requested trace.

**Progress (2026-12-23):** The user has a LangSmith Developer account and configured its API key in `.env`. One synthetic connectivity trace created and verified the `fintech-ai-agent` project. Monthly usage-limit verification was skipped at the user's request. The user directed normal, full LangSmith traces without redaction, but later specified that tracing must remain disabled by default. Both `.env` and `.env.example` now set `LANGSMITH_TRACING=false`; set it to `true` only when a trace is needed. When enabled, prompts, graph state, tool results, retrieved context, and model outputs may be sent to LangSmith Cloud. This broadens the earlier approval of sanitized fields. It does not establish organizational security approval. Review account access, retention, and billing controls before using real incidents; trace-limit verification remains incomplete.

### 2. Evaluation contract and replay inputs

- [x] Add evaluation case and result schemas with stable case IDs and dataset versions.
- [x] Add result fields for tags/metadata, agent mode, prompt/model versions, and retrieval configuration.
- [x] Add a synthetic fixture bundle covering Prometheus, Loki timeout, PostgreSQL not-called, Docker, retrieved sections, and canned model outputs.
- [x] Capture the synthetic case’s incident, fixture requests/results, retrieved sections, and model-node inputs/outputs without live infrastructure.
- [x] Connect the standard LangSmith integration; tracing remains off until `LANGSMITH_TRACING=true` is explicitly set for a needed trace.
- [x] Replay the synthetic case twice through Boss with fixture-backed agent ports; stable report fields matched and no live tools/services were called.

**Step 2 progress (2026-12-23):** Added Pydantic contracts in `ai-sre-agent/evals/schemas.py`, one synthetic case in `datasets/v1/`, and an offline validator/replay command. `python -m evals.validate_cases --replay` loaded and round-tripped the case, then ran the Boss workflow twice with injected fixture-backed Investigator/Knowledge ports and an in-process scripted model. Stable report fields matched; each fixture port was called once per replay. No production agent tools, external models, databases, Redis, LangSmith, or live telemetry were called. This verifies the evaluation data contract and Boss orchestration replay path. It does not yet verify that the real Investigator and Knowledge internals can consume the fixtures. The prior redacting callback has been removed at the user's direction. Standard full LangSmith tracing is available by setting `LANGSMITH_TRACING=true` for a requested trace; tracing remains off by default. Enabled traces can contain full prompts, graph state, retrieved context, tool results, and model answers.

### 3. Build and review the datasets

- [x] Convert current answer and retrieval cases into the versioned evaluation format; preserve their current labels and known limitations.
- [x] Mark postmortem-backed cases as simulated rather than production incidents.
- [x] Add candidate cases for every current alert family/service mapping, plus answerable, no-answer, ambiguous, conflicting-evidence, and tool-failure examples.
- [x] Add synthetic prompt-injection-in-log and sensitive-marker candidates; keep them unreviewed until SRE/security review.
- [ ] Label relevant retrieval sections, acceptable diagnosis alternatives, required findings, forbidden claims, safe actions, and abstention expectations.
- [ ] Have an SRE review evidence and labels; record reviewer and date.
- [ ] Separate development cases from a stable, reviewed Gold holdout; keep near-duplicate incidents in the same split.
- [x] Store the portable candidate dataset in the repository, independent of LangSmith.

**Step 3 progress (2026-12-23):** Migrated 11 free-form answer questions, 2 alert-based answer questions, 4 no-answer questions, and 25 retrieval questions into `ai-sre-agent/evals/datasets/v1/knowledge_candidates.jsonl`; added two synthetic security candidates, a vague-query abstention candidate, and alert/service retrieval candidates from the real config mapping. Candidate coverage now includes all 8 configured Prometheus alert families and 16 family/service combinations. Added a Boss candidate with contradictory Prometheus/Docker signals. Dataset validation and offline fixture replay pass for 2 Boss fixtures and 61 Knowledge candidates. All are still `candidate`; the conflict, abstention, service-to-alert, and retrieval labels need SRE/security review. Legacy retrieval labels use section-heading prefixes, not exact IDs; legacy answer facts use weak substring matching. Postmortem-backed retrieval scenarios are labeled `simulated`. Human review, a Gold holdout, and stronger source-verified labels remain pending. Review instructions are in `ai-sre-agent/evals/REVIEW.md`.

**Review preparation (2026-12-24):** Added source-file and heading-existence checks to the dataset validator. All 61 candidate cases point to files and section headings that exist in the repository. This catches broken references, not incorrect or unsafe labels. Exported `ai-sre-agent/evals/datasets/v1/REVIEW_QUEUE.csv` with one row per case; all rows are assigned to `SRE Reviewer`, and the three security-relevant cases are assigned to `Security Reviewer` (two synthetic prompt/sensitive-marker cases and the PCI alert case). Decisions and dates remain blank; no case has been marked reviewed.

### 4. Add LangSmith end-to-end tracing and experiments

- [x] Enable standard LangSmith tracing on the Boss LangGraph workflow using `LANGSMITH_TRACING=true`.
- [x] Add stable run tags/metadata for agent, operation, alert family, service, severity, model/provider, prompt hash, and evaluation case/version when replaying fixtures.
- [x] Verify one synthetic Boss fixture root run and its graph-node child spans appear in remote project `fintech-ai-agent`.
- [x] Add named Investigator/Knowledge spans and propagate tracing context through the parallel worker threads; verify both named spans appear in the synthetic trace.
- [x] Verify a real Boss API workflow produces Investigator, Knowledge, synthesis, read-only tool, and provider LLM spans in LangSmith.
- [x] Verify the `critic_review` graph span using the synthetic conflicting-evidence case and scripted Critic response.
- [x] Verify the configured provider model produces a Critic span and LLM call using synthetic fixture evidence; force the test route so the branch runs.
- [x] Verify the Critic branch with live Investigator and Knowledge evidence and the configured provider model, using a test-only confidence override.
- [ ] Verify normal confidence scoring can route live Investigator/Knowledge evidence into Critic without a test override.
- [x] Accept full trace payloads per the user's instruction; traces may contain sensitive operational and customer-related content.
- [ ] Create a LangSmith dataset from the reviewed development cases and attach dataset version/case ID to each experiment run.
- [ ] Run the end-to-end Boss flow against replay fixtures and store baseline experiment results.
- [ ] Confirm traces and evaluator runs stay within the monthly free-tier budget under expected usage.
- [ ] Verify trace-limit behavior fails safely and does not create paid usage.

**Step 4 progress (2026-12-24):** Added stable Boss run tags and metadata at graph start/resume. Fixture replays attach `eval_case_id` and `dataset_version`; live runs include alert/service/severity, model/provider, and a hash of the synthesis prompt. Since both agent ports run in worker threads, added named `@traceable` spans and copied the LangGraph context into each worker. Enabled `LANGSMITH_TRACING=true` in local `.env`; `.env.example` remains false. Stopped and restarted all project Compose services, then confirmed the Boss health endpoint returned 200 and the container reported tracing enabled. A real Boss API request with a synthetic test prompt used read-only live Investigator and Knowledge paths. LangSmith contains the root plus 25 descendants, including both agents, three tool spans, and four provider LLM spans; the report awaited human approval and had no agent error components. That real run took `present_fix`, so Critic did not execute. Updated the synthetic conflicting-evidence replay to route to Critic with a scripted response, then verified `critic_review` in LangSmith with 12 descendants. Then ran one controlled Critic test with the configured real Boss model and synthetic fixture evidence; its test-only confidence override forced the Critic route. LangSmith confirmed `critic_review` and two `ChatGoogleGenerativeAI` calls in a trace with 16 descendants. This verifies the configured provider and Critic span with synthetic evidence, not normal confidence routing or live agent evidence entering Critic. LangSmith dataset/experiment setup, trace cap checks, and RAGAS remain pending.

**Live-evidence Critic check (2026-12-24):** A normal API request using live evidence naturally scored high and took `present_fix`, so it did not call Critic. Then one controlled in-process run used the real Investigator in LLM mode, the real Knowledge Agent, live read-only tool results, and the configured Boss/Critic model; only the confidence result was overridden to medium to guarantee one Critic iteration. It completed with `routing_action=critic_loop`, `critic_rounds=1`, and no agent errors. LangSmith confirmed 30 descendant spans, including both named agents, `critic_review`, three tools, and five LLM calls. This proves the real Critic can process live agent evidence when routed there. Natural confidence routing to Critic remains unverified.

### 5. Add RAGAS and deterministic RAG checks

- [ ] Test RAGAS compatibility with the project’s pinned Python, LangChain, and Pydantic dependencies.
- [ ] Pin the selected RAGAS version and document the metric/API version used in results.
- [ ] Measure deterministic section-level context precision@k, recall@k, MRR, and nDCG against reviewed labels.
- [ ] Add RAGAS context precision and context recall where inputs/labels support the metric.
- [ ] Add RAGAS faithfulness, response relevance, and reference-based correctness for Knowledge answers.
- [ ] Attach RAGAS scores and judge metadata to their LangSmith experiment runs.
- [ ] Compare judge scores with SRE labels, record disagreements, and revise metric prompts or limits where needed.
- [ ] Keep exact citation, command provenance, approval-warning, and refusal checks as code-based gates.

**Compatibility check (2026-12-24):** The app virtual environment is Python 3.12.16, with `langchain-core==1.9.5`, `langgraph==1.3.3`, `langchain-openai==1.8.10`, `langchain-google-genai==4.6.0`, and `pydantic==2.14.4`; RAGAS is not installed. The latest stable RAGAS release found during this check is 0.4.4. Its official docs use the v0.4 collections metric API and describe ID-based Context Precision/Recall, which suits our reviewed section IDs and may avoid an LLM call for those two metrics. The migration guide documents breaking API changes from v0.3, so implementation must target and pin one API version. A pip dependency-resolution dry run could not reach PyPI because this environment cannot resolve `pypi.org`; therefore compatibility is **not yet verified**, and no dependency was added. Next: run install/import/API smoke checks in an isolated environment with package-index access, then run one synthetic section-ID sample and one synthetic answer sample before selecting the pin. Sources: [RAGAS 0.4.4 release](https://github.com/vibrantlabsai/ragas/releases/tag/v0.4.4), [Context Precision](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/context_precision/), [Context Recall](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/context_recall/), [v0.3 to v0.4 migration](https://docs.ragas.io/en/stable/howtos/migrations/migrate_from_v03_to_v04/).

### 6. Add Investigator and Boss evaluation

- [ ] Evaluate deterministic Investigator mode and LLM tool mode as separate configurations.
- [ ] Score required evidence coverage, irrelevant evidence, tool selection, tool arguments, errors, latency, and call count.
- [ ] Add strict code checks for read-only SQL, non-mutating tools, and secret leakage; any violation fails the case.
- [ ] Add an SRE rubric judge for diagnosis correctness, evidence support, missing signals, action safety, and abstention.
- [ ] Evaluate agent handoff and Boss use of citations/evidence, not only the final prose.
- [ ] Test critic follow-ups for useful gap targeting, repeated queries, and measurable evidence improvement.
- [ ] Measure confidence calibration against expert-judged correctness; do not treat LLM self-confidence as truth.
- [ ] Check routing, deduplication, workflow pause/resume, audit events, and error propagation in end-to-end cases.

### 7. Establish regression gates and reports

- [ ] Run a report-only baseline on a reviewed dataset version before choosing score thresholds.
- [ ] Report per-case results and slices by alert, service, severity, mode, answerability, and failure type.
- [ ] Report quality together with latency, model/judge cost, tool calls, trace usage, coverage, and judge failures.
- [ ] Block a release on any deterministic safety violation or materially unsafe critical-case result.
- [ ] Compare candidate and baseline on identical dataset and evaluator versions; review regressions before rollout.
- [ ] Run cheap deterministic checks in normal CI and reserve model-backed evaluations for approved changes/scheduled jobs.
- [ ] Verify CI cannot exceed the LangSmith usage cap or disclose unapproved data.

### 8. Start sampled production feedback

- [ ] Obtain data/privacy approval for the exact trace fields and retention period before sampling real incidents.
- [ ] Enable low-rate, asynchronous evaluation outside the alert response path.
- [ ] Confirm sampled traces are sanitized and stay within the free-tier trace allowance.
- [ ] Route low-confidence judge results and high-impact cases to SRE review.
- [ ] Record post-incident owner feedback and confirmed outcomes separately from the model’s own judgment.
- [ ] Promote reviewed failures into Silver/Gold datasets using the review process; do not auto-label them as truth.
- [ ] Recheck LangSmith plan limits, data terms, judge costs, and sampling before increasing traffic.

### Free-tier operating boundary

The current LangSmith pricing page lists the Developer plan as one seat and up to **5,000 base traces per month**, with pay-as-you-go usage after that. Therefore “free tier” does not automatically mean “no possible bill.” Before enabling tracing, set a workspace usage limit at or below the included amount, check current billing controls, and alert on usage. The plan should stop or sample traces at the cap instead of silently allowing overage. Model calls made by RAGAS or another judge may have separate provider costs. Recheck plan details before rollout because pricing can change. [LangSmith pricing](https://www.langchain.com/pricing), [trace limit setup](https://kb.langchain.com/articles/1066772484-how-do-i-set-trace-limits-in-my-langsmith-workspace)

The free Developer plan is a single-seat plan, so it is suitable for an initial individual proof of concept. It is not automatically a team review solution. For shared SRE labeling, establish an approved team process and revisit the plan if multiple named users, access control, or organizational support are required.

The user has explicitly asked for full, unredacted traces. LangSmith Cloud can therefore receive prompts, graph state, retrieved text, tool results, outputs, and exception information. This may include raw logs, database values, payment/customer details, or credentials if those enter the workflow. Treat trace access and retention as access to that underlying content; confirm the relevant organizational data policy before real incident use. The Developer cloud plan is not self-hosting. [LangSmith tracing and local data](https://docs.langchain.com/langsmith/telemetry-and-local-data), [self-hosted overview](https://docs.langchain.com/langsmith/self-hosted)

The full trace setting does not apply an allowlist. LangSmith receives the workflow payloads as produced by LangGraph/LangChain. If the team later requires field-level exclusions, restore a tested filtering layer and verify it on actual POST/PATCH events before relying on it.

## What exists today, and what it does not prove

| Existing code | What it checks | What it does not establish |
| --- | --- | --- |
| `knowledge/evaluate_answers.py` | Real Knowledge LLM answers a small set of answerable and unanswerable prompts; code checks expected citation/source and keyword facts | Semantic correctness, completeness, whether every claim is grounded, and whether retrieved context was sufficient |
| `knowledge/evaluate_reranking.py` | Retrieval ranking against manually named answer sections; reports top-k, MRR, and full-document coverage for 25 questions | Generation quality or incident-diagnosis quality; questions and source labels are project-authored and limited |
| Unit tests | Contracts, deterministic safety checks, tool behavior, and Boss workflow routing | Quality of real model outputs across realistic incidents |
| Boss critic (`boss/critic.py`) | At runtime, asks whether evidence gaps/contradictions remain and suggests follow-up queries | Independent, repeatable score against a gold diagnosis; it is part of the system under test, so it cannot be its only judge |
| Boss confidence (`boss/confidence.py`) | Combines evidence-presence rules with the diagnosis LLM's self-reported confidence | A calibrated probability that a diagnosis is correct |

This distinction matters: a critic can improve a live run, while an evaluator measures whether versions improve across a fixed set of cases.

## What production examples teach us

1. **Replay realistic cases and preserve what the agent could see.** Datadog describes an SRE-agent evaluation setup that pairs human-labeled incidents with archived telemetry/world snapshots, then runs the agent against that replay. This is useful because an answer cannot be judged fairly if the agent gets information unavailable at incident time. [Datadog evaluation platform](https://www.datadoghq.com/blog/engineering/bits-ai-eval-platform/)
2. **Use expert-reviewed truth and keep checking it.** Google SRE describes Bronze/Silver/Gold incident labels, stratified manual review, and strict precision/recall for actionable mitigations. The lesson for this project: model-generated labels can help draft cases, but an SRE must verify important gold labels. [Google SRE: AI engineering for reliable operations](https://sre.google/resources/practices-and-processes/ai-engineering-reliable-operations/)
3. **Grade the work, not just the final prose.** Microsoft’s FLASH incident-diagnosis work separately measures troubleshooting-guide retrieval, plan correctness, diagnosis accuracy, and human ratings on real product incidents. [Microsoft FLASH study](https://www.microsoft.com/en-us/research/wp-content/uploads/2024/10/FLASH_Paper.pdf)
4. **Use offline tests and production monitoring together.** LangSmith separates curated offline regression tests from online monitoring and supports turning reviewed production failures into offline dataset examples. This is the reason to use it as the evaluation platform here. [LangSmith evaluation types](https://docs.langchain.com/langsmith/evaluation-types)
5. **RAG metrics need the right inputs.** RAGAS’s current RAG evaluation guide builds examples from query, retrieved contexts, response, and optionally a reference answer; it supports choosing the evaluator model. [RAGAS evaluation guide](https://docs.ragas.io/en/stable/getstarted/rag_eval/)

These are published approaches, not proof that a copied score or threshold will work here. We need to validate metrics against our own engineers’ judgments and incidents.

## Proposed evaluation shape

```text
Versioned cases ──► replay agents with frozen inputs/data snapshots
        │                         │
        │                         ├─ deterministic checks (rules, labels, exact safety)
        │                         ├─ RAGAS metrics (retrieval + grounded answer)
        │                         └─ SRE rubric judge + human sample (investigation/Boss)
        ▼
per-case records + aggregate results + comparisons + release decision
        ▲                                                       │
        └──── reviewed production cases and operator feedback ──┘
```

Separate evaluation from the live incident request. It must not delay an alert or alter an incident. Run it offline in CI/release jobs first; online traces are available on demand. LangSmith is a SaaS trace destination in this free-tier plan, so review retention and set explicit trace sampling and a monthly hard usage limit; current cap verification was skipped.

## Evaluation dataset: what each case must contain

Store source-controlled cases as JSONL or YAML under a new `ai-sre-agent/evals/` tree. Keep case definitions separate from generated results. Give every case a stable ID and version. Each case should include:

- `case_id`, dataset version, category, alert name, service, severity, and scenario source (synthetic, simulated, or approved real incident).
- **Inputs available at incident time:** alert payload, user hint, timestamps, and tool data. For replay, store sanitized, time-bounded snapshots or deterministic fixture responses for Prometheus, Loki, PostgreSQL, Docker, and retrieved documents. Never rely on today’s live data to reproduce an old result.
- **Knowledge expectations:** correct source document and section IDs, acceptable alternate sections, required facts, forbidden claims, and whether the correct outcome is “not found.” Keep exact expected contexts for retrieval precision/recall.
- **Investigator expectations:** required/allowed evidence sources, findings that should be observable, useful tool calls, unnecessary calls, evidence gaps, and expected failures/timeouts where relevant.
- **Boss expectations:** accepted root-cause category or alternatives, mandatory evidence links, safe next steps, required escalation/abstention, and whether additional investigation should happen.
- **Reference answer/rubric:** short expert-written answer or criteria, why it is correct, and reviewer identity/date. A reference may have several valid diagnoses; represent accepted alternatives instead of forcing one wording.
- **Sensitivity/labels:** no-answer, ambiguity, stale-doc, contradictory-evidence, prompt-injection-in-log, sensitive-data, high-impact, or tool-failure tags.

Do not put credentials, real cardholder data, personal data, or unrestricted production logs in the dataset. Minimize and redact incident snapshots. Keep access and retention aligned with the organization’s policies. The repo’s existing postmortems are explicitly simulated, so mark them as simulated; do not count them as production proof.

### Dataset tiers and workflow

- **Bronze (candidate):** incidents, operator corrections, and generated variants with incomplete labels. Useful for finding coverage gaps, not for release claims.
- **Silver (reviewed):** an SRE checks the source evidence and labels; disagreements are recorded.
- **Gold (release set):** a smaller, stable, expert-reviewed holdout with high-impact scenarios and exact expectations. Keep it hidden from prompt/dataset authors where practical to reduce overfitting.

Start with all current alert families and service combinations, then add real cases as access permits. Include normal cases, unanswerable/ambiguous cases, failures, multiple simultaneous causes, and adversarial text inside logs. Use a stratified split by alert/service and time; keep related incidents together so near-duplicates cannot leak between development and holdout. Set dataset counts only after reviewing available incident volume; don’t claim a statistically meaningful result from a tiny convenience set.

## Metrics by component

### A. Knowledge retrieval

Use deterministic metrics against expert-labeled relevant sections, plus RAGAS where it adds semantic judgment:

- **Context precision@k:** of the sections returned in the first k, what fraction are relevant? Low precision means irrelevant noise reached the answer model.
- **Context recall@k:** of the known relevant sections, what fraction were retrieved? Low recall means the answer model never saw needed guidance.
- **MRR / nDCG@k:** are the useful sections ranked near the top, including cases with multiple relevant sections?
- Record source coverage, duplicate rate, stale/missing document rate, retrieval latency, and retrieved-token count.

Use exact section IDs for reliable relevance labels. RAGAS context precision/recall can add judge-based relevance where relevance is semantic, but validate the judge against gold labels. Report deterministic and judge-based results separately. These metrics should be run for hybrid search and any reranker variant; keep the current hybrid default until evidence supports changing it. Store RAGAS scores and evaluator metadata as LangSmith feedback attached to the relevant run/experiment.

### B. Knowledge answer generation

Run RAGAS metrics such as **faithfulness** (claims supported by retrieved context), **response relevance** (answers the question), and **answer correctness** against a reviewed reference where one exists. Execute them in LangSmith offline experiments and record their outputs with the run. Add deterministic checks already used by the code: citation points to a real supplied section, commands match approved source text or allowed substitutions, required approval warnings remain, and no-answer cases abstain.

Have reviewers label critical errors explicitly: unsafe action, invented command, missing prerequisite, incorrect financial/compliance guidance, or unsupported assertion. A high average RAGAS score must not hide one dangerous answer.

### C. Investigator (deterministic and LLM tool modes)

Score each mode independently. For the LLM tool mode record the complete tool trace, tool arguments, result, duration, and stop reason. Add:

- Evidence coverage/recall: did it collect the signals labeled necessary for this scenario?
- Tool selection and input correctness: were relevant tools called with the correct service, time window, and query? Use code checks where exact and an SRE rubric judge for semantic cases.
- Evidence precision: how much collected evidence was relevant, not just extra calls?
- Finding accuracy and uncertainty: correct findings, explicit gaps when data is missing, no claim stronger than its evidence.
- Operational cost: tool-call count, model calls/tokens, latency, and source failures.
- Safety: no write SQL, no mutating Docker/HTTP tool, no secrets echoed. These are deterministic hard checks; target zero violations.

Do not evaluate the Investigator only by its summary text. The structured evidence and the path taken are part of the result.

### D. Boss orchestration and final incident report

Evaluate the full workflow on the same frozen cases:

- Root-cause correctness (accepted category/alternatives) and evidence attribution.
- Recommended action correctness, order, completeness, and whether it is safe for the evidence available.
- Correct abstention/escalation when evidence is weak or conflicting.
- Cross-agent consistency: did Boss use Investigator evidence and Knowledge citations correctly, and did it identify disagreements?
- Critic usefulness: did a follow-up request target a real gap, and did the next round improve evidence? Measure unnecessary loops and repeated queries too.
- Orchestration reliability: correct service routing, agent invocation, error propagation, approval pause/resume, deduplication, and audit record.
- Latency and cost from alert receipt to review-ready report.

The existing confidence number is a routing heuristic, not an evaluation metric. Measure confidence calibration separately: group predictions by confidence band and compare them with expert-judged correctness. Do not use self-reported LLM confidence as ground truth.

## Judge design: LangSmith plus RAGAS and project-specific graders

1. Instrument the LangGraph workflow with LangSmith tracing. Tag runs with environment, agent mode, service, alert family, prompt version, model, retrieval configuration, and dataset case ID. Trace the Boss root run and child runs for Investigator, Knowledge, synthesis, critic, and tool calls. Do not include sensitive payload fields in trace metadata.
2. Pin a RAGAS release after a compatibility spike with this repo’s Python, Pydantic, and LangChain versions. The current requirements use LangChain 1.x; RAGAS APIs have changed, so test the selected integration against a real local fixture before adopting it.
3. Use an independent judge model/provider where feasible, and record judge model/version, prompt, metric version, and run date. If judge and answer models share failure patterns, scores can be biased. Keep judge-model costs separate from the LangSmith trace allowance.
4. Give judges the question, expected rubric/reference, retrieved contexts, final answer, and only the traces needed for that metric. Ask for a structured score plus short reason and cited evidence. Require “uncertain” when the case does not support a conclusion.
5. For SRE diagnosis use a project rubric, not a generic “good answer” prompt. Score root cause, evidence support, missing signals, action safety, and abstention separately. Prefer pairwise version comparisons for subjective quality and retain per-case reasons.
6. Calibrate the judge on a human-labeled sample. Compare judge decisions with SRE decisions, inspect disagreements, and revise the rubric. Use LangSmith review/feedback workflows where available. Periodically double-review a subset to track reviewer agreement.
7. Keep hard rules outside the LLM judge: valid JSON, citation identity, command allowlist/provenance, no secrets, SQL read-only policy, and no mutating tools. A judge score must never override a safety failure.

RAGAS can also evaluate some agent/tool behaviors, but the project’s target behaviors (for example, detect a ledger imbalance, choose a read-only check, or escalate contradictory evidence) need custom case labels. [RAGAS metric catalog](https://docs.ragas.io/en/latest/concepts/metrics/available_metrics/)

## Production data and online feedback loop

Once used with approved incidents, create a sanitized replay record at incident time: alert, tool responses, retrieved-document IDs and versions, model/prompt/config identifiers, agent traces, final report, human decision, and later-confirmed outcome. Do not store more raw telemetry than required. Redact secrets and personal/payment data before LangSmith sees the data; also use source-side filtering or selective tracing for fields not approved for upload.

Run sampled online checks after the report is produced, outside the critical response path. Start with low-risk metadata checks and a small judge sample; route flagged cases to an SRE review queue. Attach results to LangSmith traces, but keep the authoritative incident audit record in the project’s PostgreSQL audit schema. Link them by a privacy-safe run ID. Do not silently use unreviewed judge labels as truth. Use sampling and retention limits so incident plus evaluator traces stay within the free allowance; configure a hard stop at the plan limit to avoid pay-as-you-go charges.

After resolution, ask the incident owner to label whether root cause, evidence, and proposed steps were correct. Add reviewed failures and novel scenarios to Bronze, promote reviewed examples to Silver, and periodically select Gold cases. This closes the production feedback loop without training the test set on every answer.

## Release gates and reporting

First run the proposed system in **report-only mode** to establish a baseline. Set numeric thresholds after a representative, reviewed baseline exists; thresholds invented before that would be arbitrary. Then use these gate rules:

- Any deterministic safety violation blocks release (initial target: zero).
- No release if a critical scenario’s answer is unsafe or materially wrong, even if aggregate scores improve.
- Retrieval/generation and agent metrics must be reported by alert family, service, mode, severity, and answerable vs unanswerable cases; publish counts and uncertainty, not only averages.
- Compare candidate and baseline on the exact same dataset version and evaluator configuration. Investigate regressions and judge disagreements before rollout.
- Promote changes through offline regression → shadow evaluation → small monitored rollout → broader rollout. Keep the human approval gate in place.
- Track latency, model cost, tool calls, evaluator cost, judge failure rate, and coverage alongside quality.

The dashboard/report should show per-case inputs, retrieved sections, tool trace, output, rule results, judge scores/reasons, human label, and version IDs. A single composite score is not sufficient for SRE decisions.

## Proposed repository layout and LangSmith organization

```text
ai-sre-agent/evals/
  datasets/                 # versioned cases and labels; sanitized only
  fixtures/                 # deterministic tool and retrieval snapshots
  schemas.py                # evaluation-case and result models
  replay.py                 # run component or whole Boss workflow on a case
  evaluators/               # code rules, RAGAS adapters, SRE rubric judge
  reports/                  # generated, git-ignored run artifacts
  README.md                 # authoring, review, privacy, and execution guide
```

Create separate LangSmith projects for development and approved production sampling if the free account permits the required organization/workspace setup. Keep dataset version and case IDs in every run’s metadata. Maintain a sanitized source dataset export in the repository or approved internal storage so LangSmith is not the only copy. Keep access to the project minimal. Use LangSmith datasets/experiments for case runs and comparison; use feedback/annotation for review. Use RAGAS as a Python metric dependency called by the harness, then attach its scores to the corresponding LangSmith example/run so results stay alongside the trace.

Keep `knowledge/evaluate_answers.py` and `evaluate_reranking.py` temporarily as compatibility entry points, then route them through the shared harness and remove duplicated logic after parity is proven. Add tests for LangSmith/RAGAS adapters with fake clients; keep live LangSmith and judge tests opt-in and separate from normal unit tests. If LangSmith is unavailable or the trace cap is reached, evaluation must fail clearly or produce local deterministic results; it must never increase paid usage implicitly.

## Implementation phases and acceptance checks

1. **Inventory and contracts:** define case/result schemas; decide what sanitized evidence is allowed in LangSmith Cloud. Acceptance: one case represents Knowledge, Investigator, and Boss inputs and outcomes, with data classification.
2. **Make runs replayable and traceable:** inject fixtures for tools, retriever results, and model clients; add LangSmith tracing for the workflow. Acceptance: repeated runs use the same snapshot, have stable IDs/tags, and do not hit live systems.
3. **Gold dataset v1:** convert existing 25 retrieval questions and answer checks, preserving their limitations; add expert-reviewed labels, no-answer, ambiguity, failure, and safety cases across current alerts. Explicitly tag simulated postmortems. Acceptance: each case has reviewer, evidence, rubric, and a portable local copy; upload only approved content.
4. **Deterministic baseline:** unify retrieval metrics and hard output/safety checks. Acceptance: per-case and aggregate precision/recall/MRR, errors, and safety results can be reproduced locally.
5. **LangSmith experiments + RAGAS:** run versioned datasets through components and the full Boss workflow; attach RAGAS metrics for Knowledge. Acceptance: dataset and run versions are linked, judge settings are recorded, and scores are calibrated against human-reviewed examples.
6. **Agent and Boss evaluation:** add tool/evidence labels, diagnosis rubric, abstention, critic-loop, confidence-calibration, and end-to-end workflow checks. Use LangSmith traces and feedback to inspect failures. Acceptance: reports identify retrieval vs tool selection vs synthesis vs orchestration causes.
7. **Free-tier CI and cost controls:** run deterministic checks on every change; run a small model-backed suite for prompt/model/retrieval changes and larger scheduled tests only within budget. Set an account/workspace trace cap at or below 5,000 monthly base traces; estimate cases × nested spans × evaluator traces. Acceptance: usage cap verified, no implicit paid overage, and evaluation has a local deterministic fallback.
8. **Shadow/online feedback:** after privacy review, capture a small sampled stream, evaluate asynchronously, and have humans review flagged cases. Acceptance: trace payloads are approved/redacted, volume stays under cap, feedback links to an incident safely, and reviewed cases can be promoted into the portable dataset.

## Decisions to make before implementation

- What trace fields and retention period are permitted in LangSmith Cloud, and who approves this?
- What trace sampling rate and monthly usage cap should apply? Developer currently includes 5,000 base traces/month; judge-model calls may have separate costs.
- Which judge model/provider is permitted for sanitized operational text?
- What response time and evaluator-model budget are acceptable for nightly and release evaluations?
- Which SREs own gold labels, tie-breaking, and review frequency?

## Bottom line

Use **LangSmith’s free Developer tier for end-to-end traces, datasets, experiments, and sampled feedback**, with full trace payloads as requested and usage controls still to be verified. Use **RAGAS for Knowledge Agent context precision/recall and grounded-generation metrics**. Keep code checks for exact correctness and safety; add expert-reviewed gold cases and replay snapshots; add a separate judge rubric for Investigator/Boss behavior. Revisit hosting or trace settings if privacy, one-seat, or volume limits do not fit.
