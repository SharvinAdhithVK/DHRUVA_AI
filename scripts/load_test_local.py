"""
Controlled local concurrency test (1 and 10 simultaneous sessions using separate tokens).
Runs against the local ASGI FastAPI app using synthetic TEST fixtures (zero external load).
Writes results to evaluation/results/local_load_report.json.
"""

import asyncio
import json
import os
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import psutil

_DHRUVA_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _DHRUVA_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

_TMP = Path(tempfile.mkdtemp(prefix="dhruva_load_"))
os.environ["APP_ENV"] = "test"
os.environ["MODEL_PROVIDER"] = "mock"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{(_TMP / 'load.db').as_posix()}"
os.environ["ROUTE_REGISTRY_FILE"] = (_DHRUVA_ROOT / "configs" / "route_registry.json").as_posix()
os.environ["REDIS_ENABLED"] = "false"

from app.core.database import AsyncSessionLocal, Base, engine
from app.db.models import ActiveRelease, BankingFact, DocumentVersion, Release, ReleaseMember
from app.main import app


async def _seed() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as db:
        now = datetime.now(tz=UTC)
        db.add(
            DocumentVersion(
                source_id="src_load",
                canonical_url="https://example.test/load",
                title="TEST Load Savings",
                content_hash="hload",
                last_checked_at=now,
                is_synthetic_test=True,
            )
        )
        db.add(
            BankingFact(
                evidence_id="ev_load",
                source_id="src_load",
                product_variant="TEST Load Savings",
                field_name="minimum_balance",
                normalized_value="0",
                unit="INR",
                periodicity="monthly",
                exact_excerpt="TEST Load Savings minimum balance is INR 0.",
                review_verdict="approved",
            )
        )
        db.add(
            Release(
                release_id="rel_load",
                manifest_hash="mload",
                embedding_model="mock",
                rerank_model="mock",
                state="active",
                is_synthetic_test=True,
            )
        )
        await db.flush()
        db.add(ReleaseMember(release_id="rel_load", source_id="src_load"))
        db.add(ActiveRelease(release_id="rel_load", generation=1))
        await db.commit()


async def _run_concurrency(concurrency: int, requests_per_user: int = 3) -> dict:
    transport = httpx.ASGITransport(app=app)
    latencies: list[float] = []
    errors = 0
    rate_429 = 0

    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        async def _user_flow() -> None:
            nonlocal errors, rate_429
            s = await client.post("/api/v1/session")
            tok = s.json()["session_token"]
            for _ in range(requests_per_user):
                t0 = time.perf_counter()
                r = await client.post(
                    "/api/v1/chat",
                    headers={"X-Dhruva-Session": tok},
                    json={"query": "TEST Load Savings minimum balance"},
                )
                latencies.append((time.perf_counter() - t0) * 1000.0)
                if r.status_code == 429:
                    rate_429 += 1
                elif r.status_code != 200:
                    errors += 1

        await asyncio.gather(*[_user_flow() for _ in range(concurrency)])

    lat_sorted = sorted(latencies)
    n = len(lat_sorted)
    return {
        "concurrency": concurrency,
        "total_requests": n,
        "errors": errors,
        "rate_limited_429": rate_429,
        "p50_ms": round(lat_sorted[int(n * 0.50)], 2),
        "p95_ms": round(lat_sorted[min(n - 1, int(n * 0.95))], 2),
        "p99_ms": round(lat_sorted[min(n - 1, int(n * 0.99))], 2),
    }


async def main_async() -> None:
    await _seed()
    proc = psutil.Process()
    rss_before = proc.memory_info().rss / (1024 * 1024)
    r1 = await _run_concurrency(1)
    r10 = await _run_concurrency(10)
    rss_after = proc.memory_info().rss / (1024 * 1024)

    report = {
        "mode": "local_asgi_synthetic_mock",
        "rss_before_mb": round(rss_before, 2),
        "rss_after_mb": round(rss_after, 2),
        "run_1_session": r1,
        "run_10_sessions": r10,
    }
    out = _DHRUVA_ROOT / "evaluation" / "results" / "local_load_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main_async())
