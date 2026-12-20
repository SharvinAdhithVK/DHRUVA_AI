"""
Tests for Alternative B authenticated outbound local inference worker:
- Invalid/missing worker credentials & unconfigured key fail-closed
- Worker registration, heartbeat, online/offline TTL status
- Job claiming, lease expiry, bounded retry & recovery
- Duplicate submission rejection (409)
- Concurrent discovery jobs & Render-side Trust Gate enforcement (rejects fabricated evidence)
- Ephemeral voice audio handling (no raw microphone bytes persisted in DB)
"""

import asyncio
import json
import threading
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.db.models import ActiveRelease, BankingFact, DocumentVersion, Release, ReleaseMember, WorkerJob, WorkerNode


def _ensure_test_release() -> None:
    async def _seed():
        now = datetime.now(tz=UTC)
        async with AsyncSessionLocal() as db:
            if (await db.execute(select(Release).where(Release.release_id == "rel_worker_test"))).scalar_one_or_none() is None:
                db.add(
                    DocumentVersion(
                        source_id="src_worker_1",
                        canonical_url="https://example.test/worker-savings",
                        title="TEST Worker Savings",
                        content_hash="hw1",
                        last_checked_at=now,
                        is_synthetic_test=True,
                    )
                )
                db.add(
                    BankingFact(
                        evidence_id="ev_worker_1",
                        source_id="src_worker_1",
                        product_variant="TEST Digital Savings",
                        field_name="minimum_balance",
                        normalized_value="0",
                        unit="INR",
                        periodicity="monthly",
                        exact_excerpt="TEST Digital Savings has zero minimum balance.",
                        review_verdict="approved",
                    )
                )
                db.add(
                    Release(
                        release_id="rel_worker_test",
                        manifest_hash="mh_worker",
                        embedding_model="mock",
                        rerank_model="mock",
                        state="active",
                        is_synthetic_test=True,
                    )
                )
                await db.flush()
                db.add(ReleaseMember(release_id="rel_worker_test", source_id="src_worker_1"))
            active = (await db.execute(select(ActiveRelease).limit(1))).scalar_one_or_none()
            if active is None:
                db.add(ActiveRelease(release_id="rel_worker_test", generation=1))
            else:
                active.release_id = "rel_worker_test"
            await db.commit()

    asyncio.run(_seed())


def test_worker_auth_fail_closed(client, monkeypatch):
    monkeypatch.setattr(settings, "WORKER_API_KEY", "")
    assert client.post("/api/v1/worker/register", json={"worker_id": "w1", "hostname": "h1"}).status_code == 503

    monkeypatch.setattr(settings, "WORKER_API_KEY", "super-secret-worker-key")
    assert client.post("/api/v1/worker/register", json={"worker_id": "w1", "hostname": "h1"}).status_code == 401
    assert (
        client.post(
            "/api/v1/worker/register",
            headers={"X-Worker-Key": "wrong-key"},
            json={"worker_id": "w1", "hostname": "h1"},
        ).status_code
        == 401
    )

    # Public session token cannot authenticate as a worker
    sess = client.post("/api/v1/session").json()["session_token"]
    assert (
        client.get("/api/v1/worker/status", headers={"X-Dhruva-Session": sess}).status_code == 401
    )


def test_worker_register_heartbeat_and_offline_fail_closed(client, monkeypatch):
    _ensure_test_release()
    monkeypatch.setattr(settings, "WORKER_API_KEY", "test-worker-key")
    monkeypatch.setattr(settings, "MODEL_PROVIDER", "remote_worker")
    monkeypatch.setattr(settings, "WORKER_HEARTBEAT_TTL_SECONDS", 30)
    hdrs = {"X-Worker-Key": "test-worker-key"}

    reg = client.post(
        "/api/v1/worker/register",
        headers=hdrs,
        json={"worker_id": "w-local-1", "hostname": "laptop", "capabilities": ["bge-m3", "qwen2.5:3b"]},
    )
    assert reg.status_code == 200
    assert client.get("/api/v1/worker/status", headers=hdrs).json()["online_workers"] >= 1

    # Simulate stale heartbeat -> worker offline -> /api/v1/chat fails closed with unavailable
    async def _stale():
        async with AsyncSessionLocal() as db:
            nodes = (await db.execute(select(WorkerNode))).scalars().all()
            for n in nodes:
                n.last_heartbeat_at = datetime.now(tz=UTC) - timedelta(seconds=120)
            await db.commit()

    asyncio.run(_stale())
    assert client.get("/api/v1/worker/status", headers=hdrs).json()["online_workers"] == 0

    sess = client.post("/api/v1/session").json()["session_token"]
    resp = client.post(
        "/api/v1/chat",
        headers={"X-Dhruva-Session": sess},
        json={"query": "What is the minimum balance for TEST Digital Savings?"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "unavailable"


def test_worker_lease_expiry_retry_and_duplicate_submission(client, monkeypatch):
    monkeypatch.setattr(settings, "WORKER_API_KEY", "test-worker-key")
    hdrs = {"X-Worker-Key": "test-worker-key"}
    client.post("/api/v1/worker/register", headers=hdrs, json={"worker_id": "w-lease-1", "hostname": "h1"})
    client.post("/api/v1/worker/register", headers=hdrs, json={"worker_id": "w-lease-2", "hostname": "h2"})

    async def _insert_job():
        async with AsyncSessionLocal() as db:
            db.add(
                WorkerJob(
                    job_id="wjob_lease_test",
                    job_type="discovery",
                    release_id="rel_worker_test",
                    status="pending",
                    payload_json=json.dumps({"query": "test", "evidence_items": []}),
                    max_attempts=2,
                )
            )
            await db.commit()

    asyncio.run(_insert_job())

    c1 = client.post("/api/v1/worker/jobs/claim", headers=hdrs, json={"worker_id": "w-lease-1"})
    assert c1.status_code == 200
    assert c1.json()["job"]["job_id"] == "wjob_lease_test"
    assert c1.json()["job"]["attempt"] == 1

    # Expire lease manually -> w-lease-2 should recover and re-claim attempt 2
    async def _expire():
        async with AsyncSessionLocal() as db:
            j = (await db.execute(select(WorkerJob).where(WorkerJob.job_id == "wjob_lease_test"))).scalar_one()
            j.lease_expires_at = datetime.now(tz=UTC) - timedelta(seconds=5)
            await db.commit()

    asyncio.run(_expire())
    c2 = client.post("/api/v1/worker/jobs/claim", headers=hdrs, json={"worker_id": "w-lease-2"})
    assert c2.json()["job"]["job_id"] == "wjob_lease_test"
    assert c2.json()["job"]["attempt"] == 2

    # Wrong worker cannot submit
    bad_sub = client.post(
        "/api/v1/worker/jobs/wjob_lease_test/submit",
        headers=hdrs,
        json={"worker_id": "w-lease-1", "result": {"claims": []}},
    )
    assert bad_sub.status_code == 409

    # Valid submission succeeds
    ok_sub = client.post(
        "/api/v1/worker/jobs/wjob_lease_test/submit",
        headers=hdrs,
        json={"worker_id": "w-lease-2", "result": {"claims": []}},
    )
    assert ok_sub.status_code == 200

    # Duplicate submission rejected with 409
    dup_sub = client.post(
        "/api/v1/worker/jobs/wjob_lease_test/submit",
        headers=hdrs,
        json={"worker_id": "w-lease-2", "result": {"claims": []}},
    )
    assert dup_sub.status_code == 409


def test_worker_concurrent_jobs_and_render_trust_gate(client, monkeypatch):
    _ensure_test_release()
    monkeypatch.setattr(settings, "WORKER_API_KEY", "test-worker-key")
    monkeypatch.setattr(settings, "MODEL_PROVIDER", "remote_worker")
    monkeypatch.setattr(settings, "WORKER_JOB_TIMEOUT_SECONDS", 8)
    hdrs = {"X-Worker-Key": "test-worker-key"}

    client.post("/api/v1/worker/register", headers=hdrs, json={"worker_id": "w-conc", "hostname": "h1"})

    stop_flag = threading.Event()

    def _worker_thread():
        while not stop_flag.is_set():
            c = client.post("/api/v1/worker/jobs/claim", headers=hdrs, json={"worker_id": "w-conc"})
            job = c.json().get("job")
            if job:
                if job["job_type"] == "discovery":
                    q = job["payload"]["query"].lower()
                    if "fabricate" in q:
                        res = {
                            "claims": [
                                {
                                    "claim_id": "c1",
                                    "statement": "Fabricated claim.",
                                    "evidence_ids": ["ev_invented_999"],
                                    "product_variant": "TEST Digital Savings",
                                    "numeric_value": "99",
                                    "unit": "%",
                                }
                            ],
                        }
                    else:
                        res = {
                            "claims": [
                                {
                                    "claim_id": "c1",
                                    "statement": "TEST Digital Savings has zero minimum balance (0 INR monthly).",
                                    "evidence_ids": ["ev_worker_1"],
                                    "product_variant": "TEST Digital Savings",
                                    "numeric_value": "0",
                                    "unit": "INR",
                                    "periodicity": "monthly",
                                }
                            ],
                        }
                elif job["job_type"] == "voice_transcribe":
                    aud = client.get(f"/api/v1/worker/jobs/{job['job_id']}/audio", headers=hdrs)
                    assert aud.status_code == 200
                    assert aud.content == b"FAKE_WEBM_AUDIO_BYTES"
                    res = {"text": "TEST Digital Savings minimum balance", "language": "en"}
                client.post(
                    f"/api/v1/worker/jobs/{job['job_id']}/submit",
                    headers=hdrs,
                    json={"worker_id": "w-conc", "result": res},
                )
            time.sleep(0.05)

    t = threading.Thread(target=_worker_thread, daemon=True)
    t.start()
    try:
        sess1 = client.post("/api/v1/session").json()["session_token"]
        sess2 = client.post("/api/v1/session").json()["session_token"]

        results = {}

        def _call(idx, s, q):
            results[idx] = client.post(
                "/api/v1/chat", headers={"X-Dhruva-Session": s}, json={"query": q}
            ).json()

        t1 = threading.Thread(target=_call, args=(1, sess1, "TEST Digital Savings minimum balance"))
        t2 = threading.Thread(target=_call, args=(2, sess2, "minimum balance TEST Digital Savings"))
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)

        assert results[1]["status"] == "verified"
        assert results[2]["status"] == "verified"
        assert len(results[1]["citations"]) == 1

        # Render-side Trust Gate MUST reject fabricated evidence IDs even from an authenticated worker
        bad = client.post(
            "/api/v1/chat",
            headers={"X-Dhruva-Session": sess1},
            json={"query": "fabricate TEST Digital Savings minimum balance"},
        ).json()
        assert bad["status"] == "unable_to_verify"

        # Voice transcription via remote_worker keeps raw audio out of DB
        vresp = client.post(
            "/api/v1/voice/transcribe",
            headers={"X-Dhruva-Session": sess1},
            files={"file": ("clip.webm", b"FAKE_WEBM_AUDIO_BYTES", "audio/webm")},
            data={"language": "en"},
        )
        assert vresp.status_code == 200
        assert vresp.json()["transcript"] == "TEST Digital Savings minimum balance"

        async def _verify_no_audio_in_db():
            async with AsyncSessionLocal() as db:
                jobs = (await db.execute(select(WorkerJob).where(WorkerJob.job_type == "voice_transcribe"))).scalars().all()
                assert len(jobs) >= 1
                for j in jobs:
                    assert "FAKE_WEBM_AUDIO_BYTES" not in j.payload_json

        asyncio.run(_verify_no_audio_in_db())
    finally:
        stop_flag.set()
        t.join(timeout=2)


def test_async_discovery_job_polling_and_session_ownership(client, monkeypatch):
    _ensure_test_release()
    monkeypatch.setattr(settings, "WORKER_API_KEY", "test-worker-key")
    monkeypatch.setattr(settings, "MODEL_PROVIDER", "remote_worker")
    hdrs = {"X-Worker-Key": "test-worker-key"}
    client.post("/api/v1/worker/register", headers=hdrs, json={"worker_id": "w-async", "hostname": "h1"})

    s1 = client.post("/api/v1/session").json()["session_token"]
    s2 = client.post("/api/v1/session").json()["session_token"]

    # Submit async job as session 1
    sub = client.post(
        "/api/v1/discovery/jobs",
        headers={"X-Dhruva-Session": s1},
        json={"query": "TEST Digital Savings minimum balance", "language": "en"},
    )
    assert sub.status_code == 200
    job_id = sub.json()["job_id"]
    assert sub.json()["job_status"] == "queued"

    # Session 2 MUST be forbidden from polling Session 1's job
    forbidden = client.get(f"/api/v1/discovery/jobs/{job_id}", headers={"X-Dhruva-Session": s2})
    assert forbidden.status_code == 403

    # Worker claims and submits valid result
    claim = client.post("/api/v1/worker/jobs/claim", headers=hdrs, json={"worker_id": "w-async"}).json()["job"]
    assert claim["job_id"] == job_id
    client.post(
        f"/api/v1/worker/jobs/{job_id}/submit",
        headers=hdrs,
        json={
            "worker_id": "w-async",
            "result": {
                "claims": [
                    {
                        "claim_id": "c1",
                        "statement": "TEST Digital Savings has zero minimum balance (0 INR monthly).",
                        "evidence_ids": ["ev_worker_1"],
                        "product_variant": "TEST Digital Savings",
                        "numeric_value": "0",
                        "unit": "INR",
                        "periodicity": "monthly",
                    }
                ]
            },
        },
    )

    # Session 1 polls and receives verified result
    done = client.get(f"/api/v1/discovery/jobs/{job_id}", headers={"X-Dhruva-Session": s1})
    assert done.status_code == 200
    assert done.json()["job_status"] == "completed"
    assert done.json()["result"]["status"] == "verified"

    # Queue saturation fails closed with safe busy/unavailable response
    monkeypatch.setattr(settings, "MAX_PENDING_WORKER_JOBS", 1)
    q1 = client.post(
        "/api/v1/discovery/jobs",
        headers={"X-Dhruva-Session": s1},
        json={"query": "TEST Digital Savings minimum balance", "language": "en"},
    )
    assert q1.json()["job_status"] == "queued"
    q2 = client.post(
        "/api/v1/discovery/jobs",
        headers={"X-Dhruva-Session": s2},
        json={"query": "TEST Digital Savings minimum balance", "language": "en"},
    )
    assert q2.json()["job_status"] == "immediate"
    assert q2.json()["result"]["status"] == "unavailable"
