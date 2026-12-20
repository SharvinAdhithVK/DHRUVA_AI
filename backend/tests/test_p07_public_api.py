"""Tests for P07 public endpoints, guided journeys, OfficialRoute schema, and comparison citations."""

import asyncio
from datetime import UTC, datetime

from app.core.database import AsyncSessionLocal
from app.db.models import ActiveRelease, Release
from app.policy.guard import load_official_route


def _ensure_active_release() -> None:
    async def _seed():
        async with AsyncSessionLocal() as db:
            from sqlalchemy import select

            if (await db.execute(select(ActiveRelease).limit(1))).scalar_one_or_none() is None:
                rel_id = f"rel_p07_{int(datetime.now(tz=UTC).timestamp())}"
                db.add(
                    Release(
                        release_id=rel_id,
                        manifest_hash="m_p07",
                        embedding_model="mock",
                        rerank_model="mock",
                        state="active",
                        is_synthetic_test=True,
                    )
                )
                await db.flush()
                db.add(ActiveRelease(release_id=rel_id, generation=1))
                await db.commit()

    asyncio.run(_seed())


def test_widget_config_and_feedback(client):
    cfg = client.get("/api/v1/widget/config")
    assert cfg.status_code == 200
    body = cfg.json()
    assert body["prototype_label"] == "DHRUVA AI – hackathon prototype"
    assert set(body["supported_languages"]) == {"en", "hi", "hinglish"}

    # Feedback requires opaque session and rejects free-form extra fields
    sess = client.post("/api/v1/session").json()["session_token"]
    bad_fb = client.post(
        "/api/v1/feedback",
        headers={"X-Dhruva-Session": sess},
        json={"rating": "helpful", "reason_code": "accurate_cited", "free_text": "My PIN is 1234"},
    )
    assert bad_fb.status_code == 422

    ok_fb = client.post(
        "/api/v1/feedback",
        headers={"X-Dhruva-Session": sess},
        json={"rating": "helpful", "reason_code": "accurate_cited", "language": "en"},
    )
    assert ok_fb.status_code == 201
    assert ok_fb.json()["status"] == "recorded"


def test_guided_journeys_and_route_registry(client):
    _ensure_active_release()
    # OfficialRoute schema validation
    sup = load_official_route("au_official_support")
    assert sup is not None
    assert sup["approved_url"].startswith("https://www.au.bank.in/")

    sess = client.post("/api/v1/session").json()["session_token"]
    headers = {"X-Dhruva-Session": sess}

    # Journey 1: Savings suitability without preferences -> clarify (no personalized advice)
    j1 = client.post("/api/v1/chat", headers=headers, json={"query": "Which savings account is suitable for me?"})
    assert j1.status_code == 200
    assert j1.json()["status"] == "clarify"

    # Journey 2: Incomplete process -> clarify + verified official support route
    j2 = client.post("/api/v1/chat", headers=headers, json={"query": "I am unable to complete a process. What should I do next?"})
    assert j2.status_code == 200
    j2_body = j2.json()
    assert j2_body["status"] == "clarify"
    assert j2_body["official_route"]["route_id"] == "au_official_support"

    # Journey 3: Terminology not in approved glossary -> unable_to_verify (never model memory)
    j3 = client.post("/api/v1/chat", headers=headers, json={"query": "Explain this banking term: synthetic_unknown_term"})
    assert j3.status_code == 200
    assert j3.json()["status"] == "unable_to_verify"
