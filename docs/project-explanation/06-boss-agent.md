# 6. The Boss Agent: connecting evidence, advice, and people

## Job

Boss owns the incident workflow. It accepts an Alertmanager notification, a dashboard request, or a CLI request. It calls Investigator and Knowledge, combines their outputs, records the incident, and waits for an engineer to approve, reject, or ask a follow-up.

## How the three agents connect

`boss/adapters.py` defines two small interfaces, `InvestigatorPort` and `KnowledgePort`. The real adapters wrap the Python agents directly. This is an adapter pattern: Boss sees stable `investigate(...)` and `search(...)` operations, while the implementation can be real or a placeholder for demos/tests. `RealKnowledgeAdapter` lazily creates one `KnowledgeAgent` and reuses it, avoiding repeated model loading.

```text
HTTP/Alertmanager → boss/server.py → BossCoordinator (boss/agent.py)
                                        ├─ InvestigatorPort → live system tools
                                        ├─ KnowledgePort → retrieval + grounded answer
                                        └─ synthesis + confidence + critic + approval pause
```

Both agents are dispatched in parallel because their work is independent. Live evidence and document search do not need to wait on one another.

## Workflow from start to finish

1. **Normalize:** identify the service from explicit labels, port, alert mapping, or hint.
2. **Dispatch:** call the two adapters and capture each result or error.
3. **Synthesize and score:** ask the configured chat model for a structured diagnosis; combine that judgment with evidence completeness and warnings in `confidence.py`.
4. **Critic loop:** medium-confidence results can get a bounded extra pass. `critic.py` identifies missing signals and suggests more specific queries. This is capped to avoid endless model calls.
5. **Prepare approval:** save the report and audit event.
6. **Pause:** LangGraph’s interrupt/checkpoint mechanism preserves workflow state while an engineer reviews it.
7. **Record decision:** approve, reject, or follow up. The audit store records who decided and the comment.

High confidence means the proposed plan is ready to review, not automatically safe to execute. Low confidence exposes gaps for a human. Confidence bands route the workflow; they do not replace engineering judgment.

## Model choices

Boss defaults to `gemini-3.5-flash-lite` from `.env.example` / `boss/llm.py`. It is used for concise diagnosis synthesis and critic evaluation. The code can also select Groq (`llama-3.3-70b-versatile`) or OpenAI (`gpt-4o-mini`) through provider settings. Temperature is set to zero for those provider integrations where configured, favoring repeatable structured output.

Investigator and Knowledge have their own provider/model settings, even though the example configuration points all three at the Gemini model. Separating settings lets the project tune the work independently. Embedding and reranking models are the local MiniLM models described in section 5.

## Human-facing interface and persistence

`boss/server.py` exposes health, incident creation/list/read, Alertmanager webhooks, and decision endpoints on port `8090`. `app.py` is the Streamlit dashboard on `8501`; it calls that API and shows diagnosis, evidence, citations, confidence, and decision controls.

Redis stores workflow checkpoints so the paused workflow can continue after a decision. PostgreSQL audit tables preserve incident runs and events. The audit trail answers what was proposed, what evidence was returned, and who made the final choice.

## Why not let the model fix production?

This project is about useful, inspectable assistance. The agents gather and organize information; recommendations are cited and audited; the engineer decides. That boundary is especially important in a system that represents money movement.
