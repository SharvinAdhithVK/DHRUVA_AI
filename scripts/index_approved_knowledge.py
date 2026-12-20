"""
Index approved offline extracted HTML knowledge into a new candidate release
alongside the existing 11 genuine AU Bank PDFs (without mutating the PDFs'
last_checked_at timestamps or auto-activating the candidate release).
Also generates 30-50 reviewable multilingual FAQ candidates from genuine
extracted evidence.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import psutil

os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("CPU_NUM_THREADS", "8")

_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = _ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from sqlalchemy import select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.db.models import ActiveRelease, BankingFact, DocumentVersion, Release, ReleaseMember
from app.ingestion.offline_importer import import_offline_corpus
from app.ingestion.scope import ScopeConfig
from app.providers.model_registry import configure_cpu_threads
from app.releases.manager import build_and_validate_candidate_release


def _multilingual_paraphrases(question: str, product: str) -> dict[str, list[str]]:
    q_low = question.lower()
    hi: list[str] = []
    hinglish: list[str] = []
    if "digital savings" in q_low or "open" in q_low and "savings" in q_low:
        hi.append("एयू बैंक में डिजिटल बचत खाता कैसे खोलें?")
        hinglish.append("AU Bank mein digital savings account kaise khol sakte hain?")
    elif "video" in q_low or "kyc" in q_low:
        hi.append("वीडियो केवाईसी या वीडियो बैंकिंग कैसे काम करती है?")
        hinglish.append("AU Bank video KYC aur video banking kaise use karein?")
    elif "recurring deposit" in q_low or "rd" in q_low:
        hi.append("एयू बैंक में आवर्ती जमा (RD) खाता कैसे खोलें?")
        hinglish.append("AU Bank mein RD account kaise open karein?")
    elif "personal loan" in q_low:
        hi.append("एयू बैंक पर्सनल लोन की जानकारी और पात्रता क्या है?")
        hinglish.append("AU Bank personal loan ke liye eligibility aur details kya hain?")
    elif "0101" in q_low or "app" in q_low:
        hi.append("एयू 0101 मोबाइल बैंकिंग ऐप का उपयोग कैसे करें?")
        hinglish.append("AU 0101 mobile banking app kaise use karein?")
    else:
        hi.append(f"{product} के बारे में यह जानकारी क्या है?")
        hinglish.append(f"{product} ke baare mein: {question}")
    return {"en": [question], "hi": hi, "hinglish": hinglish}


async def run_indexing(
    extracted_dir: Path,
    scope_path: Path,
    offline_dir: Path,
    max_faqs: int = 40,
) -> dict:
    configure_cpu_threads()
    t0 = time.perf_counter()
    proc = psutil.Process()

    import_manifest = extracted_dir / "offline_import_manifest.json"
    if not import_manifest.is_file():
        raise FileNotFoundError(f"Missing {import_manifest}. Run extract_offline_faqs.py first.")

    entries = json.loads(import_manifest.read_text(encoding="utf-8"))
    if not entries:
        raise RuntimeError("No verified_scope entries found in offline_import_manifest.json.")

    scope = ScopeConfig.from_yaml(scope_path)
    async with AsyncSessionLocal() as db:
        # Preserve existing active release members without altering their timestamps
        ptr = (await db.execute(select(ActiveRelease).limit(1))).scalar_one_or_none()
        prev_release_id = ptr.release_id if ptr else None
        prev_source_ids: list[str] = []
        if prev_release_id:
            prev_source_ids = list(
                (
                    await db.execute(
                        select(ReleaseMember.source_id).where(ReleaseMember.release_id == prev_release_id)
                    )
                ).scalars().all()
            )

        summary = await import_offline_corpus(
            db=db,
            scope=scope,
            offline_dir=offline_dir,
            manifest_path=import_manifest,
        )
        cand_rel_id = summary.release_id

        # Attach prior release's genuine PDFs to the candidate release
        existing_members = set(
            (
                await db.execute(
                    select(ReleaseMember.source_id).where(ReleaseMember.release_id == cand_rel_id)
                )
            ).scalars().all()
        )
        for sid in prev_source_ids:
            if sid not in existing_members:
                db.add(ReleaseMember(release_id=cand_rel_id, source_id=sid))
                existing_members.add(sid)

        rel_row = (await db.execute(select(Release).where(Release.release_id == cand_rel_id))).scalar_one()
        rel_row.manifest_hash = hashlib.sha256(",".join(sorted(existing_members)).encode()).hexdigest()
        await db.flush()

        releases_root = _ROOT / "data" / "dev" / "releases"
        index_meta = await build_and_validate_candidate_release(db, cand_rel_id, releases_root)

        # Build 30-50 pending FAQ candidates grounded in actual candidate release facts
        facts_rows = (
            await db.execute(
                select(BankingFact, DocumentVersion)
                .join(ReleaseMember, ReleaseMember.source_id == BankingFact.source_id)
                .join(DocumentVersion, DocumentVersion.source_id == BankingFact.source_id)
                .where(ReleaseMember.release_id == cand_rel_id, BankingFact.review_verdict == "approved")
            )
        ).all()

        url_to_facts: dict[str, list[tuple[BankingFact, DocumentVersion]]] = {}
        for f, d in facts_rows:
            url_to_facts.setdefault(d.canonical_url, []).append((f, d))

        faqs_jsonl = extracted_dir / "extracted_faqs.jsonl"
        faq_candidates: list[dict] = []
        if faqs_jsonl.is_file():
            raw_faqs = [
                json.loads(line)
                for line in faqs_jsonl.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            # Balance across products (non-0101 first, then top 0101 items)
            prioritized = [r for r in raw_faqs if "0101" not in r.get("product_variant", "")]
            rest = [r for r in raw_faqs if "0101" in r.get("product_variant", "")]
            ordered = (prioritized + rest)[:max_faqs]
            for r in ordered:
                matching = url_to_facts.get(r["source_url"], [])
                best_ev = ""
                q_toks = {w for w in r["question"].lower().split() if len(w) > 3}
                best_score = -1
                for f, _d in matching:
                    exc = (f.exact_excerpt or "").lower()
                    sc = sum(1 for w in q_toks if w in exc)
                    if sc > best_score:
                        best_score = sc
                        best_ev = f.evidence_id
                if not best_ev and matching:
                    best_ev = matching[0][0].evidence_id
                if not best_ev:
                    continue
                faq_candidates.append(
                    {
                        "faq_id": f"faq_{r['checksum']}",
                        "release_id": cand_rel_id,
                        "canonical_question": r["question"],
                        "multilingual_variants": _multilingual_paraphrases(r["question"], r["product_variant"]),
                        "concise_answer": r["content"][:450],
                        "product_variant": r["product_variant"],
                        "evidence_ids": [best_ev],
                        "source_url": r["source_url"],
                        "freshness_status": "fresh_24h",
                        "review_verdict": "pending",
                    }
                )

        faq_out = _ROOT / "data" / "dev" / "candidate_faq_entries.json"
        faq_out.write_text(
            json.dumps({"release_id": cand_rel_id, "count": len(faq_candidates), "entries": faq_candidates}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        # Write human-review markdown table
        md_lines = [
            "# DHRUVA AI — Candidate Offline FAQ Review Table",
            "",
            f"**Candidate Release:** `{cand_rel_id}` | **Rollback Release:** `{prev_release_id}` | **Total Candidates:** {len(faq_candidates)} (all `pending`)",
            "",
            "| # | FAQ ID | Product | Question | Evidence ID | Source URL | Verdict |",
            "|---:|---|---|---|---|---|---|",
        ]
        for idx, fc in enumerate(faq_candidates, start=1):
            md_lines.append(
                f"| {idx} | `{fc['faq_id']}` | {fc['product_variant']} | {fc['canonical_question'][:90]} | `{fc['evidence_ids'][0]}` | {fc['source_url']} | `pending` |"
            )
        (_ROOT / "docs" / "offline_faq_review.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

        await db.commit()

    rss_mb = round(proc.memory_info().rss / (1024 * 1024), 1)
    elapsed_sec = round(time.perf_counter() - t0, 2)
    return {
        "candidate_release_id": cand_rel_id,
        "rollback_release_id": prev_release_id,
        "total_documents_in_candidate": len(existing_members),
        "new_html_indexed": summary.indexed,
        "new_html_unchanged": summary.unchanged,
        "new_html_chunks": summary.chunk_count,
        "index_meta": index_meta,
        "faq_candidates_generated": len(faq_candidates),
        "elapsed_sec": elapsed_sec,
        "rss_mb": rss_mb,
        "activated": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Index approved offline HTML knowledge into a candidate release.")
    parser.add_argument("--extracted-dir", default=str(_ROOT / "data" / "sources" / "offline" / "extracted"))
    parser.add_argument("--scope", default=str(_ROOT / "configs" / "approved_scope.yaml"))
    parser.add_argument("--offline-dir", default=str(_ROOT / "data" / "sources" / "offline"))
    parser.add_argument("--max-faqs", type=int, default=40)
    args = parser.parse_args()
    res = asyncio.run(run_indexing(Path(args.extracted_dir), Path(args.scope), Path(args.offline_dir), args.max_faqs))
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
