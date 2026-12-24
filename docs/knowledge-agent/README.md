# Knowledge Agent

The **Knowledge Agent** (`ai-sre-agent/knowledge/`) answers questions about incidents using only our own runbooks, post-mortems, architecture documents and FAQs. The report links recommended steps to document sections and can flag missing evidence. This approach is called **RAG** (Retrieval-Augmented Generation): first find the right documents, then let an LLM write the answer from them.

The agent only reads and recommends. It never runs a command, and a human must approve every fix.

---

## 1. Architecture

```text
LOADING (run again when a document changes)

  25 Markdown documents
        │
        ▼
  chunker.py ──► embedder.py ──► store.py ──► PostgreSQL (rag.chunks)
  split at       384 numbers     text, vector
  headings       per chunk       and keyword index


ANSWERING (every question)

  Caller / CLI (question, alert_name, service)
        │
        ▼
  store.py       hybrid search: vector search + keyword search, merged with RRF
        │
        ▼
  retriever.py   loads full documents: the alert's runbook, the best 2 from search,
                 and 1 document that a found section points to
        │
        ▼
  agent.py       LLM writes an answer ──► our code checks sources and commands
        │
        ▼
  KnowledgeReport (Pydantic JSON: agent_name="knowledge", answer, steps, citations, warnings, errors)
```

---

## 2. Documents

| Folder (`ai-sre-agent/`) | Content |
| :--- | :--- |
| `runbooks/` | How to diagnose and fix a problem. Every alert in `infra/prometheus/alerts.yml` has a runbook |
| `postmortems/` | Past incidents. They are **simulated** and written as training data |
| `architecture/` | How each service works: endpoints, tables, Kafka topics, error codes |
| `faqs/` | Short answers to common questions |

**After changing a document, run `python -m knowledge.store`.** When you add an alert to `alerts.yml`, also add its runbook to `ALERT_RUNBOOKS`; a unit test fails until you do. Search reads the database, not the files. Without this step, the agent keeps using the old text and shows no error.

When the application changes (endpoints, table names, alerts, limits), update these documents too. A wrong runbook leads to a wrong answer.

---

## 3. Safety Model

**Protection of data**
- Searches use the `sre_readonly` user in a read-only session with a 5-second timeout. Only loading documents uses the `fintech` user.
- Passwords and API keys come from `.env` and are removed from error messages.

**Protection against invented answers (hallucination)**
- The prompt allows only facts from the documents, and allows the answer "not found".
- Every section has a number. The LLM returns only numbers, and our code turns them into document names. An invented source is not possible.
- A step without a valid source is removed, with a warning.
- A command that is not in the documents gets `command_verified: false`. Only the service name and its port may be different (`command_adapted: true`).
- A step that the documents say needs a human approval gets `needs_approval: true`. Our code decides this from the documents, not the LLM. If the LLM left the approval out of the step text, the report also gets a warning.

**Limits:** these checks prove that a source exists, not that the LLM understood it correctly. On the free tier of the Gemini API, Google may use the content to improve its products. Do not send real customer data or real logs.

---

## 4. Module Reference

| Module | Responsibility |
| :--- | :--- |
| `config.py` | All settings, read from the root `.env` |
| `chunker.py` | Splits documents at `##` headings. Sections above 1,500 characters are split further |
| `embedder.py` | Turns text into vectors with `all-MiniLM-L6-v2` (runs locally) |
| `store.py` | Table, vector search, keyword search, hybrid search, and reloading all documents |
| `reranker.py` | Optional second ranking with a cross-encoder model. **Switched off**, see section 5 |
| `retriever.py` | The complete search. Returns full documents: the alert's runbook, the best 2 from search, and a linked document |
| `agent.py` | `KnowledgeAgent`, prompt, checks, `KnowledgeReport`, CLI |
| `evaluate_reranking.py` | Measures the search with 25 questions |
| `evaluate_answers.py` | Measures the answers with the real LLM, including questions it must refuse |
| `visualize_embeddings.py` | Draws the runbook chunks as a 2D picture |

Use from Python, for example in the Boss Agent:

```python
from knowledge.agent import KnowledgeAgent

agent = KnowledgeAgent()          # loads the models once, keep this object
report = agent.answer("what should I check first?", alert_name="ClearingDlqPileup", service="clearing-service")
```

Check `report.errors` first. If the LLM cannot be reached, `report.documents_used` still shows which documents to read.

---

## 5. Design Decisions

| Decision | Alternative | Reason |
| :--- | :--- | :--- |
| Split at headings | Fixed-size pieces | Our documents already have clear sections |
| PostgreSQL with `pgvector` | Pinecone, Chroma | Already part of the platform |
| Hybrid search | Vector search only | Finds similar meaning and exact terms such as error codes |
| Full documents for the LLM | Only the 5 best chunks | The answer was included for 24 of 25 test questions, compared to 21 |
| Fixed runbook per alert (`ALERT_RUNBOOKS` in `config.py`) | Search only | Common alerts such as `ServiceDown` appear in many runbooks, so search chose the wrong one |
| Follow links such as "See `oom-kill.md`" | Search only | A short FAQ answer often points to the runbook with the steps |
| No reranker | Cross-encoder reranking | In our test it did not improve the result. It may help with many more documents: set `RANKING_METHOD` in `config.py` and test again |

The test is small, and the questions were written by the same team as the documents. Use it to compare versions, not as proof of quality in real incidents.

---

## 6. Configuration & Usage

### Environment Variables (`.env`)
- `POSTGRES_PASSWORD`, `SRE_READONLY_PASSWORD` (required)
- `PG_HOST` (default `localhost`), `POSTGRES_HOST_PORT` (default `5433`), `POSTGRES_DB`, `POSTGRES_USER`, `SRE_READONLY_USER`
- `GEMINI_API_KEY` (or `GOOGLE_API_KEY`), needed for answers but not for search
- `KNOWLEDGE_LLM_MODEL` (default `gemini-3.5-flash-lite`)

### CLI & Tests (`ai-sre-agent/`)

```zsh
# Load or reload all documents (PostgreSQL must be running)
.venv/bin/python -m knowledge.store

# Ask a question
.venv/bin/python -m knowledge.agent "refund returns 503"
.venv/bin/python -m knowledge.agent --alert ServiceDown --service ledger-service
.venv/bin/python -m knowledge.agent "refund returns 503" --json

# Show only the search result, without the LLM
.venv/bin/python -m knowledge.retriever "refund returns 503"
.venv/bin/python -m knowledge.retriever --alert ServiceDown "what now"

# Unit tests (no database, models or API key needed)
.venv/bin/pytest tests/knowledge -v

# Measure quality after a change
.venv/bin/python -m knowledge.evaluate_reranking
.venv/bin/python -m knowledge.evaluate_answers
```

---

## 7. Key Terms Explained

- **Chunk:** a small part of a document. Here, one section.
- **Embedding (vector):** a list of numbers that represents the meaning of a text. Texts with similar meaning get similar numbers.
- **Keyword search:** PostgreSQL full-text search. It finds exact words. It is not BM25.
- **RRF (Reciprocal Rank Fusion):** merges two ranked lists using only the positions, because the scores of the two searches cannot be compared.
- **Parent document retrieval:** search with small chunks, then give the LLM the full document that they came from.
- **Grounding:** the LLM may only use the text that we give it.
