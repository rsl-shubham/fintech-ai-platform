"""
Vector Store — Topics 3 + 4
Stores embedded chunks in PostgreSQL + pgvector.
Supports three search modes:
  - Vector search  (cosine similarity — searches by meaning)
  - Keyword search  (PostgreSQL full-text search — searches by exact words)
  - Hybrid search   (both combined using Reciprocal Rank Fusion)

Reload all documents and run the test searches (from the ai-sre-agent folder):
    python -m knowledge.store
"""

import psycopg

from knowledge.config import (
    DB_SCHEMA,
    EMBEDDING_DIMENSIONS,
    RRF_K,
    TABLE_NAME,
    load_knowledge_config,
)


# ── Database connections ───────────────────────────────

def connect_admin(cfg=None):
    """
    Connect as the admin user (fintech).
    Use this ONLY to load documents. It can change any table in the database.
    """
    cfg = cfg or load_knowledge_config()
    print(f"Connecting to PostgreSQL at {cfg.pg_host}:{cfg.pg_port}/{cfg.pg_db} as {cfg.admin_user}...")
    conn = psycopg.connect(
        host=cfg.pg_host,
        port=cfg.pg_port,
        dbname=cfg.pg_db,
        user=cfg.admin_user,
        password=cfg.admin_password,
        connect_timeout=5,
        autocommit=True,
    )
    print("Connected.")
    return conn


def connect_readonly(cfg=None):
    """
    Connect as the read-only user (sre_readonly). Use this for every search.

    Two safety layers:
      1. The sre_readonly user only has permission to read.
      2. The session itself is set to read-only.
    Searches that take longer than the timeout are cancelled.
    """
    cfg = cfg or load_knowledge_config()
    return psycopg.connect(
        host=cfg.pg_host,
        port=cfg.pg_port,
        dbname=cfg.pg_db,
        user=cfg.readonly_user,
        password=cfg.readonly_password,
        connect_timeout=5,
        autocommit=True,
        options=f"-c default_transaction_read_only=on -c statement_timeout={cfg.statement_timeout_ms}",
    )


# ── Table setup ────────────────────────────────────────

def create_table(conn):
    """Create the rag.chunks table with vector and full-text search columns."""
    cur = conn.cursor()

    # Ensure pgvector extension exists
    cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")

    # Ensure rag schema exists
    cur.execute(f"CREATE SCHEMA IF NOT EXISTS {DB_SCHEMA};")

    # Create the chunks table
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS {DB_SCHEMA}.{TABLE_NAME} (
            id          SERIAL PRIMARY KEY,
            source      TEXT NOT NULL,
            section     TEXT NOT NULL,
            content     TEXT NOT NULL,
            embedding   vector({EMBEDDING_DIMENSIONS}) NOT NULL,
            search_text tsvector
        );
    """)

    # GIN index for fast full-text search (like an index in a book for keywords)
    cur.execute(f"""
        CREATE INDEX IF NOT EXISTS idx_chunks_search_text
        ON {DB_SCHEMA}.{TABLE_NAME}
        USING GIN (search_text);
    """)

    print(f"Table {DB_SCHEMA}.{TABLE_NAME} is ready (with full-text search).")
    cur.close()


# ── Store ──────────────────────────────────────────────

def store_chunks(conn, chunks):
    """
    Insert embedded chunks into the database.
    Each chunk dict must have: content, metadata (source_file, section_heading), embedding.
    Also builds the tsvector column for keyword search.
    """
    cur = conn.cursor()

    for chunk in chunks:
        meta = chunk["metadata"]
        cur.execute(
            f"""
            INSERT INTO {DB_SCHEMA}.{TABLE_NAME}
                (source, section, content, embedding, search_text)
            VALUES (%s, %s, %s, %s::vector, to_tsvector('english', %s))
            """,
            (
                meta["source_file"],
                meta["section_heading"],
                chunk["content"],
                str(chunk["embedding"]),
                meta["section_heading"] + " " + chunk["content"],  # include heading so words like "fix" are searchable
            ),
        )

    print(f"Stored {len(chunks)} chunks in {DB_SCHEMA}.{TABLE_NAME}.")
    cur.close()


# ── Vector Search (Topic 3) ───────────────────────────

def vector_search(conn, query_embedding, top_k=5):
    """
    Find the top_k most similar chunks by meaning (cosine distance).
    Returns list of dicts with: id, source, section, content, distance, similarity.
    """
    cur = conn.cursor()

    cur.execute(
        f"""
        SELECT id, source, section, content,
               embedding <=> %s::vector AS distance
        FROM {DB_SCHEMA}.{TABLE_NAME}
        ORDER BY distance
        LIMIT %s;
        """,
        (str(query_embedding), top_k),
    )

    results = []
    for row in cur.fetchall():
        results.append({
            "id":         row[0],
            "source":     row[1],
            "section":    row[2],
            "content":    row[3],
            "distance":   row[4],
            "similarity": round(1 - row[4], 4),
        })

    cur.close()
    return results


# Keep old name working (Topic 3 code calls search())
def search(conn, query_embedding, top_k=5):
    """Alias for vector_search — keeps old code working."""
    return vector_search(conn, query_embedding, top_k)


# ── Keyword Search (Topic 4 — new) ────────────────────

def keyword_search(conn, query_text, top_k=5):
    """
    Find chunks that contain ANY of the query words (full-text search).
    Uses OR logic so a chunk matching 'memory' OR 'error' is returned.
    ts_rank scores higher when MORE words match, so the best chunks rise to the top.

    websearch_to_tsquery with 'or' between words:
        'fix or memory or error'  →  'fix' | 'memori' | 'error'

    Returns list of dicts with: id, source, section, content, rank.
    """
    cur = conn.cursor()

    # Join words with 'or' so any word can match (not all required)
    or_query = " or ".join(query_text.split())

    cur.execute(
        f"""
        SELECT id, source, section, content,
               ts_rank(search_text, websearch_to_tsquery('english', %s)) AS rank
        FROM {DB_SCHEMA}.{TABLE_NAME}
        WHERE search_text @@ websearch_to_tsquery('english', %s)
        ORDER BY rank DESC
        LIMIT %s;
        """,
        (or_query, or_query, top_k),
    )

    results = []
    for row in cur.fetchall():
        results.append({
            "id":      row[0],
            "source":  row[1],
            "section": row[2],
            "content": row[3],
            "rank":    row[4],
        })

    cur.close()
    return results


# ── Hybrid Search with RRF (Topic 4 — new) ────────────

def hybrid_search(conn, query_embedding, query_text, top_k=5):
    """
    Combine vector search and keyword search using Reciprocal Rank Fusion (RRF).

    How RRF works:
      1. Run vector search → get ranked list
      2. Run keyword search → get ranked list
      3. For each result, compute: RRF score = 1/(k + rank_position)
      4. If a chunk appears in both lists, add both scores
      5. Sort by combined RRF score — chunks that rank high in BOTH lists win

    Returns list of dicts with: id, source, section, content, rrf_score,
    found_by (which searches found it).
    """
    # Get results from both searches (fetch more than top_k so RRF has enough to work with)
    fetch_k = top_k * 4

    vec_results = vector_search(conn, query_embedding, top_k=fetch_k)
    kw_results = keyword_search(conn, query_text, top_k=fetch_k)

    # Build RRF scores keyed by chunk id
    rrf_scores = {}

    # Score vector search results by their rank position
    for rank, result in enumerate(vec_results, start=1):
        chunk_id = result["id"]
        rrf_scores[chunk_id] = {
            "result":   result,
            "score":    1.0 / (RRF_K + rank),
            "found_by": ["vector"],
        }

    # Score keyword search results by their rank position
    for rank, result in enumerate(kw_results, start=1):
        chunk_id = result["id"]
        rrf_addition = 1.0 / (RRF_K + rank)

        if chunk_id in rrf_scores:
            # Chunk appeared in both lists — add the scores together
            rrf_scores[chunk_id]["score"] += rrf_addition
            rrf_scores[chunk_id]["found_by"].append("keyword")
        else:
            # Chunk only appeared in keyword search
            rrf_scores[chunk_id] = {
                "result":   result,
                "score":    rrf_addition,
                "found_by": ["keyword"],
            }

    # Sort by combined RRF score (highest first) and take top_k
    sorted_results = sorted(rrf_scores.values(), key=lambda x: x["score"], reverse=True)

    final_results = []
    for item in sorted_results[:top_k]:
        result = item["result"]
        result["rrf_score"] = round(item["score"], 6)
        result["found_by"] = " + ".join(item["found_by"])
        final_results.append(result)

    return final_results


# ── Full document (parent document retrieval) ─────────

def get_document_sections(conn, source):
    """
    All chunks of one document, in their original order.
    Returns list of dicts with: section, content.
    """
    cur = conn.cursor()
    cur.execute(
        f"""
        SELECT section, content
        FROM {DB_SCHEMA}.{TABLE_NAME}
        WHERE source = %s
        ORDER BY id;
        """,
        (source,),
    )
    sections = [{"section": row[0], "content": row[1]} for row in cur.fetchall()]
    cur.close()
    return sections


# ── Utilities ──────────────────────────────────────────

def count_chunks(conn):
    """Count how many chunks are stored."""
    cur = conn.cursor()
    cur.execute(f"SELECT COUNT(*) FROM {DB_SCHEMA}.{TABLE_NAME};")
    count = cur.fetchone()[0]
    cur.close()
    return count


def clear_chunks(conn):
    """Delete all chunks. Use when re-embedding after switching models."""
    cur = conn.cursor()
    cur.execute(f"DELETE FROM {DB_SCHEMA}.{TABLE_NAME};")
    cur.close()
    print(f"Cleared all chunks from {DB_SCHEMA}.{TABLE_NAME}.")


def reset_table(conn):
    """Drop and recreate the table. Use when the table schema has changed."""
    cur = conn.cursor()
    cur.execute(f"DROP TABLE IF EXISTS {DB_SCHEMA}.{TABLE_NAME};")
    cur.close()
    print(f"Dropped table {DB_SCHEMA}.{TABLE_NAME}.")
    create_table(conn)


# ── Main: embed-once, then search ──────────────────────

if __name__ == "__main__":
    from knowledge.chunker import chunk_all_documents
    from knowledge.config import DOCS_BASE_DIR
    from knowledge.embedder import embed_chunks, embed_texts, load_model

    # Read the settings first, so a missing .env file is reported immediately
    cfg = load_knowledge_config()

    # Step 1: Chunk ALL documents (runbooks + postmortems + architecture + faqs)
    print("--- Chunking all documents ---")
    chunks = chunk_all_documents(str(DOCS_BASE_DIR))
    print(f"Total chunks: {len(chunks)}")

    # Step 2: Embed all chunks (the model is loaded once and reused for the searches)
    # This happens before the old table is removed, so a failure here loses nothing.
    print("\n--- Embedding chunks ---")
    model = load_model()
    chunks = embed_chunks(chunks, model)

    # Step 3: Replace the old table, using the admin user
    print("\n--- Storing in PostgreSQL ---")
    admin_conn = connect_admin(cfg)
    reset_table(admin_conn)
    store_chunks(admin_conn, chunks)
    admin_conn.close()

    # Step 4: Test all three search methods, using the read-only user
    conn = connect_readonly(cfg)
    print(f"\nSearching as {conn.info.user} (read-only). Chunks in database: {count_chunks(conn)}")

    test_queries = [
        "how to fix out of memory error",              # meaning-based (vector should shine)
        "HikariCP pool timeout 3000ms",                # exact terms (keyword should shine)
        "payment service keeps crashing after deploy"  # both should help (hybrid wins)
    ]

    for query in test_queries:
        print("\n" + "=" * 70)
        print(f"QUERY: '{query}'")
        print("=" * 70)

        query_embedding = embed_texts(model, [query])[0]

        # --- Vector Search ---
        print("\n  --- Vector Search (top 3) ---")
        v_results = vector_search(conn, query_embedding, top_k=3)
        for i, r in enumerate(v_results, 1):
            print(f"    #{i}: {r['source']} / {r['section']}")
            print(f"        Similarity: {r['similarity']}")

        # --- Keyword Search ---
        print("\n  --- Keyword Search (top 3) ---")
        k_results = keyword_search(conn, query, top_k=3)
        if k_results:
            for i, r in enumerate(k_results, 1):
                print(f"    #{i}: {r['source']} / {r['section']}")
                print(f"        Rank: {r['rank']:.4f}")
        else:
            print("    (no keyword matches found)")

        # --- Hybrid Search (RRF) ---
        print("\n  --- Hybrid Search with RRF (top 3) ---")
        h_results = hybrid_search(conn, query_embedding, query, top_k=3)
        for i, r in enumerate(h_results, 1):
            print(f"    #{i}: {r['source']} / {r['section']}")
            print(f"        RRF Score: {r['rrf_score']}  |  Found by: {r['found_by']}")

    conn.close()
    print("\nDone.")
