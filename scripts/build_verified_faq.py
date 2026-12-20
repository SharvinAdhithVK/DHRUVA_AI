"""
Build reviewable candidate FAQ entries strictly from the active approved release
(never fabricates facts; defaults all new entries to review_verdict='pending').
Also runs retrieval precision checks on the improved ReleaseHybridIndex.
"""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("CPU_NUM_THREADS", "8")

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "backend"))

from sqlalchemy import select
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.db.models import ActiveRelease, BankingFact, DocumentVersion, ReleaseMember
from app.providers.model_registry import PersistentEmbeddingCache, configure_cpu_threads
from app.retrieval.hybrid_rag import ReleaseHybridIndex
from app.retrieval.verified_faq import VerifiedFAQEntry


async def main() -> None:
    configure_cpu_threads()
    async with AsyncSessionLocal() as db:
        ptr = (await db.execute(select(ActiveRelease).limit(1))).scalar_one()
        rel_id = ptr.release_id

        rows = (
            await db.execute(
                select(BankingFact, DocumentVersion)
                .join(ReleaseMember, ReleaseMember.source_id == BankingFact.source_id)
                .join(DocumentVersion, DocumentVersion.source_id == BankingFact.source_id)
                .where(ReleaseMember.release_id == rel_id, BankingFact.review_verdict == "approved")
            )
        ).all()

    # Extract high-signal candidate FAQ entries (marked 'pending' until human review)
    candidates: list[dict] = []
    seen_sources: set[str] = set()
    for fact, doc in rows:
        if fact.source_id in seen_sources:
            continue
        seen_sources.add(fact.source_id)
        eff = (fact.effective_from or doc.last_checked_at).isoformat()
        entry = VerifiedFAQEntry(
            faq_id=f"faq_{fact.evidence_id}",
            release_id=rel_id,
            question_pattern=doc.title,
            answer_text=(fact.exact_excerpt or "").strip()[:320],
            evidence_id=fact.evidence_id,
            source_id=fact.source_id,
            product_variant=fact.product_variant,
            language="en",
            review_verdict="pending",  # Must be human-reviewed before fast-path activation
            effective_date=eff,
            canonical_url=doc.canonical_url,
            exact_excerpt=(fact.exact_excerpt or "").strip()[:450],
        )
        candidates.append(entry.model_dump(mode="json"))

    faq_out = _ROOT / "data" / "dev" / "verified_faq_candidates.json"
    faq_out.write_text(
        json.dumps({"release_id": rel_id, "entries": candidates}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    # Retrieval precision & diversity test on key supported queries
    rel_dir = _ROOT / "data" / "dev" / "releases" / rel_id
    idx = ReleaseHybridIndex(rel_id, rel_dir)
    cache = PersistentEmbeddingCache(settings.EMBED_CACHE_DIR)
    test_queries = [
        ("fd_rd_rates", "AU Bank FD and RD interest rates", ["Press-Note_AU-Small-Finance-Bank-raises-FD-and-RD-interest-rates", "Press-Release"]),
        ("debit_soc", "AU Bank Debit Card schedule of charges", ["Debit-Card-SOC"]),
        ("cc_lounge", "AU Bank credit card airport lounge terms", ["au-small-finance-bank-cc-airport-lounge-terms-conditions", "MITC"]),
        ("loan_soc", "AU Bank personal loan schedule of charges", ["Schedule-of-Charges-personal-loan"]),
        ("upi_tnc", "AU Bank UPI terms and conditions", ["UPI-Terms-Condition", "mitc-for-upi-qr"]),
    ]
    ret_results = []
    for name, q, expected_titles in test_queries:
        t0 = time.perf_counter()
        hits = idx.retrieve(q, top_k=5, use_real_model=True, cache=cache)
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        titles = [str((h.get("metadata") or {}).get("title", "")) for h in hits]
        unique_sources = len({str((h.get("metadata") or {}).get("source_id", "")) for h in hits})
        top_hit_ok = any(any(exp.lower() in t.lower() for exp in expected_titles) for t in titles[:3])
        ret_results.append(
            {
                "case": name,
                "query": q,
                "top3_hit": top_hit_ok,
                "unique_sources_in_top5": unique_sources,
                "top3_titles": titles[:3],
                "latency_ms": ms,
            }
        )

    print(json.dumps({
        "release_id": rel_id,
        "faq_candidates_created": len(candidates),
        "retrieval_precision_tests": ret_results,
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
