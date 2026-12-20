"""
Full-pipeline held-out test on strongest candidate (llama3.2:latest) using 4 held-out
queries not used for prompt tuning. Keeps .env unchanged (qwen2.5:3b) until approved.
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
os.environ["MODEL_PROVIDER"] = "local_openai_compat"
os.environ["MODEL_ID"] = "llama3.2:latest"
os.environ["LLM_BASE_URL"] = "http://localhost:11434/v1"
os.environ["CPU_NUM_THREADS"] = "8"

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "backend"))

from sqlalchemy import select
from app.api.discovery import DiscoveryRequest, _run_discovery_pipeline
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.db.models import ActiveRelease, PublicSession
from app.providers.model_registry import configure_cpu_threads
from app.services.cache_service import cache_service


async def _new_session() -> str:
    tok = f"ho_{secrets.token_urlsafe(12)}"
    async with AsyncSessionLocal() as db:
        db.add(PublicSession(session_token=tok, expires_at=datetime.now(tz=UTC) + timedelta(hours=1)))
        await db.commit()
    return tok


async def main() -> None:
    configure_cpu_threads()
    settings.MODEL_ID = "llama3.2:latest"
    async with AsyncSessionLocal() as db:
        ptr = (await db.execute(select(ActiveRelease).limit(1))).scalar_one()
        rel_id = ptr.release_id
    await cache_service.invalidate_release(rel_id)

    heldout = [
        ("msme_policy", "What is AU Bank's policy on MSME financing and rehabilitation?", "en"),
        ("upi_qr_mitc", "What are the key terms in AU Bank MITC for UPI QR?", "en"),
        ("cc_mitc_charges", "What are the AU Bank credit card finance charges or late payment fees?", "en"),
        ("gold_loan_unsupported", "What is AU Bank's 2026 Gold Loan interest rate?", "en"),
    ]

    results = []
    for cid, q, lang in heldout:
        tok = await _new_session()
        t0 = time.perf_counter()
        async with AsyncSessionLocal() as db:
            resp = await _run_discovery_pipeline(DiscoveryRequest(query=q, language=lang), db, tok)
            await db.commit()
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        results.append({
            "id": cid,
            "query": q,
            "status": resp.status,
            "claims": len(resp.claims),
            "citations": len(resp.citations),
            "latency_ms": ms,
            "answer": resp.answer[:240],
        })

    out = {"release_id": rel_id, "model": "llama3.2:latest", "results": results}
    out_path = _ROOT / "evaluation" / "results" / "heldout_llama32_eval.json"
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
