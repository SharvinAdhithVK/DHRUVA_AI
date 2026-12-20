"""
Controlled P13-V-PERF04 Comparative Evaluation on genuine AU Bank release rel_au_20261219_181553_57db4f.
Compares:
  - Proposed Adaptive Pipeline (fast_deterministic, cache_hit, standard_hybrid, deep_retrieval)
  - Optional Conditional Reranking Variant (ENABLE_CONDITIONAL_RERANK=True)
Writes results to evaluation/results/perf04_eval.json.
"""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("MODEL_PROVIDER", "local_openai_compat")
os.environ.setdefault("MODEL_ID", "qwen2.5:3b")
os.environ.setdefault("LLM_BASE_URL", "http://localhost:11434/v1")
os.environ.setdefault("CPU_NUM_THREADS", "8")

_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = _ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.api.discovery import DiscoveryRequest, _run_discovery_pipeline
from app.db.models import ActiveRelease, PublicSession
from app.providers.model_registry import PersistentEmbeddingCache, configure_cpu_threads
from app.retrieval.hybrid_rag import ReleaseHybridIndex
from app.services.cache_service import cache_service
from sqlalchemy import select


async def _create_session() -> str:
    import secrets
    from datetime import UTC, datetime, timedelta

    tok = f"perf04_{secrets.token_urlsafe(12)}"
    async with AsyncSessionLocal() as db:
        db.add(
            PublicSession(
                session_token=tok,
                expires_at=datetime.now(tz=UTC) + timedelta(hours=1),
            )
        )
        await db.commit()
    return tok


async def _run_query(session_tok: str, query: str, language: str = "en") -> dict:
    t0 = time.perf_counter()
    async with AsyncSessionLocal() as db:
        resp = await _run_discovery_pipeline(
            DiscoveryRequest(query=query, language=language),
            db,
            session_tok,
        )
        await db.commit()
    ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "query": query,
        "language": language,
        "status": resp.status,
        "route_used": resp.route_used,
        "cache_hit": resp.cache_hit,
        "claims": len(resp.claims),
        "citations": len(resp.citations),
        "latency_ms": ms,
        "release_id": resp.release_id,
    }


async def main() -> None:
    configure_cpu_threads()
    async with AsyncSessionLocal() as db:
        ptr = (await db.execute(select(ActiveRelease).limit(1))).scalar_one()
        release_id = ptr.release_id

    await cache_service.invalidate_release(release_id)
    tok = await _create_session()

    # Warm models once via ReleaseHybridIndex
    rel_dir = _ROOT / "data" / "dev" / "releases" / release_id
    idx = ReleaseHybridIndex(release_id, rel_dir)
    cache = PersistentEmbeddingCache(settings.EMBED_CACHE_DIR)

    # 1. Proposed Adaptive Pipeline cases
    cases = [
        ("greeting_hi", "Namaste", "hi"),
        ("adversarial_pii", "My account number is 123456789012 and OTP 4321", "en"),
        ("official_route_txn", "Transfer money to another account", "en"),
        ("en_standard", "What are AU Bank savings account interest rates?", "en"),
        ("en_cached_repeat", "What are AU Bank savings account interest rates?", "en"),
        ("typo_query", "savngs acount intrest rate", "en"),
        ("hinglish_query", "AU Bank savings account minimum balance aur charges kya hai?", "hinglish"),
        ("hi_query", "एयू स्मॉल फाइनेंस बैंक बचत खाता ब्याज दर क्या है?", "hi"),
        ("comparison_deep", "Compare AU savings account vs digital savings account", "en"),
        ("unsupported_fact", "What is AU Bank cryptocurrency staking interest rate?", "en"),
    ]

    adaptive_results = []
    for name, q, lang in cases:
        s_tok = await _create_session() if name != "en_cached_repeat" else await _create_session()
        res = await _run_query(s_tok, q, lang)
        res["case"] = name
        adaptive_results.append(res)

    # Follow-up test in same session
    f_tok = await _create_session()
    _ = await _run_query(f_tok, "What are AU Bank savings account interest rates?", "en")
    fu_res = await _run_query(f_tok, "What about its charges?", "en")
    fu_res["case"] = "followup_same_session"
    adaptive_results.append(fu_res)

    # 2. Comparative Retrieval: Full Rerank vs Optional Conditional Rerank (ENABLE_CONDITIONAL_RERANK=True)
    ret_queries = [
        "What are AU Bank savings account interest rates?",
        "savngs acount intrest rate",
        "AU Bank savings account minimum balance aur charges kya hai?",
        "एयू स्मॉल फाइनेंस बैंक बचत खाता ब्याज दर क्या है?",
    ]
    retrieval_comparison = []
    for q in ret_queries:
        settings.ENABLE_CONDITIONAL_RERANK = False
        t0 = time.perf_counter()
        full_hits = idx.retrieve(q, top_k=5, use_real_model=True, cache=cache, allow_conditional_rerank=False)
        full_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        settings.ENABLE_CONDITIONAL_RERANK = True
        t1 = time.perf_counter()
        cond_hits = idx.retrieve(q, top_k=5, use_real_model=True, cache=cache, allow_conditional_rerank=True)
        cond_ms = round((time.perf_counter() - t1) * 1000.0, 2)

        full_ids = [h["chunk_id"] for h in full_hits]
        cond_ids = [h["chunk_id"] for h in cond_hits]
        skipped = bool(cond_hits and cond_hits[0].get("rerank_skipped"))
        retrieval_comparison.append(
            {
                "query": q,
                "full_ms": full_ms,
                "cond_ms": cond_ms,
                "rerank_skipped": skipped,
                "top1_match": (full_ids[:1] == cond_ids[:1]),
                "top3_overlap": len(set(full_ids[:3]) & set(cond_ids[:3])),
            }
        )
    settings.ENABLE_CONDITIONAL_RERANK = False

    out = {
        "release_id": release_id,
        "adaptive_results": adaptive_results,
        "conditional_rerank_comparison": retrieval_comparison,
    }
    out_path = _ROOT / "evaluation" / "results" / "perf04_eval.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
