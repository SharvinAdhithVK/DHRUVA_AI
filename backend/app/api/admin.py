"""
Admin RBAC & Control Plane routes (HB §10, §12, P10):
  POST /api/v1/admin/login
  POST /api/v1/admin/logout
  POST /api/v1/admin/refresh
  GET  /api/v1/admin/refresh/{job_id}
  GET  /api/v1/admin/coverage
  GET  /api/v1/admin/metrics
  GET  /api/v1/admin/audit
  GET  /api/v1/admin/conflicts
  POST /api/v1/admin/conflicts/{conflict_id}/resolve
  POST /api/v1/admin/releases/{release_id}/activate
  POST /api/v1/admin/releases/{release_id}/rollback
  POST /api/v1/admin/config/releases
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.budget_ledger import budget_ledger
from app.core.config import settings
from app.core.database import get_db
from app.core.security import (
    create_admin_token,
    decode_admin_token,
    revoke_admin_jti,
    verify_password,
)
from app.db.models import (
    ActiveRelease,
    AdminUser,
    AuditEvent,
    BankingFact,
    DocumentVersion,
    FactConflict,
    GapAggregate,
    RefreshJob,
    UrlInventory,
)
from app.releases.manager import activate_release, resolve_conflict, rollback_release
from app.releases.scheduler import REFRESH_INTERVAL_HOURS, enqueue_refresh_job

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])
_admin_bearer = HTTPBearer(auto_error=True)

_RUNTIME_ALLOWLISTED_CONFIG: dict[str, int | float] = {
    "rag_top_k": settings.RAG_TOP_K,
    "rag_dense_weight": settings.RAG_DENSE_WEIGHT,
    "rag_sparse_weight": settings.RAG_SPARSE_WEIGHT,
    "cache_ttl_seconds": settings.CACHE_TTL_SECONDS,
}


async def require_admin(
    creds: Annotated[HTTPAuthorizationCredentials, Depends(_admin_bearer)],
) -> dict:
    payload = decode_admin_token(creds.credentials)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired admin token.",
        )
    return payload


def _check_role(admin: dict, allowed: tuple[str, ...]) -> None:
    if admin.get("role") not in allowed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient admin role.")


class AdminLoginRequest(BaseModel):
    username: str
    password: str


class RefreshRequest(BaseModel):
    scope_version: str
    idempotency_key: str | None = None


class ResolveConflictRequest(BaseModel):
    winner_evidence_id: str
    resolution_note: str = Field(..., min_length=3)


class ReleaseActionRequest(BaseModel):
    reason: str = Field("admin_action", min_length=3)


class AllowlistedConfigRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rag_top_k: int | None = Field(None, ge=1, le=20)
    rag_dense_weight: float | None = Field(None, ge=0.0, le=1.0)
    rag_sparse_weight: float | None = Field(None, ge=0.0, le=1.0)
    cache_ttl_seconds: int | None = Field(None, ge=60, le=86400)
    reason: str = Field("config_update", min_length=3)


@router.post("/login")
async def admin_login(
    payload: AdminLoginRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    user = (
        await db.execute(select(AdminUser).where(AdminUser.username == payload.username))
    ).scalar_one_or_none()
    if not user or not user.is_active or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid admin credentials.")
    token = create_admin_token(subject=user.username, role=user.role)
    return {"token": token, "role": user.role, "username": user.username}


@router.post("/logout")
async def admin_logout(admin: Annotated[dict, Depends(require_admin)]) -> dict:
    revoke_admin_jti(admin["jti"])
    return {"status": "logged_out"}


@router.post("/refresh", status_code=status.HTTP_202_ACCEPTED)
async def trigger_refresh(
    payload: RefreshRequest,
    admin: Annotated[dict, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _check_role(admin, ("operator", "release-admin"))
    idem = payload.idempotency_key or f"manual_{uuid.uuid4().hex[:12]}"
    try:
        job = await enqueue_refresh_job(db, payload.scope_version, admin["sub"], idem)
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    db.add(
        AuditEvent(
            actor=admin["sub"],
            role=admin["role"],
            action="trigger_refresh",
            reason=f"scope={payload.scope_version}, job={job.job_id}",
        )
    )
    await db.flush()
    return {"job_id": job.job_id, "state": job.state, "scope_version": job.scope_version}


@router.get("/refresh/{job_id}")
async def get_refresh_status(
    job_id: str,
    admin: Annotated[dict, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _check_role(admin, ("viewer", "operator", "reviewer", "release-admin"))
    job = (
        await db.execute(select(RefreshJob).where(RefreshJob.job_id == job_id))
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    return {
        "job_id": job.job_id,
        "state": job.state,
        "scope_version": job.scope_version,
        "attempts": job.attempts,
        "error_code": job.error_code,
    }


@router.get("/coverage")
async def get_coverage(
    admin: Annotated[dict, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    min_gap_count: int = 1,
) -> dict:
    _check_role(admin, ("viewer", "operator", "reviewer", "release-admin"))
    now = datetime.now(tz=UTC)
    stale_cutoff = now - timedelta(hours=24)

    inv_rows = (await db.execute(select(UrlInventory))).scalars().all()
    failed_urls = sum(1 for u in inv_rows if u.exclusion_reason)
    overdue_urls = sum(
        1
        for u in inv_rows
        if u.next_due_at is not None
        and (u.next_due_at if u.next_due_at.tzinfo else u.next_due_at.replace(tzinfo=UTC)) < now
    )
    doc_rows = (await db.execute(select(DocumentVersion))).scalars().all()
    stale_docs = sum(
        1
        for d in doc_rows
        if (d.last_checked_at if d.last_checked_at.tzinfo else d.last_checked_at.replace(tzinfo=UTC)) < stale_cutoff
    )
    open_conflicts = int(
        (await db.execute(select(func.count(FactConflict.id)).where(FactConflict.status == "open"))).scalar() or 0
    )
    active = (await db.execute(select(ActiveRelease).limit(1))).scalar_one_or_none()
    last_job = (
        await db.execute(
            select(RefreshJob)
            .where(RefreshJob.last_full_success_at.is_not(None))
            .order_by(RefreshJob.last_full_success_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    last_success = last_job.last_full_success_at if last_job else None
    next_due = (
        (last_success + timedelta(hours=REFRESH_INTERVAL_HOURS)).isoformat()
        if last_success is not None
        else None
    )

    gaps = [
        {
            "bucket_date": g.bucket_date,
            "language": g.language,
            "category": g.category,
            "reason_code": g.reason_code,
            "hit_count": g.hit_count,
        }
        for g in (await db.execute(select(GapAggregate))).scalars().all()
        if g.hit_count >= max(1, min_gap_count)
    ]
    return {
        "inventory_urls": len(inv_rows),
        "failed_urls": failed_urls,
        "overdue_urls": overdue_urls,
        "document_versions": len(doc_rows),
        "stale_documents": stale_docs,
        "open_conflicts": open_conflicts,
        "active_release": active.release_id if active else None,
        "last_successful_full_refresh": last_success.isoformat() if last_success else None,
        "next_due_at": next_due,
        "knowledge_gaps": gaps,
    }


from app.releases.sync import import_release_bundle
from app.services.worker_queue import get_worker_cluster_status


class ReleaseSyncRequest(BaseModel):
    bundle: dict
    activate: bool = False


@router.post("/releases/sync")
async def sync_release_bundle(
    payload: ReleaseSyncRequest,
    admin: Annotated[dict, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _check_role(admin, ("release-admin",))
    try:
        rel_id = await import_release_bundle(
            db,
            payload.bundle,
            activate=payload.activate,
            actor=admin["sub"],
            role=admin["role"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"release_id": rel_id, "activated": payload.activate}


@router.get("/worker-status")
async def get_admin_worker_status(
    admin: Annotated[dict, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _check_role(admin, ("viewer", "operator", "reviewer", "release-admin"))
    return await get_worker_cluster_status(db)


@router.get("/metrics")
async def get_metrics(
    admin: Annotated[dict, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _check_role(admin, ("viewer", "operator", "reviewer", "release-admin"))
    queue_depth = int(
        (
            await db.execute(
                select(func.count(RefreshJob.id)).where(RefreshJob.state.in_(["queued", "running"]))
            )
        ).scalar()
        or 0
    )
    open_conflicts = int(
        (await db.execute(select(func.count(FactConflict.id)).where(FactConflict.status == "open"))).scalar() or 0
    )
    active = (await db.execute(select(ActiveRelease).limit(1))).scalar_one_or_none()
    alerts = []
    if active is None:
        alerts.append("NO_ACTIVE_RELEASE")
    if open_conflicts > 0:
        alerts.append(f"OPEN_CONFLICTS:{open_conflicts}")
    return {
        "active_release": active.release_id if active else None,
        "queue_depth": queue_depth,
        "open_conflicts": open_conflicts,
        "budget": budget_ledger.status(),
        "config": _RUNTIME_ALLOWLISTED_CONFIG,
        "health_alerts": alerts,
    }


@router.get("/audit")
async def get_audit_log(
    admin: Annotated[dict, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[dict]:
    _check_role(admin, ("viewer", "operator", "reviewer", "release-admin"))
    rows = (await db.execute(select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(50))).scalars().all()
    return [
        {
            "id": a.id,
            "actor": a.actor,
            "role": a.role,
            "action": a.action,
            "release_id": a.release_id,
            "reason": a.reason,
            "created_at": a.created_at.isoformat(),
        }
        for a in rows
    ]


@router.get("/conflicts")
async def list_conflicts(
    admin: Annotated[dict, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[dict]:
    _check_role(admin, ("viewer", "operator", "reviewer", "release-admin"))
    rows = (await db.execute(select(FactConflict).order_by(FactConflict.created_at.desc()))).scalars().all()
    out = []
    for c in rows:
        fa = (await db.execute(select(BankingFact).where(BankingFact.evidence_id == c.evidence_id_a))).scalar_one_or_none()
        fb = (await db.execute(select(BankingFact).where(BankingFact.evidence_id == c.evidence_id_b))).scalar_one_or_none()
        out.append(
            {
                "id": c.id,
                "product_variant": c.product_variant,
                "field_name": c.field_name,
                "evidence_id_a": c.evidence_id_a,
                "evidence_id_b": c.evidence_id_b,
                "fact_a": (
                    {
                        "value": fa.normalized_value,
                        "unit": fa.unit,
                        "periodicity": fa.periodicity,
                        "excerpt": fa.exact_excerpt,
                    }
                    if fa
                    else None
                ),
                "fact_b": (
                    {
                        "value": fb.normalized_value,
                        "unit": fb.unit,
                        "periodicity": fb.periodicity,
                        "excerpt": fb.exact_excerpt,
                    }
                    if fb
                    else None
                ),
                "status": c.status,
                "resolution_note": c.resolution_note,
            }
        )
    return out


@router.post("/conflicts/{conflict_id}/resolve")
async def admin_resolve_conflict(
    conflict_id: int,
    payload: ResolveConflictRequest,
    admin: Annotated[dict, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _check_role(admin, ("reviewer", "release-admin"))
    try:
        c = await resolve_conflict(
            db,
            conflict_id=conflict_id,
            winner_evidence_id=payload.winner_evidence_id,
            resolution_note=payload.resolution_note,
            actor=admin["sub"],
            role=admin["role"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"id": c.id, "status": c.status}


@router.post("/releases/{release_id}/activate")
async def admin_activate_release(
    release_id: str,
    payload: ReleaseActionRequest,
    admin: Annotated[dict, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _check_role(admin, ("release-admin",))
    try:
        ptr = await activate_release(
            db, release_id=release_id, actor=admin["sub"], role=admin["role"], reason=payload.reason
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"active_release": ptr.release_id, "generation": ptr.generation}


@router.post("/releases/{release_id}/rollback")
async def admin_rollback_release(
    release_id: str,
    payload: ReleaseActionRequest,
    admin: Annotated[dict, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _check_role(admin, ("release-admin",))
    try:
        ptr = await rollback_release(
            db, target_release_id=release_id, actor=admin["sub"], role=admin["role"], reason=payload.reason
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"active_release": ptr.release_id, "generation": ptr.generation}


@router.post("/config/releases")
async def update_allowlisted_config(
    payload: AllowlistedConfigRequest,
    admin: Annotated[dict, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _check_role(admin, ("release-admin",))
    for k in ("rag_top_k", "rag_dense_weight", "rag_sparse_weight", "cache_ttl_seconds"):
        val = getattr(payload, k)
        if val is not None:
            _RUNTIME_ALLOWLISTED_CONFIG[k] = val
    db.add(
        AuditEvent(
            actor=admin["sub"],
            role=admin["role"],
            action="update_config",
            reason=payload.reason,
        )
    )
    await db.flush()
    return {"status": "updated", "config": _RUNTIME_ALLOWLISTED_CONFIG}
