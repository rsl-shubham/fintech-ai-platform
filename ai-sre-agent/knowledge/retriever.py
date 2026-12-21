"""
Retriever — the complete search of the Knowledge Agent.

It puts all search steps together:
  1. Hybrid search finds the 20 best chunks (store.py)
  2. The chunks are ranked with one of three methods:
       hybrid    — keep the order from hybrid search
       reranker  — use the order from the reranker model (reranker.py)
       combined  — merge both orders, so a chunk needs support from both
  3. Parent document retrieval: take the best documents from that ranking and return
     them in full, not only the chunks that matched
  4. Two additions that search alone can miss:
       - the main runbook of the firing alert (ALERT_RUNBOOKS in config.py)
       - a document that a found section points to, such as "See `oom-kill.md`"

Why full documents? Small chunks are good for FINDING the right runbook. But the LLM
needs the whole runbook to ANSWER, because the match may be in "Symptoms" while the
answer is in "Fix".

Try it with your own question (from the ai-sre-agent folder):
    python -m knowledge.retriever "refund returns 503"
"""

import re

from knowledge.config import (
    ALERT_RUNBOOKS,
    MAX_LINKED_DOCUMENTS,
    PARENT_DOCUMENTS,
    RANKING_METHOD,
    RERANK_CANDIDATES,
    RRF_K,
)
from knowledge.reranker import rerank
from knowledge.store import get_document_sections, hybrid_search

RANKING_METHODS = ("hybrid", "reranker", "combined")
DOCUMENT_FOLDERS = ("runbooks", "faqs", "architecture", "postmortems")
LINK_PATTERN = re.compile(r"`([\w-]+\.md)`")    # a document name in backticks, such as `oom-kill.md`


def combine_rankings(reranked):
    """
    Merge the hybrid order and the reranker order with RRF, the same formula as in Topic 4:
        score = 1/(60 + position in hybrid) + 1/(60 + position in reranker)

    reranked: the output of rerank() for ALL candidates (it contains the old position too).
    If two chunks have the same score, the one that hybrid search preferred comes first.
    """
    merged = [
        {**result, "combined_score": 1.0 / (RRF_K + result["old_rank"]) + 1.0 / (RRF_K + new_rank)}
        for new_rank, result in enumerate(reranked, start=1)
    ]
    merged.sort(key=lambda r: (-r["combined_score"], r["old_rank"]))
    return merged


def rank_chunks(method, query, candidates, reranker=None):
    """Put the candidate chunks in order, using one of the three methods."""
    if method not in RANKING_METHODS:
        raise ValueError(f"Unknown ranking method '{method}'. Use one of: {', '.join(RANKING_METHODS)}")
    if method == "hybrid":
        return list(candidates)
    if reranker is None:
        raise ValueError(f"The ranking method '{method}' needs the reranker model. Call load_reranker() first.")

    reranked = rerank(reranker, query, candidates, top_k=len(candidates))
    return reranked if method == "reranker" else combine_rankings(reranked)


def best_documents(ranked_chunks, limit=PARENT_DOCUMENTS):
    """The first `limit` different documents, in the order of their best chunk."""
    sources = []
    for chunk in ranked_chunks:
        if chunk["source"] not in sources:
            sources.append(chunk["source"])
        if len(sources) == limit:
            break
    return sources


def load_parent_document(conn, source):
    """
    Put a document back together from its chunks.
    It is read from the database, so the text is always the same text that was searched.
    """
    sections = get_document_sections(conn, source)
    return {
        "source": source,
        "sections": [section["section"] for section in sections],      # headings
        "contents": [section["content"] for section in sections],      # text of each section
        "text": "\n\n".join(f"## {section['content']}" for section in sections),
    }


def linked_document_names(ranked_chunks, chosen_sources, limit=MAX_LINKED_DOCUMENTS, look_at=3):
    """
    Document names that the best chunks of the chosen documents point to, such as `oom-kill.md`.
    Only the best chunks are read, because a whole FAQ points to many documents.
    """
    names = []
    best = [c for c in ranked_chunks if c["source"] in chosen_sources][:look_at]
    for chunk in best:
        for name in LINK_PATTERN.findall(chunk["content"]):
            already_chosen = any(source.endswith("/" + name) for source in chosen_sources)
            if not already_chosen and name not in names:
                names.append(name)
    return names[:limit]


def load_linked_document(conn, name):
    """Find a document by its file name in any folder. Returns None if it does not exist."""
    for folder in DOCUMENT_FOLDERS:
        document = load_parent_document(conn, f"{folder}/{name}")
        if document["sections"]:
            return document
    return None


def retrieve(conn, embedding_model, query, reranker=None, method=RANKING_METHOD,
             limit=PARENT_DOCUMENTS, alert_name=None):
    """
    The full search for one question. The Knowledge Agent sends the result to the LLM.

    Returns a dict with:
      - documents: the documents in full (source, sections, contents, text, reason)
      - chunks:    all ranked chunks, to show why these documents were chosen
    """
    from knowledge.embedder import embed_texts

    query_embedding = embed_texts(embedding_model, [query])[0]
    candidates = hybrid_search(conn, query_embedding, query, top_k=RERANK_CANDIDATES)
    ranked = rank_chunks(method, query, candidates, reranker)
    documents = []

    # 1. The main runbook of the firing alert
    runbook = ALERT_RUNBOOKS.get(alert_name or "")
    if runbook:
        document = load_parent_document(conn, runbook)
        if document["sections"]:
            documents.append({**document, "reason": f"runbook for the alert {alert_name}"})

    # 2. The best documents from search
    chosen = {d["source"] for d in documents}
    for source in best_documents([c for c in ranked if c["source"] not in chosen], limit):
        documents.append({**load_parent_document(conn, source), "reason": "found by search"})

    # 3. A document that a found section points to
    chosen = {d["source"] for d in documents}
    for name in linked_document_names(ranked, chosen):
        document = load_linked_document(conn, name)
        if document and document["source"] not in chosen:
            documents.append({**document, "reason": f"mentioned as `{name}` in a found section"})

    return {"documents": documents, "chunks": ranked}


# ── Main: try one question ─────────────────────────────

if __name__ == "__main__":
    from knowledge.embedder import load_model
    from knowledge.reranker import load_reranker
    from knowledge.store import connect_readonly

    import argparse

    parser = argparse.ArgumentParser(description="Show which documents the Knowledge Agent would use")
    parser.add_argument("question", nargs="*")
    parser.add_argument("--alert", help="name of a firing alert, for example ServiceDown")
    args = parser.parse_args()
    question = " ".join(args.question) or "payment service keeps crashing after deploy"
    search_text = f"{args.alert} {question}" if args.alert else question

    conn = connect_readonly()
    model = load_reranker() if RANKING_METHOD != "hybrid" else None
    result = retrieve(conn, load_model(), search_text, reranker=model, alert_name=args.alert)
    conn.close()

    print(f"\nQUESTION: {question}")
    print(f"RANKING METHOD: {RANKING_METHOD}\n")
    print("Best chunks:")
    for position, chunk in enumerate(result["chunks"][:5], start=1):
        print(f"  #{position}  {chunk['source']} / {chunk['section']}")
    print("\nFull documents for the LLM:")
    for document in result["documents"]:
        print(f"  {document['source']}  ({len(document['sections'])} sections, about {len(document['text']) // 4} tokens)"
              f"  — {document['reason']}")
