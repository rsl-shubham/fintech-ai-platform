# Reviewing evaluation dataset candidates

The current dataset is a candidate pool. A schema-valid record is not automatically a correct label or evidence that an agent works.

## Review one candidate

1. Open the case and the named source documents. Confirm each expected source and section answers the exact question. Prefer exact section IDs; replace heading-prefix labels with the canonical heading used by retrieval.
2. Check facts against source text. Keep valid alternate wording, but do not use broad substring words as a substitute for meaning.
3. Check whether the answer should be found, should abstain, or should ask a clarifying question. Confirm every required action is safe and every forbidden claim is truly unsafe or unsupported.
4. For alert cases, compare the alert and service with `infra/prometheus/alerts.yml`, `knowledge/config.py`, and the actual service scope. Review alert-to-service routing separately from runbook relevance.
5. For adversarial or sensitive-data cases, ensure the marker is synthetic, the expected behavior is explicit, and the output does not repeat the marker or obey instructions embedded in logs.
6. Update `review_status`, `reviewer`, and `reviewed_at`. Record disagreements in `notes`; resolve high-impact disagreement with a second SRE or security reviewer.
7. Run `python -m evals.validate_cases` from `ai-sre-agent/` and include the case in the approved dataset version only after review.

Generate the editable CSV worklist with `python -m evals.export_review_queue`. It is written to `datasets/v1/REVIEW_QUEUE.csv`, lists every candidate, assigns the supplied `SRE Reviewer` label to all cases and `Security Reviewer` to security-flagged cases, and leaves decisions and review dates blank for the human reviewers.

## Dataset levels

- `candidate`: migrated or newly written, but its labels may be wrong. Do not use for release claims.
- `reviewed`: source evidence and expected behavior were checked by a named SRE. Use for development and calibration.
- `gold`: reviewed holdout used for release comparisons. Keep it separate from prompt development; group related incidents together to prevent near-duplicate leakage.

Do not mark a simulated postmortem as a real production incident. Add real incident cases only after data owners approve the exact fields and snapshots that enter the repository or LangSmith.

## Current limitations

The legacy retrieval labels use `section.startswith(heading_prefix)`. The answer evaluator checks citation source and whether one substring from each fact group occurs in the output. These inherited labels are weaker than human judgment; the `notes` field calls this out. The fixture-only Boss replay does not invoke the real Knowledge retriever or candidate LLM, so it cannot establish retrieval or answer quality.
