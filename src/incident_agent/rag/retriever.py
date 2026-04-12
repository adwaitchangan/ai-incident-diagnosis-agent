"""Retrieve runbook context.

Primary path is ChromaDB vector search over the indexed runbook chunks. A
lightweight keyword fallback (TF-style scoring over the same section chunks)
is used when Chroma / the embedding model isn't available, which keeps the
whole pipeline testable offline and degrades gracefully rather than erroring.
Both paths return the same shape, so the agent doesn't care which ran.
"""
from __future__ import annotations

import glob
import math
import os
import re
from collections import Counter
from dataclasses import dataclass

from incident_agent.config import Settings, load_settings
from incident_agent.rag.chunking import Chunk, chunk_markdown

_WORD = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class RetrievedChunk:
    doc_id: str
    source: str
    section: str
    text: str
    score: float


class RunbookRetriever:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or load_settings()
        self._chroma_collection = None
        self._local_chunks: list[Chunk] | None = None
        self._backend = "unknown"

    def _try_chroma(self):
        if self._chroma_collection is not None:
            return self._chroma_collection
        try:
            import chromadb  # type: ignore

            client = chromadb.PersistentClient(path=self.settings.chroma_path)
            self._chroma_collection = client.get_collection(self.settings.chroma_collection)
            self._backend = "chroma"
            return self._chroma_collection
        except Exception:
            return None

    def _load_local_chunks(self) -> list[Chunk]:
        if self._local_chunks is not None:
            return self._local_chunks
        chunks: list[Chunk] = []
        for path in sorted(glob.glob(os.path.join(self.settings.runbooks_dir, "*.md"))):
            source = os.path.basename(path)
            with open(path, encoding="utf-8") as fh:
                chunks.extend(chunk_markdown(source, fh.read()))
        self._local_chunks = chunks
        self._backend = "keyword"
        return chunks

    def search(self, query: str, k: int | None = None) -> list[RetrievedChunk]:
        k = k or self.settings.rag_top_k
        collection = self._try_chroma()
        if collection is not None:
            return self._search_chroma(collection, query, k)
        return self._search_keyword(query, k)

    @property
    def backend(self) -> str:
        return self._backend

    def _search_chroma(self, collection, query: str, k: int) -> list[RetrievedChunk]:
        res = collection.query(query_texts=[query], n_results=k)
        out: list[RetrievedChunk] = []
        docs = res.get("documents", [[]])[0]
        metas = res.get("metadatas", [[]])[0]
        dists = res.get("distances", [[0.0] * len(docs)])[0]
        for doc, meta, dist in zip(docs, metas, dists):
            out.append(
                RetrievedChunk(
                    doc_id=meta.get("doc_id", meta.get("source", "?")),
                    source=meta.get("source", "?"),
                    section=meta.get("section", "?"),
                    text=doc,
                    score=round(1.0 - float(dist), 4),  # cosine distance -> similarity
                )
            )
        return out

    def _search_keyword(self, query: str, k: int) -> list[RetrievedChunk]:
        chunks = self._load_local_chunks()
        q_terms = Counter(_WORD.findall(query.lower()))
        # idf over chunks so distinctive terms (OOMKilled, throttled) dominate.
        df: Counter[str] = Counter()
        tokenized: list[list[str]] = []
        for c in chunks:
            toks = _WORD.findall(c.text.lower())
            tokenized.append(toks)
            for t in set(toks):
                df[t] += 1
        n = len(chunks)
        scored: list[RetrievedChunk] = []
        for c, toks in zip(chunks, tokenized):
            tf = Counter(toks)
            score = 0.0
            for term, qcount in q_terms.items():
                if term in tf:
                    idf = math.log((1 + n) / (1 + df[term])) + 1
                    score += qcount * tf[term] * idf
            if score > 0:
                scored.append(
                    RetrievedChunk(c.doc_id, c.source, c.section, c.text, round(score, 3))
                )
        scored.sort(key=lambda r: r.score, reverse=True)
        return scored[:k]
