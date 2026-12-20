"""Tests for P13-V-PERF04 adaptive query routing, safe cache revalidation, and queue admission/cancellation."""

from datetime import UTC, datetime

import pytest

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.db.models import ActiveRelease, BankingFact, DocumentVersion, Release, ReleaseMember, Revocation
from app.retrieval.planner import build_query_plan
from app.retrieval.router import classify_query_route, is_standalone_greeting
from app.services.cache_service import cache_service
from app.trust.verifier import DiscoveryResponse, VerifiedCitation, VerifiedClaim, revalidate_cached_response


async def _seed_perf04_release() -> tuple[str, str, str]:
    rel_id = "rel_perf04_test"
    src_id = "src_perf04_01"
    ev_id = "ev_perf04_01"
    now = datetime.now(tz=UTC)
    async with AsyncSessionLocal() as db:
        if (await db.execute(Release.__table__.select().where(Release.release_id == rel_id))).first() is None:
            db.add(
                Release(
                    release_id=rel_id,
                    manifest_hash="mh_perf04",
                    embedding_model="mock",
                    rerank_model="mock",
                    state="active",
                    is_synthetic_test=True,
                )
            )
            db.add(
                DocumentVersion(
                    source_id=src_id,
                    canonical_url="https://www.aubank.in/personal-banking/savings-account",
                    title="AU Savings Account",
                    content_hash="hash_perf04",
                    last_checked_at=now,
                    is_synthetic_test=True,
                )
            )
            db.add(
                BankingFact(
                    evidence_id=ev_id,
                    source_id=src_id,
                    product_variant="AU Savings Account",
                    field_name="interest_rate",
                    normalized_value="3.5",
                    unit="% p.a.",
                    periodicity="annual",
                    exact_excerpt="AU Savings Account earns 3.5% p.a.",
                    review_verdict="approved",
                )
            )
            db.add(ReleaseMember(release_id=rel_id, source_id=src_id))
            existing_ptr = (await db.execute(ActiveRelease.__table__.select())).first()
            if existing_ptr is None:
                db.add(ActiveRelease(id=1, release_id=rel_id))
            await db.commit()
    return rel_id, src_id, ev_id


def test_greeting_and_route_classification():
    assert is_standalone_greeting("Hello!") is True
    assert is_standalone_greeting("नमस्ते") is True
    assert is_standalone_greeting("Hello what is AU savings interest rate?") is False

    p_comp = build_query_plan("Compare AU savings account vs digital savings account")
    assert classify_query_route(p_comp, []).route == "deep_retrieval"

    p_simple = build_query_plan("What is AU savings account interest rate?")
    f_single = type(
        "Fact",
        (),
        {
            "product_variant": "AU Savings Account",
            "field_name": "interest_rate",
            "normalized_value": "3.5",
            "evidence_id": "ev_1",
        },
    )()
    assert classify_query_route(p_simple, [f_single]).route == "fast_deterministic"

    f_second = type(
        "Fact",
        (),
        {
            "product_variant": "AU Digital Savings",
            "field_name": "interest_rate",
            "normalized_value": "5.0",
            "evidence_id": "ev_2",
        },
    )()
    assert classify_query_route(p_simple, [f_single, f_second]).route == "standard_hybrid"
    assert classify_query_route(p_simple, [f_single], is_followup=True).route == "deep_retrieval"


@pytest.mark.asyncio
async def test_cache_revalidation_blocks_revoked_and_release_mismatch(client):
    rel_id, src_id, ev_id = await _seed_perf04_release()
    resp = DiscoveryResponse(
        status="verified",
        answer=f"AU Savings interest is 3.5% [{ev_id}].",
        language="en",
        release_id=rel_id,
        is_mock_fixture=False,
        claims=[VerifiedClaim(claim_id="c1", statement="3.5%", evidence_ids=[ev_id])],
        citations=[
            VerifiedCitation(
                evidence_id=ev_id,
                source_id=src_id,
                title="AU Savings Account",
                canonical_url="https://www.aubank.in/personal-banking/savings-account",
                exact_excerpt="AU Savings Account earns 3.5% p.a.",
                last_checked_at="2026-12-19T12:00:00+00:00",
            )
        ],
    )

    async with AsyncSessionLocal() as db:
        assert await revalidate_cached_response(db, resp, "rel_other") is False
        assert await revalidate_cached_response(db, resp, rel_id) is True

        db.add(
            Revocation(
                target_type="evidence_id",
                target_id=ev_id,
                reason="test_revocation",
            )
        )
        await db.flush()
        assert await revalidate_cached_response(db, resp, rel_id) is False
        await db.rollback()


@pytest.mark.asyncio
async def test_fast_greeting_and_job_cancel(client):
    rel_id, _, _ = await _seed_perf04_release()
    await cache_service.invalidate_release(rel_id)
    s_res = client.post("/api/v1/session")
    assert s_res.status_code == 201
    token = s_res.json()["session_token"]

    g_res = client.post(
        "/api/v1/discovery/jobs",
        headers={"X-Dhruva-Session": token},
        json={"query": "Namaste", "language": "hi"},
    )
    assert g_res.status_code == 200
    body = g_res.json()
    assert body["job_status"] == "immediate"
    assert body["result"]["status"] == "verified"
    assert body["result"]["route_used"] == "fast_deterministic"

    # Non-existent job cancel returns 404
    c_res = client.post(
        "/api/v1/discovery/jobs/wjob_missing/cancel",
        headers={"X-Dhruva-Session": token},
    )
    assert c_res.status_code == 404
    assert settings.MAX_PENDING_WORKER_JOBS == 2
