"""Build the ChromaDB runbook collection.

Run once (or whenever runbooks change):

    python -m incident_agent.rag.indexer

Uses Chroma's default embedding function (all-MiniLM-L6-v2 via ONNX). The
embedding model is downloaded on first run, so this step needs network once.
"""
from __future__ import annotations

import glob
import os

from incident_agent.config import Settings, load_settings
from incident_agent.rag.chunking import chunk_markdown


def build_index(settings: Settings | None = None) -> int:
    settings = settings or load_settings()
    import chromadb  # type: ignore

    client = chromadb.PersistentClient(path=settings.chroma_path)
    # Recreate cleanly so re-indexing is idempotent.
    try:
        client.delete_collection(settings.chroma_collection)
    except Exception:
        pass
    collection = client.create_collection(
        name=settings.chroma_collection,
        metadata={"hnsw:space": "cosine"},
    )

    ids, docs, metadatas = [], [], []
    paths = sorted(glob.glob(os.path.join(settings.runbooks_dir, "*.md")))
    if not paths:
        raise FileNotFoundError(f"no runbooks found in {settings.runbooks_dir!r}")

    for path in paths:
        source = os.path.basename(path)
        with open(path, encoding="utf-8") as fh:
            content = fh.read()
        for i, chunk in enumerate(chunk_markdown(source, content)):
            ids.append(f"{source}::{i}")
            docs.append(chunk.text)
            metadatas.append({"source": chunk.source, "section": chunk.section, "doc_id": chunk.doc_id})

    collection.add(ids=ids, documents=docs, metadatas=metadatas)
    print(f"indexed {len(ids)} chunks from {len(paths)} runbooks into '{settings.chroma_collection}'")
    return len(ids)


if __name__ == "__main__":
    build_index()
