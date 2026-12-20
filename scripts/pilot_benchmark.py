"""
Measure CPU RSS memory consumption and processing time on a 20-50 page pilot (HB §08, P04).
Uses synthetic pilot pages by default; pass --real-models only after approving model download.
Writes output to evaluation/results/pilot_cpu_metrics.json.
"""

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

import psutil

_DHRUVA_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _DHRUVA_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.providers.model_registry import PersistentEmbeddingCache
from app.retrieval.hybrid_rag import ReleaseHybridIndex


def run_pilot(num_pages: int = 30, use_real_models: bool = False) -> dict:
    proc = psutil.Process()
    rss_start_mb = proc.memory_info().rss / (1024 * 1024)

    chunk_ids = [f"pilot_chk_{i}" for i in range(num_pages)]
    texts = [
        f"TEST Synthetic Banking Document Page {i}: minimum balance INR {i * 100} per month."
        for i in range(num_pages)
    ]
    metadatas = [{"source_id": f"src_{i}", "page": i} for i in range(num_pages)]

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        cache = PersistentEmbeddingCache(Path(tmp) / "embed_cache")
        idx1 = ReleaseHybridIndex("pilot_r1", Path(tmp) / "rel_1")

        t0 = time.perf_counter()
        stats_cold = idx1.build_incremental(
            chunk_ids, texts, metadatas, cache=cache, use_real_model=use_real_models
        )
        cold_sec = time.perf_counter() - t0

        # Second pass with unchanged chunks -> verifies incremental cache reuse
        idx2 = ReleaseHybridIndex("pilot_r2", Path(tmp) / "rel_2")
        t1 = time.perf_counter()
        stats_warm = idx2.build_incremental(
            chunk_ids, texts, metadatas, cache=cache, use_real_model=use_real_models
        )
        warm_sec = time.perf_counter() - t1

        t2 = time.perf_counter()
        hits = idx2.retrieve("minimum balance INR", top_k=5, use_real_model=use_real_models, cache=cache)
        query_ms = (time.perf_counter() - t2) * 1000.0

    rss_end_mb = proc.memory_info().rss / (1024 * 1024)
    report = {
        "pilot_pages": num_pages,
        "use_real_models": use_real_models,
        "rss_start_mb": round(rss_start_mb, 2),
        "rss_end_mb": round(rss_end_mb, 2),
        "cold_index_sec": round(cold_sec, 4),
        "warm_incremental_sec": round(warm_sec, 4),
        "cold_stats": stats_cold,
        "warm_stats": stats_warm,
        "query_latency_ms": round(query_ms, 2),
        "retrieved_count": len(hits),
    }

    out_dir = _DHRUVA_ROOT / "evaluation" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "pilot_cpu_metrics.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="DHRUVA AI CPU Pilot Benchmark")
    parser.add_argument("--pages", type=int, default=30)
    parser.add_argument("--real-models", action="store_true")
    args = parser.parse_args()
    print(json.dumps(run_pilot(args.pages, args.real_models), indent=2))


if __name__ == "__main__":
    main()
