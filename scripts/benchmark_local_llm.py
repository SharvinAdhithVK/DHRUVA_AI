"""
Benchmark a configured LLM provider (e.g. local_openai_compat) on:
  - Structured JSON output accuracy
  - Multilingual EN / HI / Hinglish handling
  - Latency (p50/p95 ms) and RSS memory (MB)
Explicitly reports real_model_integration='INCOMPLETE' when MODEL_PROVIDER='mock'.
Writes output to evaluation/results/local_llm_benchmark.json.
"""

import json
import sys
import time
from pathlib import Path

import psutil

_DHRUVA_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _DHRUVA_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.config import settings
from app.providers.llm_structured import propose_structured_claims


def run_local_llm_benchmark() -> dict:
    proc = psutil.Process()
    rss_start_mb = proc.memory_info().rss / (1024 * 1024)

    cases = [
        ("en", "What is the minimum balance?", [{"evidence_id": "ev_1", "statement": "Minimum balance is INR 0."}]),
        ("hi", "न्यूनतम शेष राशि क्या है?", [{"evidence_id": "ev_1", "statement": "न्यूनतम शेष राशि INR 0 है।"}]),
        ("hinglish", "minimum balance kitna hai?", [{"evidence_id": "ev_1", "statement": "Minimum balance INR 0 hai."}]),
    ]

    valid_schema = 0
    latencies_ms: list[float] = []
    for lang, query, ev in cases:
        t0 = time.perf_counter()
        try:
            ans = propose_structured_claims(query, ev, language=lang)
            if ans.claims and all(c.evidence_ids for c in ans.claims):
                valid_schema += 1
        except Exception:
            pass
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    rss_end_mb = proc.memory_info().rss / (1024 * 1024)
    lat_sorted = sorted(latencies_ms)
    p95 = lat_sorted[min(len(lat_sorted) - 1, int(len(lat_sorted) * 0.95))]

    report = {
        "provider": settings.MODEL_PROVIDER,
        "model_id": settings.MODEL_ID,
        "real_model_integration": (
            "INCOMPLETE (running in labeled mock fixture mode)"
            if settings.MODEL_PROVIDER == "mock"
            else "ACTIVE"
        ),
        "structured_accuracy": {
            "numerator": valid_schema,
            "denominator": len(cases),
            "rate": round(valid_schema / len(cases), 4),
        },
        "latency_p95_ms": round(p95, 2),
        "rss_start_mb": round(rss_start_mb, 2),
        "rss_end_mb": round(rss_end_mb, 2),
    }

    out_dir = _DHRUVA_ROOT / "evaluation" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "local_llm_benchmark.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    print(json.dumps(run_local_llm_benchmark(), indent=2))
