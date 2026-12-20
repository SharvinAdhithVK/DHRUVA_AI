"""
Tests for offline corpus importer, release bundle export/import sync,
and Render Free one-time env-based admin bootstrap.
"""

import asyncio
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, func, select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.db.models import AdminUser, BankingFact, DocumentVersion, Release, ReleaseMember, Revocation
from app.ingestion.offline_importer import import_offline_corpus
from app.ingestion.scope import ScopeConfig
from app.main import _bootstrap_admin_from_env
from app.releases.sync import export_release_bundle, import_release_bundle


def test_offline_importer_respects_scope_and_non_synthetic():
    scope = ScopeConfig.from_yaml("E:/DHRUVA_AI/configs/approved_scope.yaml")
    with tempfile.TemporaryDirectory() as tmp:
        off_dir = Path(tmp)
        (off_dir / "savings.html").write_text(
            "<html><head><title>AU Digital Savings</title></head>"
            "<body><h1>Overview</h1><p>Zero balance digital savings account.</p></body></html>",
            encoding="utf-8",
        )
        (off_dir / "excluded.html").write_text("<html><body>Login</body></html>", encoding="utf-8")
        manifest = [
            {"url": "https://www.au.bank.in/personal-banking/savings-account/digital-savings-account", "file": "savings.html"},
            {"url": "https://www.au.bank.in/apply-now/personal", "file": "excluded.html"},
        ]
        (off_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

        async def _run():
            async with AsyncSessionLocal() as db:
                summary = await import_offline_corpus(db, scope, off_dir)
                await db.flush()
                rel = (await db.execute(select(Release).where(Release.release_id == summary.release_id))).scalar_one()
                assert rel.is_synthetic_test is False
                assert summary.authorized == 1
                assert summary.excluded == 1
                assert summary.indexed == 1
                assert summary.chunk_count >= 1
                await db.rollback()

        asyncio.run(_run())


def test_release_bundle_export_import_and_demo_guard(monkeypatch):
    async def _run():
        now = datetime.now(tz=UTC)
        async with AsyncSessionLocal() as db:
            db.add(
                DocumentVersion(
                    source_id="src_sync_1",
                    canonical_url="https://www.au.bank.in/personal-banking/savings-account/test-sync",
                    title="Sync Test Doc",
                    content_hash="hsync1",
                    last_checked_at=now,
                    is_synthetic_test=False,
                )
            )
            db.add(
                BankingFact(
                    evidence_id="ev_sync_1",
                    source_id="src_sync_1",
                    product_variant="AU Digital Savings",
                    field_name="minimum_balance",
                    normalized_value="0",
                    unit="INR",
                    periodicity="monthly",
                    exact_excerpt="Zero minimum balance.",
                    review_verdict="approved",
                )
            )
            db.add(
                Release(
                    release_id="rel_sync_test_001",
                    manifest_hash="mh_sync",
                    embedding_model="BAAI/bge-m3",
                    rerank_model="BAAI/bge-reranker-v2-m3",
                    state="validated",
                    is_synthetic_test=False,
                )
            )
            await db.flush()
            db.add(ReleaseMember(release_id="rel_sync_test_001", source_id="src_sync_1"))
            db.add(Revocation(target_type="evidence_id", target_id="ev_old", reason="superseded"))
            await db.flush()

            bundle = await export_release_bundle(db, "rel_sync_test_001")
            assert bundle["schema_version"] == "dhruva_release_bundle_v1"
            assert len(bundle["facts"]) == 1
            assert len(bundle["revocations"]) >= 1
            await db.rollback()

        # Synthetic bundle must be rejected in demo mode
        syn_bundle = dict(bundle)
        syn_bundle["release"] = dict(bundle["release"], release_id="rel_syn_bad", is_synthetic_test=True)
        monkeypatch.setattr(settings, "APP_ENV", "demo")
        async with AsyncSessionLocal() as db:
            try:
                await import_release_bundle(db, syn_bundle, activate=False)
                assert False, "Expected ValueError for synthetic bundle in demo mode"
            except ValueError:
                pass

    asyncio.run(_run())


def test_one_time_admin_bootstrap_from_env(monkeypatch):
    monkeypatch.setattr(settings, "BOOTSTRAP_ADMIN_USERNAME", "render_admin_1")
    monkeypatch.setattr(settings, "BOOTSTRAP_ADMIN_PASSWORD", "StrongRenderPass!2026")
    monkeypatch.setattr(settings, "BOOTSTRAP_ADMIN_ROLE", "release-admin")

    async def _run():
        async with AsyncSessionLocal() as db:
            await db.execute(delete(AdminUser))
            await db.commit()

        await _bootstrap_admin_from_env()
        async with AsyncSessionLocal() as db:
            cnt = int((await db.execute(select(func.count(AdminUser.id)))).scalar() or 0)
            assert cnt == 1

        # Second call with a different username must be a no-op because admin_user is non-empty
        monkeypatch.setattr(settings, "BOOTSTRAP_ADMIN_USERNAME", "render_admin_2")
        await _bootstrap_admin_from_env()
        async with AsyncSessionLocal() as db:
            cnt = int((await db.execute(select(func.count(AdminUser.id)))).scalar() or 0)
            assert cnt == 1

    asyncio.run(_run())


def test_import_release_bundle_enforces_fk_order():
    """Simulate strict PostgreSQL FK enforcement (PRAGMA foreign_keys=ON) during bundle import."""
    from sqlalchemy import text

    async def _run():
        now = datetime.now(tz=UTC).isoformat()
        bundle = {
            "schema_version": "dhruva_release_bundle_v1",
            "release": {
                "release_id": "rel_fk_order_001",
                "manifest_hash": "mh_fk_001",
                "embedding_model": "BAAI/bge-m3",
                "rerank_model": "BAAI/bge-reranker-v2-m3",
                "embedding_dim": 1024,
                "state": "validated",
                "is_synthetic_test": False,
            },
            "documents": [
                {
                    "source_id": "src_fk_001",
                    "canonical_url": "https://www.au.bank.in/personal-banking/savings-account/fk-test",
                    "title": "FK Order Test Doc",
                    "content_hash": "hfk001",
                    "last_checked_at": now,
                    "is_synthetic_test": False,
                }
            ],
            "chunks": [
                {
                    "chunk_id": "chk_fk_001",
                    "source_id": "src_fk_001",
                    "section_or_page": "Very Long Section Heading " + ("x" * 300),
                    "chunk_index": 0,
                    "text": "Test chunk text.",
                }
            ],
            "facts": [
                {
                    "evidence_id": "ev_fk_001",
                    "source_id": "src_fk_001",
                    "product_variant": "AU Savings",
                    "field_name": "test_field",
                    "normalized_value": "100",
                    "exact_excerpt": "Test excerpt 100.",
                    "review_verdict": "approved",
                }
            ],
            "revocations": [],
        }
        async with AsyncSessionLocal() as db:
            await db.execute(text("PRAGMA foreign_keys=ON"))
            rel_id = await import_release_bundle(db, bundle, activate=True)
            assert rel_id == "rel_fk_order_001"
            from app.db.models import DocumentChunk
            chk = (await db.execute(select(DocumentChunk).where(DocumentChunk.chunk_id == "chk_fk_001"))).scalar_one()
            assert len(chk.section_or_page) <= 255
            await db.rollback()

    asyncio.run(_run())
