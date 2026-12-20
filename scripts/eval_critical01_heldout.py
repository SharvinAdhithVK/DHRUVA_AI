"""
P13-V-CRITICAL01 Verification:
  - Verifies fresh process picks up MODEL_ID=llama3.2:latest & CPU_NUM_THREADS=8 from .env
  - Repeats the 4 held-out queries + Ayo Bank general account-opening query
  - Compares Local Backend vs Remote Worker (run_local_worker.py) on identical queries
Writes evaluation/results/critical01_unified_eval.json.
"""

import asyncio
import json
import os
import secrets
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

os.environ["APP_ENV"] = "dev"

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "backend"))
sys.path.insert(0, str(_ROOT))

from sqlalchemy import select

from app.api.discovery import (
    DiscoveryRequest,
    _run_discovery_pipeline,
    poll_discovery_job,
    submit_discovery_job,
)
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.db.models import ActiveRelease, PublicSession, WorkerJob, WorkerNode
from app.providers.model_registry import configure_cpu_threads
from app.services.cache_service import cache_service
from scripts.run_local_worker import process_discovery_job


async def _new_session() -> str:
    tok = f"c01_{secrets.token_urlsafe(12)}"
    async with AsyncSessionLocal() as db:
        db.add(PublicSession(session_token=tok, expires_at=datetime.now(tz=UTC) + timedelta(hours=1)))
        await db.commit()
    return tok


async def main() -> None:
    configure_cpu_threads()
    cfg_check = {
        "MODEL_ID": settings.MODEL_ID,
        "CPU_NUM_THREADS": settings.CPU_NUM_THREADS,
        "APP_ENV": settings.APP_ENV,
    }
    assert settings.MODEL_ID == "llama3.2:latest", f"Expected llama3.2:latest, got {settings.MODEL_ID}"

    async with AsyncSessionLocal() as db:
        ptr = (await db.execute(select(ActiveRelease).limit(1))).scalar_one()
        rel_id = ptr.release_id

    cases = [
        ("msme_policy", "What is AU Bank's policy on MSME financing and rehabilitation?", "en"),
        ("upi_qr_mitc", "What are the key terms in AU Bank MITC for UPI QR?", "en"),
        ("cc_mitc_charges", "What are the AU Bank credit card finance charges or late payment fees?", "en"),
        ("gold_loan_unsupported", "What is AU Bank's 2026 Gold Loan interest rate?", "en"),
        ("savings_open_ayo", "Hello, how can I create new savings bank account in Ayo Bank?", "en"),
    ]

    # 1. Local Backend Mode
    await cache_service.invalidate_release(rel_id)
    settings.MODEL_PROVIDER = "local_openai_compat"
    local_results = []
    for cid, q, lang in cases:
        tok = await _new_session()
        t0 = time.perf_counter()
        async with AsyncSessionLocal() as db:
            resp = await _run_discovery_pipeline(DiscoveryRequest(query=q, language=lang), db, tok)
            await db.commit()
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        local_results.append({
            "id": cid,
            "status": resp.status,
            "claims": len(resp.claims),
            "citations": len(resp.citations),
            "citation_urls": [c.canonical_url for c in resp.citations],
            "latency_ms": ms,
            "answer": resp.answer[:240],
        })

    # 2. Remote Worker Mode (submit_discovery_job -> run_local_worker.process_discovery_job -> poll_discovery_job)
    await cache_service.invalidate_release(rel_id)
    settings.MODEL_PROVIDER = "remote_worker"
    async with AsyncSessionLocal() as db:
        node = (await db.execute(select(WorkerNode).where(WorkerNode.worker_id == "w-eval-c01"))).scalar_one_or_none()
        now = datetime.now(tz=UTC)
        if node is None:
            db.add(WorkerNode(worker_id="w-eval-c01", hostname="eval-host", status="online", capabilities_json="[]", last_heartbeat_at=now))
        else:
            node.status = "online"
            node.last_heartbeat_at = now
        await db.commit()

    worker_results = []
    for cid, q, lang in cases:
        async with AsyncSessionLocal() as db:
            node = (await db.execute(select(WorkerNode).where(WorkerNode.worker_id == "w-eval-c01"))).scalar_one()
            node.last_heartbeat_at = datetime.now(tz=UTC)
            await db.commit()
        tok = await _new_session()
        t0 = time.perf_counter()
        async with AsyncSessionLocal() as db:
            sub = await submit_discovery_job(DiscoveryRequest(query=q, language=lang), db, tok)
            await db.commit()
        if sub.result is not None:
            resp = sub.result
        else:
            async with AsyncSessionLocal() as db:
                job = (await db.execute(select(WorkerJob).where(WorkerJob.job_id == sub.job_id))).scalar_one()
                job_dict = {
                    "job_id": job.job_id,
                    "release_id": job.release_id,
                    "payload": json.loads(job.payload_json),
                }
            res_dict = process_discovery_job(job_dict, use_real_models=True, llm_provider_override="local_openai_compat")
            async with AsyncSessionLocal() as db:
                job = (await db.execute(select(WorkerJob).where(WorkerJob.job_id == sub.job_id))).scalar_one()
                job.status = "completed"
                job.result_json = json.dumps(res_dict)
                await db.commit()
            async with AsyncSessionLocal() as db:
                polled = await poll_discovery_job(sub.job_id, db, tok)
                resp = polled.result
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        worker_results.append({
            "id": cid,
            "status": resp.status,
            "claims": len(resp.claims),
            "citations": len(resp.citations),
            "citation_urls": [c.canonical_url for c in resp.citations],
            "latency_ms": ms,
            "answer": resp.answer[:240],
        })

    out = {
        "config": cfg_check,
        "release_id": rel_id,
        "local_backend": local_results,
        "remote_worker": worker_results,
    }
    out_path = _ROOT / "evaluation" / "results" / "critical01_unified_eval.json"
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
