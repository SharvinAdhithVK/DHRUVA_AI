"""
P13-V-PERF05 Comprehensive Stage-by-Stage CPU Benchmark:
  - Cold vs Warm stage-wise breakdown (normalize, embed, dense, bm25, rrf, rerank,
    Ollama native load/prompt_eval/eval/tok_s, verify, render)
  - Rerank candidate pool 6 vs 4 comparison on reviewed queries (recall, citations, latency, RSS)
  - Whisper ASR cold vs warm transcription latency on a temporary WAV file (deleted immediately)
Writes evaluation/results/perf05_full_benchmark.json.
"""

import asyncio
import json
import os
import sys
import tempfile
import time
import wave
from pathlib import Path

os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("MODEL_PROVIDER", "local_openai_compat")
os.environ.setdefault("MODEL_ID", "qwen2.5:3b")
os.environ.setdefault("LLM_BASE_URL", "http://localhost:11434/v1")

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "backend"))

import httpx
import psutil
from rank_bm25 import BM25Okapi
from sqlalchemy import select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.db.models import ActiveRelease, BankingFact, ReleaseMember
from app.providers.llm_structured import ProposedAnswer, _build_prompts
from app.providers.model_registry import PersistentEmbeddingCache, configure_cpu_threads, model_registry
from app.retrieval.hybrid_rag import ReleaseHybridIndex, tokenize_multilingual
from app.retrieval.planner import build_query_plan
from app.trust.verifier import verify_proposed_claims


def _pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[idx], 2)


def _ollama_native_structured(sys_p: str, usr_p: str) -> tuple[ProposedAnswer, dict]:
    base = settings.LLM_BASE_URL.split("/v1")[0].rstrip("/")
    resp = httpx.post(
        f"{base}/api/chat",
        json={
            "model": settings.MODEL_ID,
            "messages": [
                {"role": "system", "content": sys_p},
                {"role": "user", "content": usr_p},
            ],
            "format": "json",
            "stream": False,
            "keep_alive": "15m",
            "options": {
                "temperature": 0.0,
                "num_ctx": 1536,
                "num_predict": 260,
                "num_thread": settings.CPU_NUM_THREADS,
            },
        },
        timeout=60.0,
    )
    resp.raise_for_status()
    data = resp.json()
    raw = (data.get("message") or {}).get("content", "{}")
    parsed = ProposedAnswer.model_validate(json.loads(raw))
    eval_cnt = int(data.get("eval_count") or 0)
    eval_ns = int(data.get("eval_duration") or 1)
    timings = {
        "load_ms": round((data.get("load_duration") or 0) / 1e6, 2),
        "prompt_eval_ms": round((data.get("prompt_eval_duration") or 0) / 1e6, 2),
        "eval_ms": round(eval_ns / 1e6, 2),
        "prompt_tokens": int(data.get("prompt_eval_count") or 0),
        "completion_tokens": eval_cnt,
        "tok_per_sec": round(eval_cnt / max(1e-6, eval_ns / 1e9), 2),
    }
    return parsed, timings


async def run_one_query(
    idx: ReleaseHybridIndex,
    facts_by_ev: dict[str, BankingFact],
    query: str,
    lang: str,
    rerank_pool: int,
    ev_limit: int,
) -> dict:
    proc = psutil.Process()
    t_all = time.perf_counter()

    t0 = time.perf_counter()
    plan = build_query_plan(query)
    norm_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    idx._ensure_loaded()
    t1 = time.perf_counter()
    q_vecs, _ = model_registry.embed_texts([plan.normalized_query], use_real_model=True, use_cache=False)
    embed_ms = round((time.perf_counter() - t1) * 1000.0, 2)

    t2 = time.perf_counter()
    dense_res = idx._col.query(query_embeddings=q_vecs, n_results=20, include=["documents", "metadatas"])
    dense_ms = round((time.perf_counter() - t2) * 1000.0, 2)

    t3 = time.perf_counter()
    q_toks = tokenize_multilingual(plan.normalized_query, expand_synonyms=True)
    bm_scores = idx._bm25.get_scores(q_toks) if idx._bm25 else []
    bm25_ms = round((time.perf_counter() - t3) * 1000.0, 2)

    t4 = time.perf_counter()
    rrf_scores: dict[str, float] = {}
    cands: dict[str, dict] = {}
    for rank, (cid, doc, meta) in enumerate(
        zip((dense_res.get("ids") or [[]])[0], (dense_res.get("documents") or [[]])[0], (dense_res.get("metadatas") or [[]])[0]),
        start=1,
    ):
        rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (60.0 + rank)
        cands[cid] = {"chunk_id": cid, "text": doc, "metadata": meta or {}}
    if len(bm_scores):
        top_bm = sorted(range(len(bm_scores)), key=lambda i: bm_scores[i], reverse=True)[:20]
        for rank, i in enumerate(top_bm, start=1):
            if bm_scores[i] <= 0:
                break
            cid = idx._bm25_ids[i]
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (60.0 + rank)
            if cid not in cands:
                cands[cid] = {"chunk_id": cid, "text": idx._bm25_texts[i], "metadata": idx._bm25_metas[i]}
    fused = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)[:rerank_pool]
    fused_items = [cands[cid] for cid, _ in fused]
    rrf_ms = round((time.perf_counter() - t4) * 1000.0, 2)

    t5 = time.perf_counter()
    r_scores = model_registry.rerank(plan.normalized_query, [it["text"] for it in fused_items], use_real_model=True)
    reranked = sorted(zip(fused_items, r_scores), key=lambda x: x[1], reverse=True)
    rerank_ms = round((time.perf_counter() - t5) * 1000.0, 2)

    ev_items = []
    for it, _ in reranked[:ev_limit]:
        ev_id = f"ev_{it['chunk_id']}"
        f = facts_by_ev.get(ev_id)
        if f:
            ev_items.append({
                "evidence_id": f.evidence_id,
                "source_id": f.source_id,
                "statement": (f.exact_excerpt or "")[:450],
                "excerpt": (f.exact_excerpt or "")[:450],
            })

    sys_p, usr_p = _build_prompts(plan.normalized_query, ev_items, lang)
    proposed, ollama_t = _ollama_native_structured(sys_p, usr_p)

    t6 = time.perf_counter()
    async with AsyncSessionLocal() as db:
        v_claims, cits, rej = await verify_proposed_claims(db, proposed.claims, query=plan.normalized_query)
    verify_ms = round((time.perf_counter() - t6) * 1000.0, 2)

    t7 = time.perf_counter()
    rendered = " ".join(f"{c.statement} [{', '.join(c.evidence_ids)}]." for c in v_claims)
    render_ms = round((time.perf_counter() - t7) * 1000.0, 2)

    total_ms = round((time.perf_counter() - t_all) * 1000.0, 2)
    return {
        "query": query,
        "lang": lang,
        "rerank_pool": rerank_pool,
        "top_chunk_ids": [it["chunk_id"] for it, _ in reranked[:3]],
        "normalize_ms": norm_ms,
        "embed_ms": embed_ms,
        "dense_ms": dense_ms,
        "bm25_ms": bm25_ms,
        "rrf_ms": rrf_ms,
        "rerank_ms": rerank_ms,
        "ollama": ollama_t,
        "verify_ms": verify_ms,
        "render_ms": render_ms,
        "total_ms": total_ms,
        "verified_claims": len(v_claims),
        "citations": len(cits),
        "rss_mb": round(proc.memory_info().rss / (1024 * 1024), 1),
    }


def benchmark_whisper_asr() -> dict:
    from app.services.asr_service import asr_service

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp_path = tmp.name
    try:
        with wave.open(tmp_path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(b"\x00\x00" * 32000)  # 2.0s silent PCM WAV
        t0 = time.perf_counter()
        _ = asr_service.transcribe_file(tmp_path, language="en")
        cold_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        t1 = time.perf_counter()
        _ = asr_service.transcribe_file(tmp_path, language="en")
        warm_ms = round((time.perf_counter() - t1) * 1000.0, 2)
        return {"whisper_model": settings.WHISPER_MODEL, "cold_ms": cold_ms, "warm_ms": warm_ms}
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


async def main() -> None:
    configure_cpu_threads()
    async with AsyncSessionLocal() as db:
        ptr = (await db.execute(select(ActiveRelease).limit(1))).scalar_one()
        rel_id = ptr.release_id
        facts = list((await db.execute(
            select(BankingFact).join(ReleaseMember, ReleaseMember.source_id == BankingFact.source_id)
            .where(ReleaseMember.release_id == rel_id, BankingFact.review_verdict == "approved")
        )).scalars().all())
    facts_by_ev = {f.evidence_id: f for f in facts}
    idx = ReleaseHybridIndex(rel_id, _ROOT / "data" / "dev" / "releases" / rel_id)

    queries = [
        ("What did AU Small Finance Bank announce about FD and RD interest rates?", "en"),
        ("AU Bank Debit Card aur FD overdraft ke charges kya hain?", "hinglish"),
        ("What are the AU Small Finance Bank credit card airport lounge terms and conditions?", "en"),
    ]

    # Cold run (pool=6) + Warm runs (pool=6 vs pool=4)
    cold_6 = await run_one_query(idx, facts_by_ev, queries[0][0], queries[0][1], rerank_pool=6, ev_limit=4)
    warm_6 = [await run_one_query(idx, facts_by_ev, q, l, rerank_pool=6, ev_limit=4) for q, l in queries]
    warm_4 = [await run_one_query(idx, facts_by_ev, q, l, rerank_pool=4, ev_limit=3) for q, l in queries]

    whisper_stats = benchmark_whisper_asr()

    out = {
        "release_id": rel_id,
        "cpu_threads": settings.CPU_NUM_THREADS,
        "cold_pool6": cold_6,
        "warm_pool6_p50_ms": _pct([r["total_ms"] for r in warm_6], 50),
        "warm_pool6_p95_ms": _pct([r["total_ms"] for r in warm_6], 95),
        "warm_pool6_runs": warm_6,
        "warm_pool4_p50_ms": _pct([r["total_ms"] for r in warm_4], 50),
        "warm_pool4_p95_ms": _pct([r["total_ms"] for r in warm_4], 95),
        "warm_pool4_runs": warm_4,
        "whisper_asr": whisper_stats,
    }
    out_path = _ROOT / "evaluation" / "results" / "perf05_full_benchmark.json"
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
