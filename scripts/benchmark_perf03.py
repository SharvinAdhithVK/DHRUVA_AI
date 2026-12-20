"""
Controlled baseline-vs-optimized benchmark for P13-V-PERF03 on real AU Bank release
rel_au_20261219_181553_57db4f (11 PDFs, 194 chunks).
Measures cold & warm stage-wise latency, Ollama token counts, peak RSS, and CPU%.
"""

import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

import psutil

_DHRUVA_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _DHRUVA_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.providers.llm_structured import _build_prompts, ProposedAnswer
from app.providers.model_registry import model_registry
from app.retrieval.hybrid_rag import ReleaseHybridIndex, tokenize_multilingual
from app.retrieval.planner import build_query_plan
from app.trust.verifier import verify_proposed_claims

REL_ID = "rel_au_20261219_181553_57db4f"
QUERIES = [
    ("en", "What are the AU Bank UPI terms and conditions for customer liability?"),
    ("hinglish", "AU Bank Debit Card aur FD overdraft ke charges kya hain?"),
    ("hi", "AU Bank personal loan schedule of charges"),
]


async def run_suite(label: str, top_n_rerank: int = 6) -> dict:
    proc = psutil.Process()
    rel_dir = _DHRUVA_ROOT / "data" / settings.APP_ENV / "releases" / REL_ID
    idx = ReleaseHybridIndex(REL_ID, rel_dir)
    idx._ensure_loaded()

    runs = []
    for run_kind in ("cold", "warm_1", "warm_2", "warm_3"):
        q_idx = 0 if run_kind == "cold" else (int(run_kind.split("_")[1]) - 1)
        lang, query = QUERIES[q_idx]
        t_start = time.perf_counter()
        cpu_before = psutil.cpu_percent(interval=None)

        plan = build_query_plan(query)

        t0 = time.perf_counter()
        q_vecs, _ = model_registry.embed_texts([plan.normalized_query], use_real_model=True)
        embed_ms = (time.perf_counter() - t0) * 1000.0

        t0 = time.perf_counter()
        dense_res = idx._col.query(
            query_embeddings=q_vecs,
            n_results=min(20, idx._col.count()),
            include=["documents", "metadatas"],
        )
        dense_ms = (time.perf_counter() - t0) * 1000.0

        t0 = time.perf_counter()
        q_toks = tokenize_multilingual(plan.normalized_query)
        bm_scores = idx._bm25.get_scores(q_toks)
        ranked_idx = sorted(range(len(bm_scores)), key=lambda i: bm_scores[i], reverse=True)[:20]
        bm25_ms = (time.perf_counter() - t0) * 1000.0

        rrf_scores: dict[str, float] = {}
        cands: dict[str, dict] = {}
        for rank, (cid, doc, meta) in enumerate(
            zip((dense_res.get("ids") or [[]])[0], (dense_res.get("documents") or [[]])[0], (dense_res.get("metadatas") or [[]])[0], strict=False),
            start=1,
        ):
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (60.0 + rank)
            cands[cid] = {"chunk_id": cid, "text": doc, "metadata": meta or {}}
        for rank, i in enumerate(ranked_idx, start=1):
            if bm_scores[i] <= 0:
                break
            cid = idx._bm25_ids[i]
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (60.0 + rank)
            cands.setdefault(cid, {"chunk_id": cid, "text": idx._bm25_texts[i], "metadata": idx._bm25_metas[i]})

        fused = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)[:top_n_rerank]
        fused_items = [cands[cid] for cid, _ in fused]

        t0 = time.perf_counter()
        r_scores = model_registry.rerank(
            plan.normalized_query, [it["text"] for it in fused_items], use_real_model=True
        )
        rerank_ms = (time.perf_counter() - t0) * 1000.0

        ranked = sorted(zip(fused_items, r_scores, strict=True), key=lambda x: x[1], reverse=True)[:3]
        ev_items = [{"evidence_id": f"ev_{it['chunk_id']}", "statement": it["text"][:350]} for it, _ in ranked]

        from openai import OpenAI
        sys_p, usr_p = _build_prompts(plan.normalized_query, ev_items, lang)
        client = OpenAI(api_key="local", base_url=settings.LLM_BASE_URL.rstrip("/") + "/", timeout=60.0, max_retries=0)
        t0 = time.perf_counter()
        resp = client.chat.completions.create(
            model=settings.MODEL_ID,
            messages=[{"role": "system", "content": sys_p}, {"role": "user", "content": usr_p}],
            temperature=0.0,
            max_tokens=300,
            response_format={"type": "json_object"},
            extra_body={"keep_alive": "15m", "options": {"num_ctx": 2048, "num_thread": settings.CPU_NUM_THREADS}},
        )
        llm_ms = (time.perf_counter() - t0) * 1000.0
        raw_json = (resp.choices[0].message.content or "{}").strip()
        usage = resp.usage
        proposed = ProposedAnswer.model_validate(json.loads(raw_json))

        t0 = time.perf_counter()
        async with AsyncSessionLocal() as db:
            verified, citations, rejected = await verify_proposed_claims(db, proposed.claims)
        verify_ms = (time.perf_counter() - t0) * 1000.0

        total_ms = (time.perf_counter() - t_start) * 1000.0
        cpu_after = psutil.cpu_percent(interval=None)
        rss_mb = proc.memory_info().rss / (1024 * 1024)
        runs.append({
            "kind": run_kind,
            "lang": lang,
            "top_chunk_ids": [it["chunk_id"] for it, _ in ranked],
            "embed_ms": round(embed_ms, 2),
            "dense_ms": round(dense_ms, 2),
            "bm25_ms": round(bm25_ms, 2),
            "rerank_ms": round(rerank_ms, 2),
            "llm_ms": round(llm_ms, 2),
            "verify_ms": round(verify_ms, 2),
            "total_ms": round(total_ms, 2),
            "prompt_tokens": usage.prompt_tokens if usage else None,
            "completion_tokens": usage.completion_tokens if usage else None,
            "verified_claims": len(verified),
            "citations": len(citations),
            "rss_mb": round(rss_mb, 1),
            "cpu_pct": cpu_after,
        })

    warm_totals = [r["total_ms"] for r in runs if r["kind"] != "cold"]
    return {
        "label": label,
        "cpu_threads": settings.CPU_NUM_THREADS,
        "top_n_rerank": top_n_rerank,
        "warm_p50_ms": round(statistics.median(warm_totals), 2),
        "warm_max_ms": round(max(warm_totals), 2),
        "runs": runs,
    }


async def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "baseline"
    top_n = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    res = await run_suite(mode, top_n_rerank=top_n)
    out = _DHRUVA_ROOT / "evaluation" / "results" / f"perf03_{mode}.json"
    out.write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
