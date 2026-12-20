"""Tests for P06 Voice Transcription and Admin RBAC Control Plane."""

import asyncio
from datetime import UTC, datetime

from app.core.database import AsyncSessionLocal
from app.core.security import hash_password
from app.db.models import AdminUser


def _seed_admin_users() -> None:
    async def _seed():
        from sqlalchemy import select

        async with AsyncSessionLocal() as db:
            for uname, role in [("viewer_1", "viewer"), ("op_1", "operator"), ("rel_1", "release-admin")]:
                if (await db.execute(select(AdminUser).where(AdminUser.username == uname))).scalar_one_or_none() is None:
                    db.add(
                        AdminUser(
                            username=uname,
                            hashed_password=hash_password("AdminPass123!"),
                            role=role,
                            is_active=True,
                        )
                    )
            await db.commit()

    asyncio.run(_seed())


def test_voice_transcribe_and_admin_rbac(client):
    _seed_admin_users()

    # 1. Public voice transcription requires opaque session and returns editable transcript
    sess = client.post("/api/v1/session").json()["session_token"]
    v_resp = client.post(
        "/api/v1/voice/transcribe",
        headers={"X-Dhruva-Session": sess},
        files={"file": ("voice.webm", b"RIFF_SYNTHETIC_AUDIO", "audio/webm")},
        data={"language": "hi"},
    )
    assert v_resp.status_code == 200, v_resp.text
    v_body = v_resp.json()
    assert v_body["editable"] is True
    assert v_body["language"] == "hi"

    # Reject unsupported MIME
    bad_mime = client.post(
        "/api/v1/voice/transcribe",
        headers={"X-Dhruva-Session": sess},
        files={"file": ("bad.exe", b"MZ", "application/x-msdownload")},
    )
    assert bad_mime.status_code == 415

    # 2. Admin RBAC enforcement
    v_tok = client.post("/api/v1/admin/login", json={"username": "viewer_1", "password": "AdminPass123!"}).json()["token"]
    op_tok = client.post("/api/v1/admin/login", json={"username": "op_1", "password": "AdminPass123!"}).json()["token"]

    # Viewer can read coverage, forbidden from triggering refresh
    cov = client.get("/api/v1/admin/coverage", headers={"Authorization": f"Bearer {v_tok}"})
    assert cov.status_code == 200
    assert "inventory_urls" in cov.json()

    forbid = client.post(
        "/api/v1/admin/refresh",
        headers={"Authorization": f"Bearer {v_tok}"},
        json={"scope_version": "test-scope"},
    )
    assert forbid.status_code == 403

    # Operator can trigger refresh (202) and poll status
    ref = client.post(
        "/api/v1/admin/refresh",
        headers={"Authorization": f"Bearer {op_tok}"},
        json={"scope_version": f"scope_{int(datetime.now(tz=UTC).timestamp())}"},
    )
    assert ref.status_code == 202
    job_id = ref.json()["job_id"]
    st = client.get(f"/api/v1/admin/refresh/{job_id}", headers={"Authorization": f"Bearer {op_tok}"})
    assert st.status_code == 200
    assert st.json()["state"] == "queued"
