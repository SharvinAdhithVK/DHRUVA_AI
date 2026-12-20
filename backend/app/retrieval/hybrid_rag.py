"""
CPU-Optimized Hybrid RAG Retriever (HB §08, PDF pp. 11, 38):
  - Dense retrieval (BGE-M3 / mock) top 20
  - Sparse BM25 lexical retrieval (Hindi/Latin tokenization) top 20
  - Reciprocal Rank Fusion (RRF, k=60)
  - Cross-encoder reranking (BAAI/bge-reranker-v2-m3 / mock)
  - Incremental indexing via PersistentEmbeddingCache (avoids re-embedding unchanged chunks)
"""

import json
import re
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.providers.model_registry import PersistentEmbeddingCache, model_registry

_TOKEN_RE = re.compile(r"[\w\u0900-\u097F]+", re.UNICODE)

_BM25_SYNONYMS: dict[str, tuple[str, ...]] = {
    "fd": ("fixed", "deposit"),
    "rd": ("recurring", "deposit"),
    "soc": ("schedule", "charges"),
    "amb": ("average", "monthly", "balance"),
    "kyc": ("know", "customer", "documents"),
    "cc": ("credit", "card"),
    "dc": ("debit", "card"),
}


def tokenize_multilingual(text: str, expand_synonyms: bool = False) -> list[str]:
    toks = _TOKEN_RE.findall(text.lower())
    if not expand_synonyms:
        return toks
    expanded = list(toks)
    for t in toks:
        if t in _BM25_SYNONYMS:
            expanded.extend(_BM25_SYNONYMS[t])
    return expanded


class ReleaseHybridIndex:
    """Read/build wrapper for a single immutable release directory."""

    def __init__(self, release_id: str, release_dir: str | Path) -> None:
        self.release_id = release_id
        self.release_dir = Path(release_dir)
        self.chroma_dir = self.release_dir / "chroma"
        self.bm25_path = self.release_dir / "bm25.json"
        self._col = None
        self._bm25: Any = None
        self._bm25_ids: list[str] = []
        self._bm25_texts: list[str] = []
        self._bm25_metas: list[dict] = []

    def build_incremental(
        self,
        chunk_ids: list[str],
        texts: list[str],
        metadatas: list[dict],
        cache: PersistentEmbeddingCache | None = None,
        use_real_model: bool | None = None,
    ) -> dict:
        """Build release Chroma + BM25 index reusing cached embeddings for unchanged chunks."""
        import chromadb
        from chromadb.config import Settings as ChromaSettings
        from rank_bm25 import BM25Okapi

        self.chroma_dir.mkdir(parents=True, exist_ok=True)
        vectors, cache_hits = model_registry.embed_texts(
            texts, cache=cache, use_real_model=use_real_model
        )

        client = chromadb.PersistentClient(
            path=str(self.chroma_dir),
            settings=ChromaSettings(allow_reset=False),
        )
        col = client.get_or_create_collection(
            name=f"rel_{self.release_id}",
            metadata={"hnsw:space": "cosine"},
        )
        col.upsert(ids=chunk_ids, documents=texts, metadatas=metadatas, embeddings=vectors)
        self._col = col

        tokenized = [tokenize_multilingual(t) for t in texts]
        bm25_payload = {
            "ids": chunk_ids,
            "texts": texts,
            "metadatas": metadatas,
            "tokenized": tokenized,
        }
        self.bm25_path.write_text(json.dumps(bm25_payload), encoding="utf-8")
        self._bm25_ids = chunk_ids
        self._bm25_texts = texts
        self._bm25_metas = metadatas
        self._bm25 = BM25Okapi(tokenized) if tokenized else None

        return {
            "total_chunks": len(chunk_ids),
            "embedding_cache_hits": cache_hits,
            "newly_embedded": len(chunk_ids) - cache_hits,
            "embedding_dim": len(vectors[0]) if vectors else 0,
        }

    def _ensure_loaded(self) -> None:
        if self._col is None:
            import chromadb
            from chromadb.config import Settings as ChromaSettings

            client = chromadb.PersistentClient(
                path=str(self.chroma_dir),
                settings=ChromaSettings(allow_reset=False),
            )
            self._col = client.get_collection(name=f"rel_{self.release_id}")
        if self._bm25 is None and self.bm25_path.is_file():
            from rank_bm25 import BM25Okapi
            payload = json.loads(self.bm25_path.read_text(encoding="utf-8"))
            self._bm25_ids = payload.get("ids", [])
            self._bm25_texts = payload.get("texts", [])
            self._bm25_metas = payload.get("metadatas", [{} for _ in self._bm25_ids])
            tok = payload.get("tokenized", [])
            self._bm25 = BM25Okapi(tok) if tok else None

    def retrieve(
        self,
        query: str,
        top_k: int = 5,
        dense_k: int = 20,
        sparse_k: int = 20,
        use_real_model: bool | None = None,
        cache: PersistentEmbeddingCache | None = None,
        allow_conditional_rerank: bool = False,
        rerank_pool: int | None = None,
    ) -> list[dict]:
        """Dense top-20 + BM25 top-20 -> RRF (k=60) -> Cross-encoder rerank -> top_k."""
        self._ensure_loaded()
        total = self._col.count() if self._col is not None else 0
        if total == 0 or not query.strip():
            return []

        rrf_k = 60.0
        rrf_scores: dict[str, float] = {}
        candidates: dict[str, dict] = {}

        # 1. Dense candidates (skip disk cache for 1-time user queries)
        q_vecs, _ = model_registry.embed_texts(
            [query], cache=cache, use_real_model=use_real_model, use_cache=False
        )
        dense_res = self._col.query(
            query_embeddings=q_vecs,
            n_results=min(dense_k, total),
            include=["documents", "metadatas", "distances"],
        )
        d_ids = (dense_res.get("ids") or [[]])[0]
        d_docs = (dense_res.get("documents") or [[]])[0]
        d_metas = (dense_res.get("metadatas") or [[]])[0]

        for rank, (cid, doc, meta) in enumerate(zip(d_ids, d_docs, d_metas, strict=False), start=1):
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + (1.0 / (rrf_k + rank))
            candidates[cid] = {"chunk_id": cid, "text": doc, "metadata": meta or {}}

        # 2. Sparse BM25 candidates
        bm25_top3_ids: set[str] = set()
        if self._bm25 is not None and self._bm25_ids:
            q_toks = tokenize_multilingual(query, expand_synonyms=True)
            if q_toks:
                bm_scores = self._bm25.get_scores(q_toks)
                ranked_idx = sorted(
                    range(len(bm_scores)), key=lambda i: bm_scores[i], reverse=True
                )[: min(sparse_k, len(self._bm25_ids))]
                for rank, idx in enumerate(ranked_idx, start=1):
                    if bm_scores[idx] <= 0:
                        break
                    cid = self._bm25_ids[idx]
                    if rank <= 3:
                        bm25_top3_ids.add(cid)
                    rrf_scores[cid] = rrf_scores.get(cid, 0.0) + (1.0 / (rrf_k + rank))
                    if cid not in candidates:
                        candidates[cid] = {
                            "chunk_id": cid,
                            "text": self._bm25_texts[idx],
                            "metadata": self._bm25_metas[idx],
                        }

        # Dampen generic T&C monopoly and incidental minor/merger boilerplate when not asked
        q_low = query.lower()
        asks_minor = any(k in q_low for k in ("minor", "guardian", "child", "student", "kid"))
        asks_fincare = "fincare" in q_low or "merger" in q_low
        has_specific = any(
            "general_tc" not in str((c.get("metadata") or {}).get("canonical_url", "") or (c.get("metadata") or {}).get("title", "")).lower()
            for c in candidates.values()
        )
        for cid, item in candidates.items():
            meta_str = str((item.get("metadata") or {}).get("canonical_url", "") or (item.get("metadata") or {}).get("title", "")).lower()
            txt_low = (item.get("text") or "").lower()
            if has_specific and "general_tc" in meta_str:
                rrf_scores[cid] = rrf_scores.get(cid, 0.0) * 0.65
            if (not asks_minor and ("attains majority" in txt_low or "behalf of the minor" in txt_low or "minor opening" in txt_low)) or (
                not asks_fincare and "fincare small finance bank" in txt_low
            ):
                rrf_scores[cid] = rrf_scores.get(cid, 0.0) * 0.35

        # Deduplicate near-identical chunk texts and apply diversity cap before reranking
        sorted_cids = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)
        fused: list[tuple[str, float]] = []
        seen_texts: set[str] = set()
        pool_limit = max(1, rerank_pool) if rerank_pool is not None else max(top_k, 6)
        for cid, score in sorted_cids:
            norm_txt = " ".join((candidates[cid].get("text") or "").lower().split())[:220]
            if norm_txt in seen_texts:
                continue
            seen_texts.add(norm_txt)
            fused.append((cid, score))
            if len(fused) >= pool_limit:
                break
        fused_items = [candidates[cid] for cid, _ in fused]

        # Optional feature-flagged conditional rerank (disabled by default)
        if settings.ENABLE_CONDITIONAL_RERANK and allow_conditional_rerank and fused:
            top1_id, top1_rrf = fused[0]
            top2_rrf = fused[1][1] if len(fused) > 1 else 0.0
            in_dense_top3 = top1_id in set(d_ids[:3])
            in_bm25_top3 = top1_id in bm25_top3_ids
            if in_dense_top3 and in_bm25_top3 and (top2_rrf == 0.0 or top1_rrf >= 1.15 * top2_rrf):
                return [
                    {
                        **item,
                        "rrf_score": round(rrf_scores[item["chunk_id"]], 6),
                        "rerank_score": None,
                        "rerank_skipped": True,
                    }
                    for item in fused_items[:top_k]
                ]

        # 3. Cross-encoder rerank (default & fallback)
        rerank_scores = model_registry.rerank(
            query, [it["text"] for it in fused_items], use_real_model=use_real_model
        )
        scored = [
            {
                **item,
                "rrf_score": round(rrf_scores[item["chunk_id"]], 6),
                "rerank_score": round(float(rscore), 6),
                "rerank_skipped": False,
            }
            for item, rscore in zip(fused_items, rerank_scores, strict=True)
        ]
        scored.sort(key=lambda x: (x["rerank_score"], x["rrf_score"]), reverse=True)
        # Apply per-document diversity cap (max 2 chunks per source when multiple sources exist)
        diverse: list[dict] = []
        overflow: list[dict] = []
        src_counts: dict[str, int] = {}
        for item in scored:
            sid = str((item.get("metadata") or {}).get("source_id") or "")
            if sid and src_counts.get(sid, 0) >= 2:
                overflow.append(item)
            else:
                if sid:
                    src_counts[sid] = src_counts.get(sid, 0) + 1
                diverse.append(item)
        return (diverse + overflow)[:top_k]
