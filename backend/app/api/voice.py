"""
Voice transcription endpoint (HB §10, §11, P09):
  POST /api/v1/voice/transcribe
- Bounded upload size (MAX_AUDIO_BYTES ~2 MB) and decoded duration (<=30 s)
- MIME validation, safe FFmpeg/ASR timeout, UUID temp path cleaned in finally
- Returns editable original-language transcript; no automatic answer or raw audio retention
"""

import asyncio
import json
import os
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.db.models import ActiveRelease, PublicSession
from app.policy.guard import evaluate_input_policy
from app.services.asr_service import asr_service, resolve_ffmpeg
from app.services.worker_queue import enqueue_and_wait, ephemeral_audio_store, is_any_worker_online

router = APIRouter(prefix="/api/v1/voice", tags=["voice"])

_ALLOWED_MIME = frozenset(
    {"audio/webm", "audio/wav", "audio/x-wav", "audio/mpeg", "audio/mp3", "audio/ogg", "audio/mp4"}
)
_ASR_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="dhruva-asr")
MAX_AUDIO_DURATION_SEC = 30.0
ASR_TIMEOUT_SEC = 25.0


class TranscribeResponse(BaseModel):
    transcript: str
    language: str
    editable: bool = True
    warning: str = "Review transcript before submitting; never speak PINs, OTPs, or passwords."


def _probe_duration_seconds(audio_path: str) -> float | None:
    """Safely probe decoded audio duration via ffprobe/ffmpeg if available."""
    try:
        ffmpeg_bin = resolve_ffmpeg()
        ffprobe_bin = str(Path(ffmpeg_bin).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe"))
        if not Path(ffprobe_bin).is_file():
            ffprobe_bin = "ffprobe"
        proc = subprocess.run(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                audio_path,
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode != 0:
            return None
        return float(proc.stdout.strip())
    except Exception:
        return None


@router.post("/transcribe", response_model=TranscribeResponse)
async def transcribe_voice(
    db: Annotated[AsyncSession, Depends(get_db)],
    file: UploadFile = File(...),
    language: str | None = Form(None),
    x_dhruva_session: Annotated[str | None, Header(alias="X-Dhruva-Session")] = None,
) -> TranscribeResponse:
    if not x_dhruva_session:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing X-Dhruva-Session token.")
    sess = (
        await db.execute(select(PublicSession).where(PublicSession.session_token == x_dhruva_session))
    ).scalar_one_or_none()
    if sess is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid session.")

    ctype = (file.content_type or "").split(";")[0].strip().lower()
    if ctype and ctype not in _ALLOWED_MIME:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported audio type: {ctype}",
        )

    raw = await file.read()
    if not raw or len(raw) > settings.MAX_AUDIO_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Audio must be between 1 byte and {settings.MAX_AUDIO_BYTES} bytes.",
        )

    if settings.MODEL_PROVIDER == "remote_worker":
        if not await is_any_worker_online(db):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Voice inference worker is currently offline.",
            )
        active = (await db.execute(select(ActiveRelease).limit(1))).scalar_one_or_none()
        rel_id = active.release_id if active else "none"
        # Store raw audio bytes ONLY in ephemeral RAM (never persisted to DB or disk)
        import secrets

        # Enqueue job via worker_queue; we pre-generate a job or store by job_id
        from app.db.models import WorkerJob

        job_id = f"wjob_{secrets.token_urlsafe(12)}"
        ephemeral_audio_store.put(job_id, raw, ctype or "audio/webm", ttl_seconds=60)
        try:
            job = WorkerJob(
                job_id=job_id,
                job_type="voice_transcribe",
                release_id=rel_id,
                status="pending",
                payload_json=json.dumps(
                    {"mime_type": ctype or "audio/webm", "language": language, "byte_len": len(raw)}
                ),
                max_attempts=settings.WORKER_MAX_RETRIES,
            )
            db.add(job)
            await db.commit()

            from datetime import UTC, datetime, timedelta

            from app.core.database import AsyncSessionLocal
            from app.services.worker_queue import expire_stale_leases

            deadline = datetime.now(tz=UTC) + timedelta(seconds=settings.WORKER_JOB_TIMEOUT_SECONDS)
            done_job = None
            while datetime.now(tz=UTC) < deadline:
                await asyncio.sleep(0.15)
                async with AsyncSessionLocal() as poll_db:
                    await expire_stale_leases(poll_db)
                    await poll_db.commit()
                    row = (
                        await poll_db.execute(select(WorkerJob).where(WorkerJob.job_id == job_id))
                    ).scalar_one_or_none()
                    if row is not None and row.status in ("completed", "failed", "expired"):
                        done_job = row
                        break

            if done_job is None or done_job.status != "completed" or not done_job.result_json:
                raise HTTPException(
                    status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                    detail="Voice transcription worker timed out. Please type your question.",
                )
            asr_out = json.loads(done_job.result_json)
        finally:
            ephemeral_audio_store.delete(job_id)

        pol = evaluate_input_policy(asr_out["text"])
        if not pol.allowed and pol.status == "blocked":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=pol.reason)
        return TranscribeResponse(transcript=asr_out["text"], language=asr_out["language"])

    _EXT_MAP = {
        "audio/ogg": ".ogg",
        "audio/mp4": ".mp4",
        "audio/wav": ".wav",
        "audio/x-wav": ".wav",
        "audio/mpeg": ".mp3",
        "audio/mp3": ".mp3",
        "audio/webm": ".webm",
    }
    ext = _EXT_MAP.get(ctype, ".webm")
    tmp_dir = Path(settings.AUDIO_TMP_DIR)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = tmp_dir / f"{uuid.uuid4().hex}{ext}"
    tmp_path.write_bytes(raw)

    try:
        if settings.MODEL_PROVIDER == "mock":
            if raw.startswith(b"CORRUPT_AUDIO"):
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Malformed audio file.")
            asr_out = {"text": "TEST synthetic voice transcript", "language": language or "en"}
        else:
            dur = _probe_duration_seconds(str(tmp_path))
            if dur is not None and dur > MAX_AUDIO_DURATION_SEC:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=f"Audio duration ({dur:.1f}s) exceeds {MAX_AUDIO_DURATION_SEC:.0f}s cap.",
                )
            loop = asyncio.get_running_loop()
            try:
                asr_out = await asyncio.wait_for(
                    loop.run_in_executor(
                        _ASR_POOL, lambda: asr_service.transcribe_file(str(tmp_path), language=language)
                    ),
                    timeout=ASR_TIMEOUT_SEC,
                )
            except TimeoutError as exc:
                raise HTTPException(
                    status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                    detail="Voice transcription timed out. Please type your question.",
                ) from exc
            except Exception as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Malformed or unreadable audio file.",
                ) from exc
    finally:
        if tmp_path.exists():
            os.remove(tmp_path)

    pol = evaluate_input_policy(asr_out["text"])
    if not pol.allowed and pol.status == "blocked":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=pol.reason)

    return TranscribeResponse(
        transcript=asr_out["text"],
        language=asr_out["language"],
    )
