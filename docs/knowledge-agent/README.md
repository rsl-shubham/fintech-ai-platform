# Knowledge Agent

The **Knowledge Agent** (`ai-sre-agent/knowledge/`) will search written operational runbooks, compliance policies, and past incident postmortems using Retrieval-Augmented Generation (RAG) and return fix guidance with exact document citations.

---

## Planned Architecture

```text
Query / Alert Context (from Boss Agent)
        │
        ▼
knowledge/agent.py
   ├── chunker.py    (split markdown runbooks into bounded sections)
   ├── embedder.py   (generate vector embeddings)
   ├── store.py      (PostgreSQL rag schema + pgvector + full-text index)
   └── retriever.py  (hybrid vector + keyword search + reranking)
        │
        ▼
KnowledgeReport (agent_name="knowledge", recommended steps, source citations)
```

---

## TODO

- [ ] Implement `ai-sre-agent/knowledge/` (`config.py`, `chunker.py`, `embedder.py`, `store.py`, `retriever.py`, `agent.py`).
- [ ] Add operational runbook markdown files for the core failure scenarios.
- [ ] Add unit tests under `ai-sre-agent/tests/knowledge/test_knowledge_*.py`.
- [ ] Update this document with module details, configuration variables, RAG pipeline flow, and CLI/test commands.
