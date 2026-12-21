"""
Visualize Embeddings — See how chunks cluster by meaning.

What this does:
  1. Chunks and embeds all runbooks (same as embedder.py)
  2. Squishes 384 dimensions down to 2 using PCA (so we can plot it)
  3. Draws a scatter plot — each dot is a chunk, colored by which runbook it came from
  4. Chunks from the same runbook should cluster together (similar meaning)
  5. Also plots a search query to show which chunks it lands near

Run from the ai-sre-agent folder:
    python -m knowledge.visualize_embeddings
"""

import matplotlib.pyplot as plt
from sklearn.decomposition import PCA
import numpy as np

from knowledge.chunker import chunk_all_runbooks
from knowledge.config import DOCS_BASE_DIR
from knowledge.embedder import embed_chunks, embed_texts, load_model


def main():
    # ── Step 1: Chunk and embed ───────────────────────────────────────────
    print("Chunking and embedding runbooks...")
    model = load_model()
    chunks = chunk_all_runbooks(str(DOCS_BASE_DIR / "runbooks"))
    chunks = embed_chunks(chunks, model)
    print(f"Got {len(chunks)} embedded chunks\n")

    # ── Step 2: Reduce 384 dimensions → 2 dimensions ─────────────────────
    # PCA (Principal Component Analysis) finds the 2 "directions" in the
    # 384-dimensional space that capture the most variation between vectors.
    # Think of it like taking a 3D object and finding the best angle to
    # photograph it so you can see the most detail in a flat 2D photo.

    vectors = np.array([c["embedding"] for c in chunks])
    pca = PCA(n_components=2)
    points_2d = pca.fit_transform(vectors)

    # ── Step 3: Also embed a search query so we can plot it ───────────────
    query = "how to fix out of memory error"
    query_vector = embed_texts(model, [query])[0]
    query_2d = pca.transform(np.array([query_vector]))[0]

    # ── Step 4: Assign colors by source file ──────────────────────────────
    # The 5 demo scenarios get their own color. All other runbooks are gray.

    color_map = {
        "oom-kill.md": "#e74c3c",              # red
        "db-pool-exhaustion.md": "#3498db",    # blue
        "ledger-imbalance.md": "#2ecc71",      # green
        "kafka-dlq-pileup.md": "#f39c12",      # orange
        "bad-deploy-error-spike.md": "#9b59b6", # purple
    }

    # ── Step 5: Draw the plot ─────────────────────────────────────────────
    fig, ax = plt.subplots(figsize=(14, 10))

    # Plot each chunk as a dot
    for i, chunk in enumerate(chunks):
        source = chunk["metadata"]["source_file"]
        color = color_map.get(source, "#999999")
        section = chunk["metadata"]["section_heading"]

        ax.scatter(points_2d[i, 0], points_2d[i, 1],
                   c=color, s=100, alpha=0.7, edgecolors="white", linewidth=0.5)

        # Label each dot with its section name (shortened)
        short_label = section[:15] + "..." if len(section) > 15 else section
        ax.annotate(short_label, (points_2d[i, 0], points_2d[i, 1]),
                    fontsize=6, alpha=0.8,
                    xytext=(5, 5), textcoords="offset points")

    # Plot the search query as a star
    ax.scatter(query_2d[0], query_2d[1],
               c="black", s=300, marker="*", zorder=5, label=f'Query: "{query}"')
    ax.annotate(f'QUERY: "{query}"', (query_2d[0], query_2d[1]),
                fontsize=8, fontweight="bold",
                xytext=(10, 10), textcoords="offset points",
                arrowprops=dict(arrowstyle="->", color="black"))

    # Add legend for runbook colors
    for source, color in color_map.items():
        name = source.replace(".md", "").replace("-", " ").title()
        ax.scatter([], [], c=color, s=100, label=name)

    ax.legend(loc="upper left", fontsize=9, framealpha=0.9)
    ax.set_title("Embedding Visualization — Each Dot is a Chunk\n"
                 "(Chunks with similar meaning are closer together)",
                 fontsize=14, fontweight="bold")
    ax.set_xlabel("PCA Dimension 1")
    ax.set_ylabel("PCA Dimension 2")
    ax.grid(True, alpha=0.3)

    plt.tight_layout()
    plt.savefig(DOCS_BASE_DIR / "embedding_visualization.png", dpi=150, bbox_inches="tight")
    print("\nSaved: embedding_visualization.png")
    print("The black star is your search query — notice which colored dots it's closest to!")
    plt.show()


if __name__ == "__main__":
    main()
