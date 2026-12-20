"""
Tests for Release Management, Conflict Quarantine, 12h Scheduler,
Atomic Activation/Rollback with Global Revocation, Versioned Cache, and Backup/Restore.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.core.database import AsyncSessionLocal
from app.db.models import (
    BankingFact,
    DocumentChunk,
    DocumentVersion,
    Release,
    ReleaseMember,
    Revocation,
)
from app.releases.backup import export_consistent_backup, verify_and_restore_backup
from app.releases.manager import (
    activate_release,
    build_and_validate_candidate_release,
    detect_and_quarantine_conflicts,
    resolve_conflict,
    rollback_release,
)
from app.releases.scheduler import enqueue_refresh_job, is_scheduled_refresh_due
from app.services.cache_service import cache_service
from app.trust.verifier import ProposedClaim, verify_proposed_claims


@pytest.mark.asyncio
async def test_scheduler_idempotency_and_12h_due():
    async with AsyncSessionLocal() as db:
        assert await is_scheduled_refresh_due(db, "scope_sched_1") is True
        j1 = await enqueue_refresh_job(db, "scope_sched_1", "op1", "idem_k1")
        j2 = await enqueue_refresh_job(db, "scope_sched_1", "op1", "idem_k1")
        assert j1.job_id == j2.job_id

        with pytest.raises(RuntimeError, match="already active"):
            await enqueue_refresh_job(db, "scope_sched_1", "op1", "idem_k2")

        j1.state = "completed"
        j1.last_full_success_at = datetime.now(tz=UTC) - timedelta(hours=2)
        await db.flush()
        assert await is_scheduled_refresh_due(db, "scope_sched_1") is False
        assert (
            await is_scheduled_refresh_due(
                db, "scope_sched_1", now=datetime.now(tz=UTC) + timedelta(hours=13)
            )
            is True
        )
        await db.commit()


@pytest.mark.asyncio
async def test_conflict_quarantine_activation_rollback_and_backup(tmp_path: Path):
    now = datetime.now(tz=UTC)
    releases_root = tmp_path / "releases"

    async with AsyncSessionLocal() as db:
        # Seed two versions of a synthetic product document with conflicting fee values
        db.add_all(
            [
                DocumentVersion(
                    source_id="src_r1",
                    canonical_url="https://example.test/r1",
                    title="TEST Product R1",
                    content_hash="hr1",
                    last_checked_at=now,
                    is_synthetic_test=True,
                ),
                DocumentVersion(
                    source_id="src_r2",
                    canonical_url="https://example.test/r2",
                    title="TEST Product R2",
                    content_hash="hr2",
                    last_checked_at=now,
                    is_synthetic_test=True,
                ),
                DocumentChunk(
                    chunk_id="chk_r1_0",
                    source_id="src_r1",
                    section_or_page="fees",
                    chunk_index=0,
                    text="TEST Platinum Card annual fee is INR 500 per year.",
                ),
                DocumentChunk(
                    chunk_id="chk_r2_0",
                    source_id="src_r2",
                    section_or_page="fees",
                    chunk_index=0,
                    text="TEST Platinum Card annual fee is INR 750 per year.",
                ),
                BankingFact(
                    evidence_id="ev_r1",
                    source_id="src_r1",
                    product_variant="TEST Platinum Card",
                    field_name="annual_fee",
                    normalized_value="500",
                    unit="INR",
                    periodicity="per_year",
                    exact_excerpt="TEST Platinum Card annual fee is INR 500 per year.",
                    review_verdict="approved",
                ),
                BankingFact(
                    evidence_id="ev_r2",
                    source_id="src_r2",
                    product_variant="TEST Platinum Card",
                    field_name="annual_fee",
                    normalized_value="750",
                    unit="INR",
                    periodicity="per_year",
                    exact_excerpt="TEST Platinum Card annual fee is INR 750 per year.",
                    review_verdict="approved",
                ),
                Release(
                    release_id="rel_v1",
                    manifest_hash="m1",
                    embedding_model="mock",
                    rerank_model="mock",
                    state="candidate",
                    is_synthetic_test=True,
                ),
                Release(
                    release_id="rel_v2",
                    manifest_hash="m2",
                    embedding_model="mock",
                    rerank_model="mock",
                    state="candidate",
                    is_synthetic_test=True,
                ),
            ]
        )
        await db.flush()
        db.add_all(
            [
                ReleaseMember(release_id="rel_v1", source_id="src_r1"),
                ReleaseMember(release_id="rel_v2", source_id="src_r1"),
                ReleaseMember(release_id="rel_v2", source_id="src_r2"),
            ]
        )
        await db.commit()

        # 1. Validate & activate rel_v1
        await build_and_validate_candidate_release(db, "rel_v1", releases_root)
        ptr1 = await activate_release(db, "rel_v1", actor="rel_admin", role="release-admin")
        assert ptr1.release_id == "rel_v1"

        # 2. Detect conflict in rel_v2 -> quarantines both & blocks validation
        opened = await detect_and_quarantine_conflicts(db, "rel_v2")
        assert opened == 1
        with pytest.raises(ValueError, match="open conflicts"):
            await build_and_validate_candidate_release(db, "rel_v2", releases_root)

        # 3. Reviewer resolves conflict -> rel_v2 validates & activates
        from sqlalchemy import select

        from app.db.models import FactConflict

        conf = (await db.execute(select(FactConflict).limit(1))).scalar_one()
        await resolve_conflict(
            db,
            conflict_id=conf.id,
            winner_evidence_id="ev_r2",
            resolution_note="Verified latest synthetic schedule",
            actor="rev_1",
            role="reviewer",
        )
        await build_and_validate_candidate_release(db, "rel_v2", releases_root)
        ptr2 = await activate_release(db, "rel_v2", actor="rel_admin", role="release-admin")
        assert ptr2.release_id == "rel_v2"
        assert ptr2.generation > 1

        # 4. Global revocation of ev_r1 survives rollback to rel_v1
        db.add(
            Revocation(
                target_type="evidence_id",
                target_id="ev_r1",
                reason="Withdrawn in synthetic test",
            )
        )
        await db.flush()
        ptr_rb = await rollback_release(db, "rel_v1", actor="rel_admin", role="release-admin")
        assert ptr_rb.release_id == "rel_v1"

        ok_claims, _, reasons = await verify_proposed_claims(
            db,
            [ProposedClaim(claim_id="c1", statement="Fee 500", evidence_ids=["ev_r1"])],
            now=now,
        )
        assert len(ok_claims) == 0
        assert any("revoked" in r for r in reasons)

        # 5. Version-aware cache key differs across releases
        k1 = cache_service.make_versioned_key("rel_v1", "p1", "en", "mock", "annual fee")
        k2 = cache_service.make_versioned_key("rel_v2", "p1", "en", "mock", "annual fee")
        assert k1 != k2

        # 6. Consistent backup export + isolated restore
        backup_dir = tmp_path / "backup_snap"
        restore_dir = tmp_path / "restore_ns"
        await export_consistent_backup(db, backup_dir)
        restored = verify_and_restore_backup(backup_dir, restore_dir)
        assert restored["verified_files"] >= 3
        assert restored["releases_restored"] >= 2
        await db.commit()
