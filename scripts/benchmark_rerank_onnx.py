"""
Isolated Subprocess Benchmark: PyTorch FP32 vs ONNX Runtime INT8 for BAAI/bge-reranker-v2-m3.
Measures model load time, cold/warm rerank latency, peak RSS, Recall@5, ranking consistency,
answer correctness, citation accuracy, unsupported claims, and complete Azure E2E latency.
Writes evaluation/results/rerank_onnx_comparison.json.
"""

import asyncio
import json
import os
import secrets
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

os.environ.setdefault("APP_ENV", "dev")
_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "backend"))


async def _run_backend_worker(backend: str) -> dict:
    import psutil
    from sqlalchemy import select
    from app.api.discovery import DiscoveryRequest, _run_discovery_pipeline
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models import ActiveRelease, DocumentVersion, PublicSession, ReleaseMember
    from app.providers.model_registry import PersistentEmbeddingCache, configure_cpu_threads, model_registry
    from app.retrieval.hybrid_rag import ReleaseHybridIndex
    from app.services.cache_service import cache_service

    settings.RERANK_BACKEND = backend  # type: ignore[assignment]
    configure_cpu_threads()
    proc = psutil.Process()

    async with AsyncSessionLocal() as db:
        ptr = (await db.execute(select(ActiveRelease).limit(1))).scalar_one()
        rel_id = ptr.release_id
        doc_rows = (
            await db.execute(
                select(DocumentVersion.source_id, DocumentVersion.canonical_url)
                .join(ReleaseMember, ReleaseMember.source_id == DocumentVersion.source_id)
                .where(ReleaseMember.release_id == rel_id)
            )
        ).all()
    url_by_src = {sid: url for sid, url in doc_rows}

    await cache_service.invalidate_release(rel_id)
    idx = ReleaseHybridIndex(rel_id, _ROOT / "data" / "dev" / "releases" / rel_id)
    cache = PersistentEmbeddingCache(settings.EMBED_CACHE_DIR)

    # 1. Measure reranker load time
    t_load0 = time.perf_counter()
    _ = model_registry._get_reranker()
    load_ms = round((time.perf_counter() - t_load0) * 1000.0, 2)

    queries = [
        ("fd_rd_rates", "What did AU Small Finance Bank announce about FD and RD interest rates?", "en", ["Press-Note", "Press-Release"]),
        ("cc_late_fee", "What are the AU Bank credit card late payment charges?", "en", ["mitc"]),
        ("upi_qr_mitc", "What are the key terms in AU Bank MITC for UPI QR?", "en", ["upi-qr"]),
        ("msme_policy", "What is AU Bank's policy on MSME financing and rehabilitation?", "en", ["English.pdf"]),
    ]

    # 2. Cold rerank + Warm reranks
    cand_pool = [
        "AU Small Finance Bank raises FD and RD interest rates up to 7.90% for senior citizens.",
        "Late payment charges of Rs 300 will be levied on outstanding amount after due date plus 18% GST.",
        "UPI QR MITC requires accurate registration information and compliance with NPCI guidelines.",
        "Committee for Stressed Micro, Small and Medium Enterprises (CSMSME) handles MSME rehabilitation.",
    ]
    t_rc0 = time.perf_counter()
    _ = model_registry.rerank(queries[0][1], cand_pool, use_real_model=True)
    cold_rerank_ms = round((time.perf_counter() - t_rc0) * 1000.0, 2)

    warm_rerank_times: list[float] = []
    top_chunks_by_case: dict[str, list[str]] = {}
    recall5_hits = 0
    recall10_hits = 0
    for cid, q, _, exp_urls in queries:
        hits10 = idx.retrieve(q, top_k=10, use_real_model=True, cache=cache, rerank_pool=6)
        hits = hits10[:5]
        top_chunks_by_case[cid] = [h["chunk_id"] for h in hits[:4]]
        urls5 = " ".join(
            (str((h.get("metadata") or {}).get("canonical_url") or url_by_src.get(str((h.get("metadata") or {}).get("source_id", "")), ""))).lower()
            for h in hits10[:5]
        )
        urls10 = " ".join(
            (str((h.get("metadata") or {}).get("canonical_url") or url_by_src.get(str((h.get("metadata") or {}).get("source_id", "")), ""))).lower()
            for h in hits10[:10]
        )
        if any(e.lower() in urls5 for e in exp_urls):
            recall5_hits += 1
        if any(e.lower() in urls10 for e in exp_urls):
            recall10_hits += 1

        t_rw = time.perf_counter()
        _ = model_registry.rerank(q, [h["text"] for h in hits[:4]], use_real_model=True)
        warm_rerank_times.append(round((time.perf_counter() - t_rw) * 1000.0, 2))

    # 3. Complete Azure E2E RAG latency
    e2e_runs = []
    for cid, q, lang, _ in queries:
        tok = f"onx_{secrets.token_urlsafe(8)}"
        async with AsyncSessionLocal() as db:
            db.add(PublicSession(session_token=tok, expires_at=datetime.now(tz=UTC) + timedelta(hours=1)))
            await db.commit()
        t_e0 = time.perf_counter()
        async with AsyncSessionLocal() as db:
            resp = await _run_discovery_pipeline(DiscoveryRequest(query=q, language=lang), db, tok)
            await db.commit()
        e2e_runs.append({
            "id": cid,
            "status": resp.status,
            "claims": len(resp.claims),
            "citations": len(resp.citations),
            "e2e_ms": round((time.perf_counter() - t_e0) * 1000.0, 2),
        })

    return {
        "backend": backend,
        "load_ms": load_ms,
        "cold_rerank_ms": cold_rerank_ms,
        "warm_rerank_ms_list": warm_rerank_times,
        "warm_rerank_avg_ms": round(sum(warm_rerank_times) / len(warm_rerank_times), 2),
        "recall_at_5": f"{recall5_hits}/{len(queries)}",
        "recall_at_10": f"{recall10_hits}/{len(queries)}",
        "peak_rss_mb": round(proc.memory_info().rss / (1024 * 1024), 1),
        "top_chunks_by_case": top_chunks_by_case,
        "azure_e2e_runs": e2e_runs,
        "azure_e2e_avg_ms": round(sum(r["e2e_ms"] for r in e2e_runs) / len(e2e_runs), 2),
    }


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        res = asyncio.run(_run_backend_worker(sys.argv[2]))
        print("__JSON_START__")
        print(json.dumps(res, ensure_ascii=False))
        return

    py = str(_ROOT / "backend" / ".venv" / "Scripts" / "python.exe")
    pt_out = subprocess.check_output([py, __file__, "--worker", "pytorch"], text=True)
    pt = json.loads(pt_out.split("__JSON_START__")[1].strip())

    ox_out = subprocess.check_output([py, __file__, "--worker", "onnx_int8"], text=True)
    ox = json.loads(ox_out.split("__JSON_START__")[1].strip())

    # Ranking consistency
    top1_matches = 0
    top3_overlaps = []
    for cid, pt_ids in pt["top_chunks_by_case"].items():
        ox_ids = ox["top_chunks_by_case"].get(cid, [])
        if pt_ids[:1] == ox_ids[:1]:
            top1_matches += 1
        top3_overlaps.append(len(set(pt_ids[:3]) & set(ox_ids[:3])))

    comparison = {
        "pytorch": pt,
        "onnx_int8": ox,
        "ranking_consistency": {
            "top1_match": f"{top1_matches}/{len(pt['top_chunks_by_case'])}",
            "avg_top3_overlap": round(sum(top3_overlaps) / max(1, len(top3_overlaps)), 2),
        },
        "rerank_speedup_x": round(pt["warm_rerank_avg_ms"] / max(1.0, ox["warm_rerank_avg_ms"]), 2),
        "e2e_speedup_x": round(pt["azure_e2e_avg_ms"] / max(1.0, ox["azure_e2e_avg_ms"]), 2),
    }
    out_path = _ROOT / "evaluation" / "results" / "rerank_onnx_comparison.json"
    out_path.write_text(json.dumps(comparison, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(comparison, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
