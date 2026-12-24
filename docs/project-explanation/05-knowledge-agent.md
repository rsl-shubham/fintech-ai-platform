# 5. The Knowledge Agent: what have we learned before?

## Job

The Knowledge Agent searches the project’s runbooks, FAQs, architecture notes, and postmortems. It returns concise guidance with citations to exact source sections. It does not inspect live infrastructure; that is the Investigator’s job.

## Preparing the knowledge library

`knowledge.store` reads Markdown documents, `knowledge.chunker` splits them into sections, and `knowledge.embedder` converts each section into a vector. The rows are stored in PostgreSQL with pgvector. This is an indexing step, run with `python -m knowledge.store` when source documents change.

The configured embedding model is `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions). It is small enough to run locally and quickly for this demo, while turning text with similar meaning into nearby vectors. Changing the model also requires changing the database vector dimensions and rebuilding the stored embeddings.

## Searching and reranking

At question time, the agent embeds the question and runs hybrid search: semantic similarity (pgvector) plus keyword search. Combining both helps retrieve a runbook when wording differs and helps match exact terms such as an alert name or error code.

The configured reranker is `cross-encoder/ms-marco-MiniLM-L6-v2`. A cross-encoder reads the question and each candidate together, which gives a more careful relevance score but costs more than a quick first-pass search. The code is configured to retrieve 20 candidates and keep 5 after reranking. **Current default ranking method is `hybrid`**, so the reranker is available and evaluated but is not applied in the normal default path. `knowledge/evaluate_reranking.py` compares ranking approaches.

The selected documents can include full parent documents and an alert-specific runbook. `knowledge/config.py` maps known alert names to their primary runbooks so an exact alert match is not left to similarity search alone.

## LLM and grounding checks

The default Knowledge LLM is `gemini-3.5-flash-lite`, configured in `knowledge/config.py` and overridable with `KNOWLEDGE_LLM_MODEL`. It turns retrieved text into a short answer and ordered steps. The code asks for a fixed structured answer, then checks sources and commands, derives citations from numbered section IDs, and marks approval requirements found in the documents.

This design keeps retrieval and writing separate: a language model is good at summarizing selected material, while the database and application code control which sources are available and whether citations point to real sections. These checks reduce unsupported advice; they do not prove every interpretation is correct, so the final workflow still requires a person’s decision.

## Why local embedding and reranking models?

The embedding and cross-encoder models run through Sentence Transformers locally, so indexing/search does not require a separate embedding API key. A compact MiniLM family keeps local setup and latency manageable. The external LLM is used for readable synthesis, not to generate the search index.

## Trace it in code

Follow `knowledge/store.py` → `chunker.py` → `embedder.py` to see ingestion. For questions, follow `knowledge/agent.py` → `retriever.py` → `store.py`, then the LLM and answer-validation code in `agent.py`. `knowledge/config.py` is the source of model names and search defaults.
