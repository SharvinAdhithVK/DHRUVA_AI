"""P10 Admin Control Plane tests: logout revocation, metrics, audit, allowlisted config."""


def test_admin_logout_metrics_audit_and_allowlisted_config(client):
    # Reuse admin users seeded in test_voice_admin_p06 or login directly
    import asyncio

    from sqlalchemy import select

    from app.core.database import AsyncSessionLocal
    from app.db.models import AdminUser
    from tests.test_voice_admin_p06 import _seed_admin_users

    async def _has_admins():
        async with AsyncSessionLocal() as db:
            return (await db.execute(select(AdminUser).limit(1))).scalar_one_or_none() is not None

    if not asyncio.run(_has_admins()):
        _seed_admin_users()

    rel_tok = client.post(
        "/api/v1/admin/login",
        json={"username": "rel_1", "password": "AdminPass123!"},
    ).json()["token"]
    op_tok = client.post(
        "/api/v1/admin/login",
        json={"username": "op_1", "password": "AdminPass123!"},
    ).json()["token"]

    # 1. Metrics & Audit endpoints
    met = client.get("/api/v1/admin/metrics", headers={"Authorization": f"Bearer {rel_tok}"})
    assert met.status_code == 200
    assert "budget" in met.json()

    aud = client.get("/api/v1/admin/audit", headers={"Authorization": f"Bearer {rel_tok}"})
    assert aud.status_code == 200

    # 2. Allowlisted config update: operator forbidden (403), unknown field rejected (422), release-admin allowed
    forbid = client.post(
        "/api/v1/admin/config/releases",
        headers={"Authorization": f"Bearer {op_tok}"},
        json={"rag_top_k": 6, "reason": "test"},
    )
    assert forbid.status_code == 403

    bad_field = client.post(
        "/api/v1/admin/config/releases",
        headers={"Authorization": f"Bearer {rel_tok}"},
        json={"arbitrary_crawl_url": "https://evil.test", "reason": "test"},
    )
    assert bad_field.status_code == 422

    ok_cfg = client.post(
        "/api/v1/admin/config/releases",
        headers={"Authorization": f"Bearer {rel_tok}"},
        json={"rag_top_k": 6, "reason": "pilot_tuning"},
    )
    assert ok_cfg.status_code == 200
    assert ok_cfg.json()["config"]["rag_top_k"] == 6

    # 3. Admin logout revokes JTI -> subsequent use fails with 401
    out = client.post("/api/v1/admin/logout", headers={"Authorization": f"Bearer {rel_tok}"})
    assert out.status_code == 200
    reused = client.get("/api/v1/admin/metrics", headers={"Authorization": f"Bearer {rel_tok}"})
    assert reused.status_code == 401
