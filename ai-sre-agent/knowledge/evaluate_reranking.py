"""
Evaluate the search — which ranking method is best, and do full documents help?

Compares three ways to rank the chunks:
  hybrid    — the order from hybrid search
  reranker  — the order from the reranker model
  combined  — both orders merged

For each method it also checks parent document retrieval: if the LLM receives the best
2 documents in full, is the answer inside them?

There are two groups of questions, with separate scores:
  ORIGINAL_QUESTIONS — the 15 questions from the first test
  NEW_QUESTIONS      — 10 questions written before any result was seen. Trust these more,
                       because the full document idea came from the results of the first 15.

For each question we wrote down in advance which chunks contain the answer.

Run from the ai-sre-agent folder:
    python -m knowledge.evaluate_reranking

How to read the results:
  - "Answer first", "in top 3", "in top 5"  how often a right chunk is in that position
  - "MRR"                Mean Reciprocal Rank: the average of 1/position of the first right
                         answer. 1.0 means always first, 0.5 means second on average.
  - "In 2 full documents" how often the answer is inside the best 2 documents
"""

import time

from knowledge.config import PARENT_DOCUMENTS, RERANK_CANDIDATES
from knowledge.embedder import embed_texts, load_model
from knowledge.reranker import load_reranker, rerank
from knowledge.retriever import RANKING_METHODS, best_documents, load_parent_document, rank_chunks
from knowledge.store import connect_readonly, hybrid_search

# Each question has a list of (document, start of the section heading).
# A result is right if it matches ANY of them.
ORIGINAL_QUESTIONS = [
    ("how to fix out of memory error", [
        ("runbooks/oom-kill.md", "Fix"),
    ]),
    ("container exited with code 137, is it always a memory problem?", [
        ("runbooks/oom-kill.md", "Description"),
        ("runbooks/oom-kill.md", "Diagnosis Steps"),
        ("faqs/infrastructure-faq.md", "Q: A container stopped"),
    ]),
    ("how do I stop HikariCP connection pool timeouts", [
        ("runbooks/db-pool-exhaustion.md", "Fix"),
        ("faqs/payment-service-faq.md", 'Q: I see "Connection is not available'),
    ]),
    ("which query is blocking the database", [
        ("runbooks/db-pool-exhaustion.md", "Diagnosis Steps"),
        ("runbooks/connection-timeout-cascades.md", "Diagnosis Steps"),
    ]),
    ("got LEDGER_IMBALANCE, do we have to repair the ledger data?", [
        ("runbooks/ledger-imbalance.md", "Fix"),
        ("runbooks/ledger-imbalance.md", "Description"),
    ]),
    ("how to resend messages from clearing.dlq", [
        ("runbooks/kafka-dlq-pileup.md", "Fix"),
    ]),
    ("why did healthy settlements end up in the dead letter queue", [
        ("runbooks/kafka-dlq-pileup.md", "Root Cause"),
        ("runbooks/connection-timeout-cascades.md", "Root Cause"),
        ("architecture/clearing-service.md", "Calls to Other Services"),
        ("postmortems/pm-005-cascading-timeout.md", "Root Cause Analysis"),
    ]),
    ("payment service keeps crashing after deploy", [
        ("runbooks/bad-deploy-error-spike.md", "Diagnosis Steps"),
        ("runbooks/bad-deploy-error-spike.md", "Fix"),
        ("runbooks/config-misconfiguration.md", "Symptoms"),
        ("runbooks/config-misconfiguration.md", "Diagnosis Steps"),
        ("runbooks/config-misconfiguration.md", "Fix"),
    ]),
    ("how to roll back a bad release", [
        ("runbooks/bad-deploy-error-spike.md", "Fix"),
    ]),
    ("new payments fail with 500 but captures still work", [
        ("runbooks/redis-cache-failure.md", "Description"),
        ("runbooks/redis-cache-failure.md", "Symptoms"),
        ("runbooks/redis-cache-failure.md", "Fix"),
        ("faqs/payment-service-faq.md", "Q: New payments return HTTP 500"),
    ]),
    ("I changed an environment variable but the container still uses the old value", [
        ("faqs/infrastructure-faq.md", "Q: I changed a setting"),
        ("runbooks/config-misconfiguration.md", "Root Cause"),
        ("runbooks/config-misconfiguration.md", "Fix"),
    ]),
    ("what does rejection code AM17 mean", [
        ("runbooks/iso20022-rejection-spike.md", "Description"),
        ("runbooks/iso20022-rejection-spike.md", "Root Cause"),
        ("architecture/clearing-service.md", "Batch States and Rejection Codes"),
    ]),
    ("a full card number was found in our logs, what do I do first", [
        ("runbooks/pci-pan-violation.md", "Fix"),
    ]),
    ("refund returns 503 DOWNSTREAM_UNAVAILABLE", [
        ("faqs/payment-service-faq.md", "Q: A refund returns HTTP 503"),
        ("runbooks/connection-timeout-cascades.md", "Symptoms"),
        ("architecture/payment-service.md", "Error Codes"),
        ("architecture/payment-service.md", "Calls to Other Services"),
    ]),
    ("is it safe to run docker volume prune to free disk space", [
        ("runbooks/disk-space-full.md", "Fix"),
        ("faqs/infrastructure-faq.md", "Q: Which Docker commands can delete data?"),
    ]),
]


NEW_QUESTIONS = [
    ("customers can pay but nothing is showing up in the ledger", [
        ("faqs/payment-service-faq.md", "Q: Payments succeed, but the ledger has no entries"),
        ("runbooks/kafka-broker-down.md", "Description"),
        ("runbooks/kafka-broker-down.md", "Symptoms"),
        ("postmortems/pm-003-kafka-consumer-lag.md", "Incident Summary"),
    ]),
    ("clients randomly get 503 during a load test but all services are healthy", [
        ("runbooks/api-rate-limiting.md", "Description"),
        ("runbooks/api-rate-limiting.md", "Symptoms"),
        ("runbooks/api-rate-limiting.md", "Diagnosis Steps"),
        ("runbooks/api-rate-limiting.md", "Fix"),
    ]),
    ("docker shows the service as unhealthy, will it restart by itself?", [
        ("runbooks/health-check-flapping.md", "Description"),
        ("runbooks/health-check-flapping.md", "Fix"),
    ]),
    ("java.net.UnknownHostException: postgres", [
        ("runbooks/dns-resolution-failure.md", "Root Cause"),
        ("runbooks/dns-resolution-failure.md", "Diagnosis Steps"),
        ("runbooks/dns-resolution-failure.md", "Fix"),
    ]),
    ("service is slow and its memory usage keeps climbing", [
        ("runbooks/java-gc-pauses.md", "Root Cause"),
        ("runbooks/java-gc-pauses.md", "Diagnosis Steps"),
        ("runbooks/java-gc-pauses.md", "Fix"),
    ]),
    ("can I restart Kafka without losing messages", [
        ("runbooks/kafka-broker-down.md", "Description"),
        ("runbooks/kafka-broker-down.md", "Fix"),
        ("faqs/infrastructure-faq.md", "Q: Which Docker commands can delete data?"),
    ]),
    ("a customer says his card was charged two times", [
        ("faqs/payment-service-faq.md", "Q: The same customer was charged twice"),
    ]),
    ("what happens to refunds when the ledger is down", [
        ("architecture/payment-service.md", "Calls to Other Services"),
        ("architecture/ledger-service.md", "Calls to Other Services"),
        ("faqs/payment-service-faq.md", "Q: A refund returns HTTP 503"),
        ("runbooks/connection-timeout-cascades.md", "Affected Services"),
        ("runbooks/oom-kill.md", "Affected Services"),
    ]),
    ("how is the platform fee for a merchant payout calculated", [
        ("architecture/ledger-service.md", "Settlement Flow"),
    ]),
    ("did a forgotten open database transaction ever cause an incident", [
        ("postmortems/pm-003-kafka-consumer-lag.md", "Incident Summary"),
        ("postmortems/pm-003-kafka-consumer-lag.md", "Root Cause Analysis"),
    ]),
]


def is_answer(source, section, answers):
    """True if this section of this document is one of the right answers."""
    return any(source == s and section.startswith(start) for s, start in answers)


def find_position(results, answers):
    """Position of the first right chunk (1 = first), or None if there is none."""
    for position, result in enumerate(results, start=1):
        if is_answer(result["source"], result["section"], answers):
            return position
    return None


def answer_in_documents(documents, answers):
    """True if the answer is in one of these full documents."""
    return any(is_answer(d["source"], section, answers) for d in documents for section in d["sections"])


def evaluate(conn, reranker, questions, embeddings):
    """Run all questions with all methods. Returns positions, document hits, text sizes and times."""
    positions = {method: [] for method in RANKING_METHODS}
    in_documents = {method: [] for method in RANKING_METHODS}
    chunk_chars, document_chars, times = [], [], []

    for (question, answers), embedding in zip(questions, embeddings):
        candidates = hybrid_search(conn, embedding, question, top_k=RERANK_CANDIDATES)
        for method in RANKING_METHODS:
            start = time.time()
            ranked = rank_chunks(method, question, candidates, reranker)
            if method == "reranker":
                times.append(time.time() - start)

            documents = [load_parent_document(conn, source) for source in best_documents(ranked)]
            positions[method].append(find_position(ranked, answers))
            in_documents[method].append(answer_in_documents(documents, answers))
            chunk_chars.append(sum(len(r["content"]) for r in ranked[:5]))
            document_chars.append(sum(len(d["text"]) for d in documents))
    return positions, in_documents, chunk_chars, document_chars, times


def print_group(title, questions, positions, in_documents):
    """Print the position of the answer for each question, then the scores."""
    print(f"\n{'=' * 90}\n{title} ({len(questions)} questions)\n{'=' * 90}")
    print("Position of the first right chunk. * = the answer is NOT in the best "
          f"{PARENT_DOCUMENTS} full documents\n")
    print("".join(f"{method:>10}" for method in RANKING_METHODS) + "   question")
    for i, (question, _) in enumerate(questions):
        cells = [f"{positions[m][i] or '-'}{' ' if in_documents[m][i] else '*'}" for m in RANKING_METHODS]
        print("".join(f"{cell:>10}" for cell in cells) + f"   {question}")

    total = len(questions)

    def within(method, limit):
        return f"{sum(1 for p in positions[method] if p is not None and p <= limit)}/{total}"

    rows = [
        ("Answer first", lambda m: within(m, 1)),
        ("Answer in top 3", lambda m: within(m, 3)),
        ("Answer in top 5", lambda m: within(m, 5)),
        ("MRR", lambda m: f"{sum(1 / p for p in positions[m] if p is not None) / total:.2f}"),
        (f"In {PARENT_DOCUMENTS} full documents", lambda m: f"{sum(in_documents[m])}/{total}"),
    ]
    print(f"\n{'':<22}" + "".join(f"{method:>10}" for method in RANKING_METHODS))
    for name, score in rows:
        print(f"{name:<22}" + "".join(f"{score(m):>10}" for m in RANKING_METHODS))


def main():
    conn = connect_readonly()
    all_questions = ORIGINAL_QUESTIONS + NEW_QUESTIONS
    embeddings = embed_texts(load_model(), [question for question, _ in all_questions])
    reranker = load_reranker()
    rerank(reranker, "warm up", [{"source": "x.md", "content": "warm up"}])  # first call is always slow

    split = len(ORIGINAL_QUESTIONS)
    groups = [
        ("ORIGINAL QUESTIONS", ORIGINAL_QUESTIONS, embeddings[:split]),
        ("NEW QUESTIONS", NEW_QUESTIONS, embeddings[split:]),
    ]
    chunk_chars, document_chars, times = [], [], []
    for title, questions, group_embeddings in groups:
        positions, in_documents, chunks, documents, seconds = evaluate(conn, reranker, questions, group_embeddings)
        print_group(title, questions, positions, in_documents)
        chunk_chars += chunks
        document_chars += documents
        times += seconds
    conn.close()

    def tokens(chars):
        return round(sum(chars) / len(chars) / 4)     # about 4 characters per token

    print(f"\n('-' means the answer was not in the top {RERANK_CANDIDATES} chunks)")
    print(f"\nText for the LLM, on average: 5 chunks = about {tokens(chunk_chars)} tokens, "
          f"{PARENT_DOCUMENTS} full documents = about {tokens(document_chars)} tokens")
    print(f"Reranking time: {1000 * sum(times) / len(times):.0f} ms per question on average")


if __name__ == "__main__":
    main()
