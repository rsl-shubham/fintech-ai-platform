"""
Embedder converts text chunks into numerical vectors using an embedding model.

What this does:
  1. Loads the embedding model (all-MiniLM-L6-v2) — downloads it once, cached after that
  2. Takes the text chunks from the chunker
  3. Converts each chunk's text into a vector (list of 384 numbers)
  4. Returns the chunks with their vectors attached

The model and dimensions are set in config.py. After switching models, you must
re-embed all documents (vectors from different models are incompatible —
different number systems).

Test this file on its own (from the ai-sre-agent folder):
    python -m knowledge.embedder
"""

import time

from knowledge.config import EMBEDDING_DIMENSIONS, EMBEDDING_MODEL

# Other models you could set in config.py:
# EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"       # 384 dims, 512 tokens
# EMBEDDING_MODEL = "BAAI/bge-large-en-v1.5"       # 1024 dims, 512 tokens
# For OpenAI models, you'd also change the encode function below.
# ──────────────────────────────────────────────────────────────────────


def load_model():
    """
    Load the embedding model.

    First run: downloads ~80MB model from HuggingFace (takes ~30 seconds).
    After that: loads from local cache instantly.

    Returns a SentenceTransformer model object.
    """
    from sentence_transformers import SentenceTransformer

    print(f"Loading embedding model: {EMBEDDING_MODEL}")
    start = time.perf_counter()
    model = SentenceTransformer(EMBEDDING_MODEL)
    elapsed = time.perf_counter() - start
    print(f"Model loaded in {elapsed:.1f}s")

    return model


def embed_texts(model, texts: list[str]) -> list[list[float]]:
    """
    Convert a list of text strings into vectors.

    How it works:
      - The model reads each text
      - For each text, it outputs a vector of 384 numbers
      - These numbers represent the "meaning" of the text
      - Similar texts get similar numbers

    Args:
        model: the loaded SentenceTransformer model
        texts: list of strings to embed (e.g., our chunk contents)

    Returns:
        list of vectors — each vector is a list of 384 floats
    """
    print(f"Embedding {len(texts)} texts...")
    start = time.perf_counter()

    # model.encode() is the core function:
    #   - It takes a list of strings
    #   - Returns a numpy array of shape (num_texts, 384)
    #   - show_progress_bar=True shows a progress bar for large batches
    #   - batch_size=32 means it processes 32 texts at a time (memory efficient)
    vectors = model.encode(
        texts,
        show_progress_bar=True,
        batch_size=32,
    )

    elapsed = time.perf_counter() - start
    print(f"Embedded {len(texts)} texts in {elapsed:.1f}s")

    # Convert from numpy arrays to plain Python lists (easier to store later)
    return [vec.tolist() for vec in vectors]


def embed_chunks(chunks: list[dict], model=None) -> list[dict]:
    """
    Take chunks from the chunker and add embedding vectors to each one.

    Before:
      chunk = {
          "content": "Fix\n\n1. Increase memory limit...",
          "metadata": {"document_title": "OOM Kill", ...}
      }

    After:
      chunk = {
          "content": "Fix\n\n1. Increase memory limit...",
          "metadata": {"document_title": "OOM Kill", ...},
          "embedding": [0.023, -0.117, 0.871, ...]   ← 384 numbers added
      }

    Args:
        chunks: list of chunk dicts from chunker.py
        model: optional pre-loaded model (loads one if not provided)

    Returns:
        same chunks list, with "embedding" key added to each chunk
    """
    if model is None:
        model = load_model()

    # Extract just the text content from each chunk
    texts = [chunk["content"] for chunk in chunks]

    # Convert all texts to vectors in one batch (more efficient than one at a time)
    vectors = embed_texts(model, texts)

    # Attach each vector to its chunk
    for chunk, vector in zip(chunks, vectors):
        chunk["embedding"] = vector

    return chunks


# ── Main: run this file to test embedding ──────────────────────────────
if __name__ == "__main__":
    from knowledge.chunker import chunk_all_documents
    from knowledge.config import DOCS_BASE_DIR

    # Step 1: Get chunks from the chunker
    print("=" * 60)
    print("STEP 1: Chunking all documents")
    print("=" * 60)
    chunks = chunk_all_documents(str(DOCS_BASE_DIR))
    print(f"Got {len(chunks)} chunks\n")

    # Step 2: Embed all chunks
    print("=" * 60)
    print("STEP 2: Embedding chunks")
    print("=" * 60)
    model = load_model()
    chunks = embed_chunks(chunks, model)

    # Step 3: Verify the results
    print("\n" + "=" * 60)
    print("STEP 3: Verification")
    print("=" * 60)

    # Check that every chunk has an embedding
    all_have_embeddings = all("embedding" in c for c in chunks)
    print(f"All chunks have embeddings: {all_have_embeddings}")

    # Check dimensions
    dims = set(len(c["embedding"]) for c in chunks)
    print(f"Embedding dimensions: {dims}  (expected: {{{EMBEDDING_DIMENSIONS}}})")

    # Show a sample
    sample = chunks[0]
    vec = sample["embedding"]
    print(f"\nSample chunk:")
    print(f"  Source: {sample['metadata']['source_file']}")
    print(f"  Section: {sample['metadata']['section_heading']}")
    print(f"  Content: {sample['content'][:80]}...")
    print(f"  Vector (first 10 of {len(vec)} numbers): {[round(v, 4) for v in vec[:10]]}")

    # Step 4: Test similarity — the whole point of embeddings
    print("\n" + "=" * 60)
    print("STEP 4: Similarity test")
    print("=" * 60)
    print("Testing: does searching by meaning actually work?\n")

    # Embed a search query
    query = "how to fix out of memory error"
    query_vector = embed_texts(model, [query])[0]

    # Calculate similarity between query and every chunk
    # Using cosine similarity: how similar are two vectors (1.0 = identical, 0.0 = unrelated)
    def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
        dot = sum(a * b for a, b in zip(vec_a, vec_b))
        norm_a = sum(a * a for a in vec_a) ** 0.5
        norm_b = sum(b * b for b in vec_b) ** 0.5
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)

    # Score every chunk against the query
    scored = []
    for chunk in chunks:
        score = cosine_similarity(query_vector, chunk["embedding"])
        scored.append((score, chunk))

    # Sort by score (highest first) and show top 5
    scored.sort(key=lambda x: x[0], reverse=True)

    print(f'Query: "{query}"\n')
    print("Top 5 most relevant chunks:")
    for rank, (score, chunk) in enumerate(scored[:5], 1):
        meta = chunk["metadata"]
        print(f"  {rank}. [{score:.4f}] {meta['source_file']} > {meta['section_heading']}")
        print(f"     {chunk['content'][:100]}...")
        print()

    print("Bottom 3 least relevant chunks:")
    for score, chunk in scored[-3:]:
        meta = chunk["metadata"]
        print(f"  [{score:.4f}] {meta['source_file']} > {meta['section_heading']}")
