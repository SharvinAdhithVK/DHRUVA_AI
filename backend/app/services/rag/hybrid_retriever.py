"""
Advanced Hybrid RAG Retriever for DHRUVA AI.
Combines:
  1. Dense vector search in ChromaDB (cosine similarity)
  2. Sparse lexical search via BM25Okapi
  3. Reciprocal Rank Fusion (RRF) + configurable dense/sparse weighting
Adapted from MiniALM's semantic_memory.py and rag_retriever.py.
"""

import logging
import os
import re
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings
from rank_bm25 import BM25Okapi

from app.core.config import settings
from app.services.llm_service import llm_service

logger = logging.getLogger(__name__)


def _tokenize(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def _sanitize_metadata(meta: dict[str, Any] | None) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for k, v in (meta or {}).items():
        if v is None:
            continue
        clean[k] = v if isinstance(v, (str, int, float, bool)) else str(v)
    return clean


class HybridRetriever:
    """ChromaDB + BM25 Hybrid RAG index and retriever."""

    def __init__(
        self,
        persist_dir: str | None = None,
        collection_name: str | None = None,
    ) -> None:
        self.persist_dir = persist_dir or settings.CHROMA_PERSIST_DIR
        self.collection_name = collection_name or settings.CHROMA_COLLECTION
        os.makedirs(self.persist_dir, exist_ok=True)

        self.client = chromadb.PersistentClient(
            path=self.persist_dir,
            settings=ChromaSettings(allow_reset=False),
        )
        self.collection = self.client.get_or_create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": "cosine"},
        )

        # In-memory BM25 index synchronized with ChromaDB documents
        self._bm25_ids: list[str] = []
        self._bm25_docs: list[str] = []
        self._bm25_metas: list[dict[str, Any]] = []
        self._bm25: BM25Okapi | None = None
        self.rebuild_sparse_index()

    def rebuild_sparse_index(self) -> int:
        """Load all chunks from ChromaDB into the in-memory BM25 index."""
        try:
            data = self.collection.get(include=["documents", "metadatas"])
            ids = data.get("ids") or []
            docs = data.get("documents") or []
            metas = data.get("metadatas") or []
        except Exception as exc:
            logger.warning("Failed to load ChromaDB chunks for BM25: %s", exc)
            ids, docs, metas = [], [], []

        self._bm25_ids = list(ids)
        self._bm25_docs = list(docs)
        self._bm25_metas = [m or {} for m in metas]

        if self._bm25_docs:
            tokenized = [_tokenize(d) for d in self._bm25_docs]
            self._bm25 = BM25Okapi(tokenized)
        else:
            self._bm25 = None
        return len(self._bm25_ids)

    def add_chunks(
        self,
        ids: list[str],
        texts: list[str],
        metadatas: list[dict[str, Any]],
    ) -> int:
        """Embed and upsert chunks into ChromaDB, then refresh BM25."""
        if not texts:
            return 0
        embeddings = llm_service.embed_texts(texts)
        clean_metas = [_sanitize_metadata(m) for m in metadatas]
        self.collection.upsert(
            ids=ids,
            documents=texts,
            metadatas=clean_metas,
            embeddings=embeddings,
        )
        self.rebuild_sparse_index()
        return len(texts)

    def delete_by_doc_id(self, doc_id: str) -> None:
        self.collection.delete(where={"doc_id": doc_id})
        self.rebuild_sparse_index()

    def stats(self) -> dict[str, Any]:
        return {
            "collection_name": self.collection_name,
            "total_chunks": self.collection.count(),
            "sparse_index_size": len(self._bm25_ids),
        }

    def retrieve(
        self,
        query: str,
        top_k: int | None = None,
    ) -> list[dict[str, Any]]:
        """
        Execute dense + sparse retrieval and fuse with Reciprocal Rank Fusion (RRF).
        """
        k = top_k or settings.RAG_TOP_K
        total = self.collection.count()
        if total == 0 or not query.strip():
            return []

        n_candidates = min(max(k * 3, 10), total)
        rrf_k = 60.0
        scores: dict[str, float] = {}
        payloads: dict[str, dict[str, Any]] = {}

        # 1. Dense retrieval (ChromaDB)
        query_emb = llm_service.embed_texts([query])[0]
        dense_res = self.collection.query(
            query_embeddings=[query_emb],
            n_results=n_candidates,
            include=["documents", "metadatas", "distances"],
        )
        d_ids = (dense_res.get("ids") or [[]])[0]
        d_docs = (dense_res.get("documents") or [[]])[0]
        d_metas = (dense_res.get("metadatas") or [[]])[0]
        d_dists = (dense_res.get("distances") or [[]])[0]

        for rank, (cid, doc, meta, dist) in enumerate(
            zip(d_ids, d_docs, d_metas, d_dists, strict=False), start=1
        ):
            sim = max(0.0, 1.0 - float(dist))
            if sim < settings.RAG_MIN_SIMILARITY and len(d_ids) > 1:
                continue
            scores[cid] = scores.get(cid, 0.0) + settings.RAG_DENSE_WEIGHT * (1.0 / (rrf_k + rank))
            payloads[cid] = {"text": doc, "metadata": meta or {}, "dense_sim": sim}

        # 2. Sparse retrieval (BM25)
        if self._bm25 is not None and self._bm25_ids:
            q_tokens = _tokenize(query)
            if q_tokens:
                bm25_scores = self._bm25.get_scores(q_tokens)
                ranked_idx = sorted(
                    range(len(bm25_scores)),
                    key=lambda i: bm25_scores[i],
                    reverse=True,
                )[:n_candidates]
                for rank, idx in enumerate(ranked_idx, start=1):
                    if bm25_scores[idx] <= 0:
                        break
                    cid = self._bm25_ids[idx]
                    scores[cid] = scores.get(cid, 0.0) + settings.RAG_SPARSE_WEIGHT * (
                        1.0 / (rrf_k + rank)
                    )
                    if cid not in payloads:
                        payloads[cid] = {
                            "text": self._bm25_docs[idx],
                            "metadata": self._bm25_metas[idx],
                            "dense_sim": 0.0,
                        }

        # 3. Sort fused results
        ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)[:k]
        results: list[dict[str, Any]] = []
        for cid, rrf_score in ranked:
            item = payloads[cid]
            meta = item["metadata"]
            results.append(
                {
                    "doc_id": str(meta.get("doc_id", cid)),
                    "title": str(meta.get("title", "Knowledge Source")),
                    "source": str(meta.get("source_path", "knowledge_base")),
                    "chunk_index": int(meta.get("chunk_index", 0)),
                    "snippet": item["text"],
                    "score": round(float(rrf_score), 6),
                }
            )
        return results
