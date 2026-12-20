"""Integration test for the P02 vertical thin slice (sessions, readiness, search/chat, trust gate)."""

import asyncio
from datetime import UTC, datetime

from sqlalchemy import delete

from app.core.database import AsyncSessionLocal
from app.db.models import (
    ActiveRelease,
    BankingFact,
    DocumentVersion,
    Release,
    ReleaseMember,
)


def _clear_active_release() -> None:
    async def _clear():
        async with AsyncSessionLocal() as db:
            await db.execute(delete(ActiveRelease))
            await db.commit()

    asyncio.run(_clear())


def _seed_active_test_release() -> None:
    async def _seed():
        now = datetime.now(tz=UTC)
        async with AsyncSessionLocal() as db:
            db.add(
                DocumentVersion(
                    source_id="src_thin_slice",
                    canonical_url="https://example.test/savings-demo",
                    title="TEST Synthetic Savings Guide",
                    content_hash="hash_thin_1",
                    last_checked_at=now,
                    is_synthetic_test=True,
                )
            )
            db.add(
                BankingFact(
                    evidence_id="ev_thin_1",
                    source_id="src_thin_slice",
                    product_variant="TEST Digital Savings",
                    field_name="minimum_balance",
                    normalized_value="0",
                    unit="INR",
                    periodicity="monthly",
                    exact_excerpt="TEST Digital Savings has zero minimum balance requirement.",
                    review_verdict="approved",
                )
            )
            db.add(
                Release(
                    release_id="rel_test_001",
                    manifest_hash="mh_001",
                    embedding_model="mock",
                    rerank_model="mock",
                    state="active",
                    is_synthetic_test=True,
                )
            )
            await db.flush()
            db.add(ReleaseMember(release_id="rel_test_001", source_id="src_thin_slice"))
            db.add(ActiveRelease(release_id="rel_test_001", generation=1))
            await db.commit()

    asyncio.run(_seed())


def test_thin_slice_lifecycle(client):
    # 1. Liveness ok; readiness fails closed (503) before any active release exists
    _clear_active_release()
    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code == 503

    # 2. Seed synthetic TEST release -> readiness becomes 200
    _seed_active_test_release()
    ready = client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["active_release"] == "rel_test_001"

    # 3. Discovery requires valid opaque anonymous session
    unauth = client.post("/api/v1/chat", json={"query": "minimum balance"})
    assert unauth.status_code == 401

    sess = client.post("/api/v1/session")
    assert sess.status_code == 201
    token = sess.json()["session_token"]
    headers = {"X-Dhruva-Session": token}

    # 4. Verified answer with citations and no-store header
    resp = client.post("/api/v1/chat", headers=headers, json={"query": "What is the minimum balance for TEST Digital Savings?"})
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "no-store"
    body = resp.json()
    assert body["status"] == "verified"
    assert body["release_id"] == "rel_test_001"
    assert len(body["citations"]) == 1
    assert body["citations"][0]["evidence_id"] == "ev_thin_1"

    # 5. Out-of-scope / unavailable query fails closed
    miss = client.post("/api/v1/search", headers=headers, json={"query": "cryptocurrency futures margin"})
    assert miss.status_code == 200
    assert miss.json()["status"] == "unable_to_verify"

    # 6. Clear session
    del_resp = client.delete("/api/v1/session", headers=headers)
    assert del_resp.status_code == 204
    assert client.post("/api/v1/chat", headers=headers, json={"query": "minimum balance"}).status_code == 401
