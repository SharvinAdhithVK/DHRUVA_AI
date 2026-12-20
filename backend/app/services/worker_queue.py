"""
Alternative B durable job queue & ephemeral audio store.
- WorkerNode & WorkerJob state lives in PostgreSQL/SQLite (durable across restarts).
- Raw microphone recordings NEVER enter persistent DB or disk; they live only in
  an in-memory TTL map and are popped on worker fetch or job completion/cleanup.
"""

import asyncio
import json
import secrets
import threading
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.db.models import WorkerJob, WorkerNode


class EphemeralAudioStore:
    """Thread-safe in-memory buffer for transient voice transcription payloads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: dict[str, tuple[bytes, str, datetime]] = {}

    def put(self, job_id: str, data: bytes, mime_type: str, ttl_seconds: int = 60) -> None:
        expires = datetime.now(tz=UTC) + timedelta(seconds=ttl_seconds)
        with self._lock:
            self._prune_locked()
            self._items[job_id] = (data, mime_type, expires)

    def pop(self, job_id: str) -> tuple[bytes, str] | None:
        with self._lock:
            self._prune_locked()
            item = self._items.pop(job_id, None)
            if item is None:
                return None
            return item[0], item[1]

    def delete(self, job_id: str) -> None:
        with self._lock:
            self._items.pop(job_id, None)

    def _prune_locked(self) -> None:
        now = datetime.now(tz=UTC)
        expired = [k for k, (_, _, exp) in self._items.items() if exp < now]
        for k in expired:
            self._items.pop(k, None)


ephemeral_audio_store = EphemeralAudioStore()


def _ensure_utc(dt_val: datetime) -> datetime:
    return dt_val if dt_val.tzinfo else dt_val.replace(tzinfo=UTC)


async def is_any_worker_online(db: AsyncSession) -> bool:
    """Return True if at least one worker sent a heartbeat within WORKER_HEARTBEAT_TTL_SECONDS."""
    cutoff = datetime.now(tz=UTC) - timedelta(seconds=settings.WORKER_HEARTBEAT_TTL_SECONDS)
    nodes = list((await db.execute(select(WorkerNode))).scalars().all())
    for n in nodes:
        if n.status == "online" and _ensure_utc(n.last_heartbeat_at) >= cutoff:
            return True
    return False


async def get_worker_cluster_status(db: AsyncSession) -> dict:
    """Return sanitized online/offline status of registered inference workers."""
    now = datetime.now(tz=UTC)
    cutoff = now - timedelta(seconds=settings.WORKER_HEARTBEAT_TTL_SECONDS)
    nodes = list((await db.execute(select(WorkerNode))).scalars().all())
    items = []
    online_count = 0
    for n in nodes:
        hb = _ensure_utc(n.last_heartbeat_at)
        effective_online = n.status == "online" and hb >= cutoff
        if effective_online:
            online_count += 1
        items.append(
            {
                "worker_id": n.worker_id,
                "hostname": n.hostname,
                "status": "online" if effective_online else "offline",
                "capabilities": json.loads(n.capabilities_json or "[]"),
                "last_heartbeat_at": hb.isoformat(),
            }
        )
    return {
        "online_workers": online_count,
        "total_workers": len(items),
        "ttl_seconds": settings.WORKER_HEARTBEAT_TTL_SECONDS,
        "workers": items,
    }


async def expire_stale_leases(db: AsyncSession) -> int:
    """Re-queue expired leases within max_attempts or mark stale pending/leased jobs expired."""
    now = datetime.now(tz=UTC)
    pending_cutoff = now - timedelta(seconds=settings.WORKER_JOB_LEASE_SECONDS)
    leased = list(
        (await db.execute(select(WorkerJob).where(WorkerJob.status == "leased"))).scalars().all()
    )
    changed = 0
    for job in leased:
        if job.lease_expires_at is not None and _ensure_utc(job.lease_expires_at) < now:
            if job.attempt_count < job.max_attempts:
                job.status = "pending"
                job.claimed_by = None
                job.lease_expires_at = None
                job.error_detail = "lease_expired_requeued"
            else:
                job.status = "expired"
                job.lease_expires_at = None
                job.completed_at = now
                job.error_detail = "lease_expired_max_attempts"
            changed += 1

    stale_pending = list(
        (await db.execute(select(WorkerJob).where(WorkerJob.status == "pending"))).scalars().all()
    )
    for job in stale_pending:
        if _ensure_utc(job.created_at) < pending_cutoff:
            job.status = "expired"
            job.completed_at = now
            job.error_detail = "pending_expired"
            changed += 1

    if changed:
        await db.flush()
    return changed


async def cancel_worker_job(db: AsyncSession, job_id: str) -> WorkerJob | None:
    """Cancel a pending or leased job; returns the updated job or None."""
    job = (await db.execute(select(WorkerJob).where(WorkerJob.job_id == job_id))).scalar_one_or_none()
    if job is None:
        return None
    if job.status in ("pending", "leased"):
        job.status = "expired"
        job.lease_expires_at = None
        job.completed_at = datetime.now(tz=UTC)
        job.error_detail = "cancelled_by_user"
        await db.flush()
    return job


async def enqueue_and_wait(
    db: AsyncSession,
    job_type: str,
    release_id: str,
    payload: dict,
    timeout_seconds: int | None = None,
) -> WorkerJob:
    """Create a durable WorkerJob, commit so workers can claim it, and poll for result."""
    job_id = f"wjob_{secrets.token_urlsafe(12)}"
    job = WorkerJob(
        job_id=job_id,
        job_type=job_type,
        release_id=release_id,
        status="pending",
        payload_json=json.dumps(payload),
        max_attempts=settings.WORKER_MAX_RETRIES,
    )
    db.add(job)
    await db.commit()

    deadline = datetime.now(tz=UTC) + timedelta(
        seconds=timeout_seconds or settings.WORKER_JOB_TIMEOUT_SECONDS
    )
    while datetime.now(tz=UTC) < deadline:
        await asyncio.sleep(0.15)
        async with AsyncSessionLocal() as poll_db:
            await expire_stale_leases(poll_db)
            await poll_db.commit()
            row = (
                await poll_db.execute(select(WorkerJob).where(WorkerJob.job_id == job_id))
            ).scalar_one_or_none()
            if row is not None and row.status in ("completed", "failed", "expired"):
                return row

    async with AsyncSessionLocal() as final_db:
        row = (
            await final_db.execute(select(WorkerJob).where(WorkerJob.job_id == job_id))
        ).scalar_one_or_none()
        if row is not None and row.status in ("pending", "leased"):
            row.status = "expired"
            row.error_detail = "caller_timeout"
            row.completed_at = datetime.now(tz=UTC)
            await final_db.commit()
            return row
        return row or job
