"""
Document Chunker — Topic 1
Splits markdown documents into chunks by section (## headings).
Each chunk = one section with metadata for tracing back to the source.
Handles runbooks, post-mortems, architecture docs, and FAQs.
"""

import os
import re

MAX_CHUNK_SIZE = 1500   # characters — safety net for oversized sections
CHUNK_OVERLAP = 100     # characters — overlap when splitting large sections


def extract_title(text: str) -> str:
    """Extract the document title from the first # heading (not ## or ###)."""
    for line in text.split("\n"):
        line = line.strip()
        if line.startswith("# ") and not line.startswith("## "):
            return line.lstrip("# ").strip()
    return "Untitled"


def split_by_headings(text: str) -> list[tuple[str, str]]:
    """Split document into (heading, content) pairs using ## headings."""
    pattern = re.compile(r"^## .+$", re.MULTILINE)
    matches = list(pattern.finditer(text))

    if not matches:
        return [("Full Document", text.strip())]

    sections = []
    for i, match in enumerate(matches):
        heading = match.group().lstrip("# ").strip()
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        content = text[start:end].strip()
        if content:
            sections.append((heading, content))

    return sections


def split_large_section(text: str) -> list[str]:
    """Fallback: split an oversized section by paragraphs with overlap."""
    paragraphs = text.split("\n\n")
    chunks = []
    current_chunk = ""

    for para in paragraphs:
        para = para.strip()
        if not para:
            continue

        if len(current_chunk) + len(para) + 2 > MAX_CHUNK_SIZE:
            if current_chunk:
                chunks.append(current_chunk.strip())
                # Keep overlap from the end of the current chunk
                overlap = current_chunk[-CHUNK_OVERLAP:] if len(current_chunk) > CHUNK_OVERLAP else current_chunk
                current_chunk = overlap + "\n\n" + para
            else:
                # Single paragraph exceeds limit — take it as-is
                chunks.append(para)
                current_chunk = ""
        else:
            current_chunk = current_chunk + "\n\n" + para if current_chunk else para

    if current_chunk.strip():
        chunks.append(current_chunk.strip())

    return chunks


def chunk_document(file_path: str) -> list[dict]:
    """
    Chunk a single markdown runbook into sections with metadata.
    Returns a list of chunk dicts with 'content' and 'metadata'.
    """
    with open(file_path, "r") as f:
        text = f.read()

    title = extract_title(text)
    sections = split_by_headings(text)
    file_name = os.path.basename(file_path)

    chunks = []
    chunk_index = 0

    for heading, content in sections:
        full_content = f"{heading}\n\n{content}"

        if len(full_content) <= MAX_CHUNK_SIZE:
            chunks.append({
                "content": full_content,
                "metadata": {
                    "document_title": title,
                    "section_heading": heading,
                    "source_file": file_name,
                    "chunk_index": chunk_index,
                },
            })
            chunk_index += 1
        else:
            # Oversized section — split with recursive fallback
            sub_chunks = split_large_section(full_content)
            for j, sub in enumerate(sub_chunks):
                chunks.append({
                    "content": sub,
                    "metadata": {
                        "document_title": title,
                        "section_heading": f"{heading} (part {j + 1})",
                        "source_file": file_name,
                        "chunk_index": chunk_index,
                    },
                })
                chunk_index += 1

    return chunks


def chunk_all_runbooks(runbooks_dir: str) -> list[dict]:
    """Process all .md files in the runbooks directory."""
    all_chunks = []
    for file_name in sorted(os.listdir(runbooks_dir)):
        if file_name.endswith(".md"):
            file_path = os.path.join(runbooks_dir, file_name)
            all_chunks.extend(chunk_document(file_path))
    return all_chunks


def chunk_all_documents(base_dir: str) -> list[dict]:
    """
    Chunk all markdown files from all document folders.
    Looks in: runbooks/, postmortems/, architecture/, faqs/
    Updates source_file to include the subfolder (e.g. 'runbooks/oom-kill.md').
    """
    all_chunks = []
    subdirs = ["runbooks", "postmortems", "architecture", "faqs"]

    for subdir in subdirs:
        dir_path = os.path.join(base_dir, subdir)
        if not os.path.isdir(dir_path):
            print(f"  Skipping {subdir}/ (folder not found)")
            continue

        files = sorted(f for f in os.listdir(dir_path) if f.endswith(".md"))
        print(f"  {subdir}/: {len(files)} files")

        for file_name in files:
            file_path = os.path.join(dir_path, file_name)
            chunks = chunk_document(file_path)

            # Update source_file to include subfolder path
            for chunk in chunks:
                chunk["metadata"]["source_file"] = f"{subdir}/{file_name}"

            all_chunks.extend(chunks)

    return all_chunks


if __name__ == "__main__":
    base_dir = os.path.join(os.path.dirname(__file__), "..")
    print(f"Chunking all documents from: {os.path.abspath(base_dir)}\n")

    chunks = chunk_all_documents(base_dir)

    print(f"\nTotal chunks: {len(chunks)}")
    for i, chunk in enumerate(chunks):
        meta = chunk["metadata"]
        print(f"  [{i}] {meta['source_file']} > {meta['section_heading']} ({len(chunk['content'])} chars)")