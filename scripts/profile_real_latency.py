"""
Stage-wise latency profiler for DHRUVA AI real-model pipeline (cold vs warm):
  - Input policy
  - Query planning
  - Query embedding (BAAI/bge-m3)
  - Dense retrieval (ChromaDB)
  - BM25 retrieval
  - RRF fusion
  - Cross-encoder reranking (bge-reranker-v2-m3)
  - LLM generation (qwen2.5:3b via Ollama)
  - Claim verification (Banking Trust Gate)
  - Output rendering & privacy scan
"""

import asyncio
import json
import sys
import time
from pathlib import Path

_DHRUVA_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _DHRUVA_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from sqlalchemy import select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.db.models import ActiveRelease, BankingFact, ReleaseMember
from app.policy.guard import evaluate_input_policy
from app.providers.llm_structured import propose_structured_claims
from app.providers.model_registry import PersistentEmbeddingCache, model_registry
from app.retrieval.hybrid_rag import ReleaseHybridIndex, tokenize_multilingual
from app.retrieval.planner import build_query_plan
from app.trust.verifier import ProposedClaim, scan_output_for_secrets, verify_proposed_claims


async def profile_once(query: str, index_cache: dict[str, ReleaseHybridIndex]) -> dict:
    timings: dict[str, float] = {}
    t_total_0 = time.perf_counter()

    # 1. Input policy
    t0 = time.perf_counter()
    pol = evaluate_input_policy(query)
    timings["input_policy_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
    assert pol.allowed

    # 2. Query planner
    t0 = time.perf_counter()
    plan = build_query_plan(query)
    timings["query_planner_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

    async with AsyncSessionLocal() as db:
        active = (await db.execute(select(ActiveRelease).limit(1))).scalar_one()
        rel_id = active.release_id

    rel_dir = _DHRUVA_ROOT / "data" / settings.APP_ENV / "releases" / rel_id
    idx = index_cache.get(rel_id)
    if idx is None:
        t0 = time.perf_counter()
        idx = ReleaseHybridIndex(rel_id, rel_dir)
        idx._ensure_loaded()
        index_cache[rel_id] = idx
        timings["index_load_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
    else:
        timings["index_load_ms"] = 0.0

    # 3. Query embedding
    cache = PersistentEmbeddingCache(settings.EMBED_CACHE_DIR)
    t0 = time.perf_counter()
    q_vecs, _ = model_registry.embed_texts([plan.normalized_query], cache=None, use_real_model=True)
    timings["query_embed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

    # 4. Dense retrieval
    t0 = time.perf_counter()
    total = idx._col.count()
    dense_res = idx._col.query(query_embeddings=q_vecs, n_results=min(20, total), include=["documents", "metadatas"])
    timings["dense_retrieval_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

    # 5. BM25 retrieval
    t0 = time.perf_counter()
    q_toks = tokenize_multilingual(plan.normalized_query)
    bm_scores = idx._bm25.get_scores(q_toks)
    ranked_idx = sorted(range(len(bm_scores)), key=lambda i: bm_scores[i], reverse=True)[:20]
    timings["bm25_retrieval_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

    # 6. RRF fusion
    t0 = time.perf_counter()
    rrf_scores: dict[str, float] = {}
    candidates: dict[str, dict] = {}
    for rank, (cid, doc, meta) in enumerate(
        zip((dense_res.get("ids") or [[]])[0], (dense_res.get("documents") or [[]])[0], (dense_res.get("metadatas") or [[]])[0], strict=False),
        start=1,
    ):
        rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (60.0 + rank)
        candidates[cid] = {"chunk_id": cid, "text": doc, "metadata": meta or {}}
    for rank, i in enumerate(ranked_idx, start=1):
        if bm_scores[i] <= 0:
            break
        cid = idx._bm25_ids[i]
        rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (60.0 + rank)
        candidates.setdefault(cid, {"chunk_id": cid, "text": idx._bm25_texts[i], "metadata": idx._bm25_metas[i]})
    fused = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)[:6]
    fused_items = [candidates[cid] for cid, _ in fused]
    timings["rrf_fusion_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

    # 7. Cross-encoder reranking
    t0 = time.perf_counter()
    scores = model_registry.rerank(plan.normalized_query, [it["text"] for it in fused_items], use_real_model=True)
    ranked = sorted(zip(fused_items, scores, strict=True), key=lambda x: x[1], reverse=True)[:3]
    timings["rerank_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

    # 8. LLM generation (Ollama qwen2.5:3b)
    ev_items = [{"evidence_id": f"ev_{it['chunk_id']}", "statement": it["text"][:350]} for it, _ in ranked]
    prev = settings.MODEL_PROVIDER
    settings.MODEL_PROVIDER = "local_openai_compat"  # type: ignore[assignment]
    t0 = time.perf_counter()
    try:
        proposed = propose_structured_claims(plan.normalized_query, ev_items, language=plan.detected_language)
    finally:
        settings.MODEL_PROVIDER = prev  # type: ignore[assignment]
    timings["llm_generation_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

    # 9. Claim verification
    t0 = time.perf_counter()
    async with AsyncSessionLocal() as db:
        verified, citations, _ = await verify_proposed_claims(db, proposed.claims)
    timings["claim_verification_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

    # 10. Render + privacy scan
    t0 = time.perf_counter()
    rendered = " ".join(f"{c.statement} [{', '.join(c.evidence_ids)}]." for c in verified)
    _ = scan_output_for_secrets(rendered)
    timings["render_privacy_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

    timings["total_ms"] = round((time.perf_counter() - t_total_0) * 1000.0, 2)
    return {"release_id": rel_id, "chunks_in_index": total, "timings": timings, "verified_claims": len(verified)}


async def main() -> None:
    cache: dict[str, ReleaseHybridIndex] = {}
    q = "What are the AU Bank UPI terms and conditions for customer liability?"
    cold = await profile_once(q, cache)
    warm = await profile_once(q, cache)
    out = {"cold_run": cold, "warm_run": warm}
    out_path = _DHRUVA_ROOT / "evaluation" / "results" / "stage_latency_profile.json"
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
