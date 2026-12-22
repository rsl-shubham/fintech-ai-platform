"""
Reranker puts the search results in a better order.

Hybrid search is fast, but it never reads the question and a chunk together.
The reranker (a cross-encoder model) does exactly that, and gives each chunk a score
for how well it answers the question. This is slower, so it only checks the best
candidates:

    191 chunks → hybrid search → top 20 → reranker → top 5

The reranker can only reorder what it receives. If the right chunk is not in the
top 20, the reranker cannot bring it back.

The complete search is in retriever.py. It decides if and how the reranker is used.
"""

import time

from knowledge.config import (
    RERANK_TOP_K,
    RERANKER_MAX_TOKENS,
    RERANKER_MODEL,
)


def load_reranker():
    """
    Load the cross-encoder model.
    The first run downloads it from Hugging Face. After that it loads from the local cache.
    """
    from sentence_transformers import CrossEncoder

    print(f"Loading reranker model: {RERANKER_MODEL}")
    start = time.perf_counter()
    model = CrossEncoder(RERANKER_MODEL, max_length=RERANKER_MAX_TOKENS)
    print(f"Reranker loaded in {time.perf_counter() - start:.1f}s")
    return model


def build_rerank_text(result):
    """
    Build the text that the reranker reads for one chunk.

    A chunk does not say which document it came from. Many runbooks have a "Fix" section,
    so we add the document name in front:
        "runbooks/oom-kill.md"  →  "oom kill"
    """
    file_name = result["source"].rsplit("/", 1)[-1]
    document_name = file_name.removesuffix(".md").replace("-", " ")
    return f"{document_name}\n{result['content']}"


def rerank(reranker, query, results, top_k=RERANK_TOP_K):
    """
    Score each search result against the question and return the best top_k.

    Each returned result also has:
      - rerank_score: higher is better. It is NOT a percentage and can be negative.
                      Only compare scores that belong to the same question.
      - old_rank:     its position before reranking (1 = first)
    """
    if not results:
        return []

    # One (question, chunk) pair per result. The model reads both texts together.
    pairs = [(query, build_rerank_text(result)) for result in results]
    scores = reranker.predict(pairs, show_progress_bar=False)

    scored = [
        {**result, "rerank_score": float(score), "old_rank": old_rank}
        for old_rank, (result, score) in enumerate(zip(results, scores), start=1)
    ]
    scored.sort(key=lambda r: r["rerank_score"], reverse=True)
    return scored[:top_k]
