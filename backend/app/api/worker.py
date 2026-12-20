"""
Authenticated outbound local inference worker API (Alternative B).
All worker endpoints require X-Worker-Key matching WORKER_API_KEY (separate from
public session tokens and admin RBAC JWTs). Never exposes local AI services publicly.
"""

import hmac
import json
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.db.models import WorkerJob, WorkerNode
from app.services.worker_queue import (
    ephemeral_audio_store,
    expire_stale_leases,
    get_worker_cluster_status,
)

router = APIRouter(prefix="/api/v1/worker", tags=["worker"])


def _require_worker_auth(
    x_worker_key: Annotated[str | None, Header(alias="X-Worker-Key")] = None,
) -> str:
    if not settings.WORKER_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Worker authentication is not configured.",
        )
    if not x_worker_key or not hmac.compare_digest(x_worker_key, settings.WORKER_API_KEY):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid worker credentials.",
        )
    return "authenticated-worker"


class WorkerRegisterRequest(BaseModel):
    worker_id: str = Field(..., min_length=2, max_length=128)
    hostname: str = Field(..., min_length=1, max_length=255)
    capabilities: list[str] = Field(default_factory=list)


class WorkerHeartbeatRequest(BaseModel):
    worker_id: str = Field(..., min_length=2, max_length=128)


class WorkerClaimRequest(BaseModel):
    worker_id: str = Field(..., min_length=2, max_length=128)


class WorkerSubmitRequest(BaseModel):
    worker_id: str = Field(..., min_length=2, max_length=128)
    result: dict


class WorkerFailRequest(BaseModel):
    worker_id: str = Field(..., min_length=2, max_length=128)
    error_detail: str = Field(..., min_length=1, max_length=1000)


@router.post("/register")
async def register_worker(
    payload: WorkerRegisterRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[str, Depends(_require_worker_auth)],
) -> dict:
    now = datetime.now(tz=UTC)
    node = (
        await db.execute(select(WorkerNode).where(WorkerNode.worker_id == payload.worker_id))
    ).scalar_one_or_none()
    caps_json = json.dumps(payload.capabilities)
    if node is None:
        node = WorkerNode(
            worker_id=payload.worker_id,
            hostname=payload.hostname,
            capabilities_json=caps_json,
            status="online",
            last_heartbeat_at=now,
            registered_at=now,
        )
        db.add(node)
    else:
        node.hostname = payload.hostname
        node.capabilities_json = caps_json
        node.status = "online"
        node.last_heartbeat_at = now
    await db.flush()
    return {
        "worker_id": node.worker_id,
        "status": node.status,
        "lease_seconds": settings.WORKER_JOB_LEASE_SECONDS,
        "heartbeat_ttl_seconds": settings.WORKER_HEARTBEAT_TTL_SECONDS,
    }


@router.post("/heartbeat")
async def worker_heartbeat(
    payload: WorkerHeartbeatRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[str, Depends(_require_worker_auth)],
) -> dict:
    now = datetime.now(tz=UTC)
    node = (
        await db.execute(select(WorkerNode).where(WorkerNode.worker_id == payload.worker_id))
    ).scalar_one_or_none()
    if node is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker not registered.")
    node.status = "online"
    node.last_heartbeat_at = now
    await db.flush()
    return {"worker_id": node.worker_id, "status": "online", "timestamp": now.isoformat()}


@router.get("/status")
async def worker_status(
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[str, Depends(_require_worker_auth)],
) -> dict:
    return await get_worker_cluster_status(db)


@router.post("/jobs/claim")
async def claim_job(
    payload: WorkerClaimRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[str, Depends(_require_worker_auth)],
) -> dict:
    node = (
        await db.execute(select(WorkerNode).where(WorkerNode.worker_id == payload.worker_id))
    ).scalar_one_or_none()
    if node is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker not registered.")

    now = datetime.now(tz=UTC)
    node.status = "online"
    node.last_heartbeat_at = now

    await expire_stale_leases(db)

    stmt = (
        select(WorkerJob)
        .where(WorkerJob.status == "pending")
        .order_by(WorkerJob.created_at.asc())
        .limit(1)
    )
    job = (await db.execute(stmt)).scalar_one_or_none()
    if job is None:
        return {"job": None}

    job.status = "leased"
    job.claimed_by = payload.worker_id
    job.attempt_count += 1
    job.lease_expires_at = now + timedelta(seconds=settings.WORKER_JOB_LEASE_SECONDS)
    await db.flush()

    return {
        "job": {
            "job_id": job.job_id,
            "job_type": job.job_type,
            "release_id": job.release_id,
            "payload": json.loads(job.payload_json),
            "attempt": job.attempt_count,
            "lease_expires_at": job.lease_expires_at.isoformat(),
        }
    }


@router.get("/jobs/{job_id}/audio")
async def fetch_ephemeral_audio(
    job_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[str, Depends(_require_worker_auth)],
) -> Response:
    job = (
        await db.execute(select(WorkerJob).where(WorkerJob.job_id == job_id))
    ).scalar_one_or_none()
    if job is None or job.status != "leased":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active leased job not found.")

    item = ephemeral_audio_store.pop(job_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ephemeral audio unavailable or expired.")
    raw_bytes, mime_type = item
    return Response(content=raw_bytes, media_type=mime_type)


@router.post("/jobs/{job_id}/submit")
async def submit_job_result(
    job_id: str,
    payload: WorkerSubmitRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[str, Depends(_require_worker_auth)],
) -> dict:
    job = (
        await db.execute(select(WorkerJob).where(WorkerJob.job_id == job_id))
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    if job.status != "leased":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Duplicate or invalid submission: job status is '{job.status}'.",
        )
    if job.claimed_by != payload.worker_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Job is leased by another worker.",
        )

    job.status = "completed"
    job.result_json = json.dumps(payload.result)
    job.lease_expires_at = None
    job.completed_at = datetime.now(tz=UTC)
    await db.flush()
    return {"job_id": job.job_id, "status": "completed"}


@router.post("/jobs/{job_id}/fail")
async def fail_job(
    job_id: str,
    payload: WorkerFailRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[str, Depends(_require_worker_auth)],
) -> dict:
    job = (
        await db.execute(select(WorkerJob).where(WorkerJob.job_id == job_id))
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    if job.status != "leased" or job.claimed_by != payload.worker_id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Job not leased by this worker.")

    if job.attempt_count < job.max_attempts:
        job.status = "pending"
        job.claimed_by = None
        job.lease_expires_at = None
        job.error_detail = payload.error_detail
    else:
        job.status = "failed"
        job.lease_expires_at = None
        job.completed_at = datetime.now(tz=UTC)
        job.error_detail = payload.error_detail
    await db.flush()
    return {"job_id": job.job_id, "status": job.status}
