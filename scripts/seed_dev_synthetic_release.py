"""
Seed a clearly labelled synthetic development release (is_synthetic_test=True)
in the local dev database so /health/ready and local UI/worker verification work
before authorized AU Bank corpus ingestion is unblocked.

Usage:
    python scripts/seed_dev_synthetic_release.py
"""

import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

_DHRUVA_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _DHRUVA_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from sqlalchemy import select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.db.models import (
    ActiveRelease,
    BankingFact,
    DocumentChunk,
    DocumentVersion,
    Release,
    ReleaseMember,
)
from app.releases.manager import activate_release, build_and_validate_candidate_release

SYNTHETIC_RELEASE_ID = "rel_dev_synthetic_001"


async def seed_dev_release() -> str:
    if settings.APP_ENV == "demo":
        raise RuntimeError("Refusing to seed synthetic TEST release in demo mode.")

    now = datetime.now(tz=UTC)
    async with AsyncSessionLocal() as db:
        existing = (
            await db.execute(select(Release).where(Release.release_id == SYNTHETIC_RELEASE_ID))
        ).scalar_one_or_none()
        if existing is not None:
            active = (await db.execute(select(ActiveRelease).limit(1))).scalar_one_or_none()
            if active is None:
                db.add(ActiveRelease(release_id=SYNTHETIC_RELEASE_ID, generation=1))
                await db.commit()
            return SYNTHETIC_RELEASE_ID

        docs = [
            DocumentVersion(
                source_id="src_dev_syn_savings",
                canonical_url="https://example.test/synthetic/digital-savings",
                title="TEST Synthetic Digital Savings Account",
                content_hash="syn_hash_savings_001",
                last_checked_at=now,
                is_synthetic_test=True,
            ),
            DocumentVersion(
                source_id="src_dev_syn_royale",
                canonical_url="https://example.test/synthetic/royale-savings",
                title="TEST Synthetic Royale Savings Account",
                content_hash="syn_hash_royale_001",
                last_checked_at=now,
                is_synthetic_test=True,
            ),
            DocumentVersion(
                source_id="src_dev_syn_fd",
                canonical_url="https://example.test/synthetic/fixed-deposit",
                title="TEST Synthetic Fixed Deposit Rates",
                content_hash="syn_hash_fd_001",
                last_checked_at=now,
                is_synthetic_test=True,
            ),
        ]
        for d in docs:
            if (
                await db.execute(select(DocumentVersion).where(DocumentVersion.source_id == d.source_id))
            ).scalar_one_or_none() is None:
                db.add(d)

        chunks = [
            DocumentChunk(
                chunk_id="chk_dev_syn_1",
                source_id="src_dev_syn_savings",
                section_or_page="minimum_balance",
                chunk_index=0,
                text=(
                    "TEST Digital Savings Account requires a zero minimum balance (0 INR monthly). "
                    "Bachat khata me minimum balance zero hai."
                ),
                product_tag="TEST Digital Savings",
            ),
            DocumentChunk(
                chunk_id="chk_dev_syn_2",
                source_id="src_dev_syn_savings",
                section_or_page="interest_rate",
                chunk_index=1,
                text=(
                    "TEST Digital Savings Account offers up to 7.25% per annum interest rate "
                    "with monthly interest payout."
                ),
                product_tag="TEST Digital Savings",
            ),
            DocumentChunk(
                chunk_id="chk_dev_syn_3",
                source_id="src_dev_syn_royale",
                section_or_page="minimum_balance",
                chunk_index=0,
                text=(
                    "TEST Royale Savings Account requires a minimum average monthly balance of "
                    "100000 INR per month and offers dedicated relationship banking."
                ),
                product_tag="TEST Royale Savings",
            ),
            DocumentChunk(
                chunk_id="chk_dev_syn_4",
                source_id="src_dev_syn_fd",
                section_or_page="interest_rate",
                chunk_index=0,
                text=(
                    "TEST Fixed Deposit offers up to 8.00% per annum for senior citizens "
                    "and 7.50% per annum for regular depositors."
                ),
                product_tag="TEST Fixed Deposit",
            ),
        ]
        for c in chunks:
            if (
                await db.execute(select(DocumentChunk).where(DocumentChunk.chunk_id == c.chunk_id))
            ).scalar_one_or_none() is None:
                db.add(c)

        facts = [
            BankingFact(
                evidence_id="ev_dev_syn_1",
                source_id="src_dev_syn_savings",
                product_variant="TEST Digital Savings",
                field_name="minimum_balance",
                normalized_value="0",
                unit="INR",
                periodicity="monthly",
                exact_excerpt="TEST Digital Savings Account requires a zero minimum balance (0 INR monthly).",
                review_verdict="approved",
            ),
            BankingFact(
                evidence_id="ev_dev_syn_2",
                source_id="src_dev_syn_savings",
                product_variant="TEST Digital Savings",
                field_name="interest_rate",
                normalized_value="7.25",
                unit="%",
                periodicity="per annum",
                exact_excerpt="TEST Digital Savings Account offers up to 7.25% per annum interest rate.",
                review_verdict="approved",
            ),
            BankingFact(
                evidence_id="ev_dev_syn_3",
                source_id="src_dev_syn_royale",
                product_variant="TEST Royale Savings",
                field_name="minimum_balance",
                normalized_value="100000",
                unit="INR",
                periodicity="monthly",
                exact_excerpt="TEST Royale Savings Account requires a minimum average monthly balance of 100000 INR per month.",
                review_verdict="approved",
            ),
            BankingFact(
                evidence_id="ev_dev_syn_4",
                source_id="src_dev_syn_fd",
                product_variant="TEST Fixed Deposit",
                field_name="interest_rate",
                normalized_value="7.50",
                unit="%",
                periodicity="per annum",
                exact_excerpt="TEST Fixed Deposit offers 7.50% per annum for regular depositors.",
                review_verdict="approved",
            ),
        ]
        for f in facts:
            if (
                await db.execute(select(BankingFact).where(BankingFact.evidence_id == f.evidence_id))
            ).scalar_one_or_none() is None:
                db.add(f)

        releases_root = _DHRUVA_ROOT / "data" / "dev" / "releases"
        db.add(
            Release(
                release_id=SYNTHETIC_RELEASE_ID,
                manifest_hash="syn_manifest_dev_001",
                embedding_model=settings.EMBEDDING_MODEL,
                rerank_model=settings.RERANK_MODEL,
                state="candidate",
                is_synthetic_test=True,
            )
        )
        await db.flush()

        for d in docs:
            db.add(ReleaseMember(release_id=SYNTHETIC_RELEASE_ID, source_id=d.source_id))

        await db.flush()
        await build_and_validate_candidate_release(
            db,
            SYNTHETIC_RELEASE_ID,
            releases_root,
        )
        await activate_release(
            db,
            SYNTHETIC_RELEASE_ID,
            actor="seed_dev_script",
            role="release-admin",
            reason="synthetic_dev_initialization",
        )
        await db.commit()
        return SYNTHETIC_RELEASE_ID


def main() -> None:
    rel_id = asyncio.run(seed_dev_release())
    print(f"Seeded synthetic development release: {rel_id} (is_synthetic_test=True)")


if __name__ == "__main__":
    main()
