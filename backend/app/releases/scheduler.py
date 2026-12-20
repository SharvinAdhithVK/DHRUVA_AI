"""
Idempotent Refresh Job Scheduler (12-hour schedule, one active job per scope, bounded retries).
Designed for Celery/Redis Beat or standalone async worker execution (HB §07).
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import RefreshJob

REFRESH_INTERVAL_HOURS = 12
MAX_JOB_ATTEMPTS = 3


async def enqueue_refresh_job(
    db: AsyncSession,
    scope_version: str,
    actor: str,
    idempotency_key: str,
) -> RefreshJob:
    """
    Create a refresh job if idempotency_key is new and no active job is running for *scope_version*.
    """
    existing_idem = (
        await db.execute(
            select(RefreshJob).where(RefreshJob.idempotency_key == idempotency_key)
        )
    ).scalar_one_or_none()
    if existing_idem is not None:
        return existing_idem

    active = (
        await db.execute(
            select(RefreshJob).where(
                RefreshJob.scope_version == scope_version,
                RefreshJob.state.in_(["queued", "running"]),
            )
        )
    ).scalar_one_or_none()
    if active is not None:
        raise RuntimeError(f"A refresh job ({active.job_id}) is already active for {scope_version}.")

    job = RefreshJob(
        job_id=f"job_{uuid.uuid4().hex[:10]}",
        idempotency_key=idempotency_key,
        actor=actor,
        scope_version=scope_version,
        state="queued",
        attempts=0,
    )
    db.add(job)
    await db.flush()
    return job


async def is_scheduled_refresh_due(
    db: AsyncSession,
    scope_version: str,
    now: datetime | None = None,
) -> bool:
    """Return True if 12 hours have elapsed since the last full successful refresh."""
    current = now or datetime.now(tz=UTC)
    stmt = (
        select(RefreshJob)
        .where(
            RefreshJob.scope_version == scope_version,
            RefreshJob.last_full_success_at.is_not(None),
        )
        .order_by(RefreshJob.last_full_success_at.desc())
        .limit(1)
    )
    last_job = (await db.execute(stmt)).scalar_one_or_none()
    if last_job is None or last_job.last_full_success_at is None:
        return True
    last_ts = last_job.last_full_success_at
    if last_ts.tzinfo is None:
        last_ts = last_ts.replace(tzinfo=UTC)
    return (current - last_ts) >= timedelta(hours=REFRESH_INTERVAL_HOURS)
