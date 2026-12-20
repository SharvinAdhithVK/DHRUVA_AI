"""
Protected DHRUVA AI chat & session routes:
  POST   /api/v1/chat/text
  POST   /api/v1/chat/audio
  GET    /api/v1/chat/sessions
  POST   /api/v1/chat/sessions
  GET    /api/v1/chat/sessions/{session_id}
  PATCH  /api/v1/chat/sessions/{session_id}
  DELETE /api/v1/chat/sessions/{session_id}
"""

import json
import logging
import os
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.dependencies import get_current_user
from app.models.user import ChatMessage, ChatSession, QueryMetric, User
from app.schemas.chat import (
    ChatAudioResponse,
    ChatMessageOut,
    ChatSessionOut,
    ChatTextRequest,
    ChatTextResponse,
    CitationOut,
    CreateSessionRequest,
    RenameSessionRequest,
)
from app.services.dhruva_pipeline import dhruva_pipeline

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/chat", tags=["chat"])

_AUDIO_TMP = Path(settings.AUDIO_TMP_DIR)
_AUDIO_TMP.mkdir(parents=True, exist_ok=True)


def _to_message_out(msg: ChatMessage) -> ChatMessageOut:
    citations: list[CitationOut] = []
    if msg.citations_json:
        try:
            raw = json.loads(msg.citations_json)
            citations = [CitationOut(**c) for c in raw]
        except Exception:
            citations = []
    return ChatMessageOut(
        id=msg.id,
        session_id=msg.session_id,
        role=msg.role,
        content=msg.content,
        language=msg.language,
        transcription=msg.transcription,
        citations=citations,
        created_at=msg.created_at,
    )


async def _get_or_create_session(
    session_id: int | None,
    user: User,
    db: AsyncSession,
    first_message: str = "",
) -> ChatSession:
    if session_id is not None:
        result = await db.execute(
            select(ChatSession).where(
                ChatSession.id == session_id,
                ChatSession.user_id == user.id,
            )
        )
        session = result.scalar_one_or_none()
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Chat session not found.",
            )
        return session

    title = (first_message[:60] + "…") if len(first_message) > 60 else first_message or "New Chat"
    session = ChatSession(user_id=user.id, title=title)
    db.add(session)
    await db.flush()
    await db.refresh(session)
    return session


async def _get_recent_history(db: AsyncSession, session_id: int) -> list[dict]:
    res = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at.desc())
        .limit(10)
    )
    msgs = list(res.scalars().all())
    msgs.reverse()
    return [
        {"role": "user" if m.role == "user" else "assistant", "content": m.content}
        for m in msgs
        if m.content
    ]


@router.post("/text", response_model=ChatTextResponse, summary="Text RAG chat")
async def chat_text(
    payload: ChatTextRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ChatTextResponse:
    session = await _get_or_create_session(payload.session_id, user, db, payload.text)
    history = await _get_recent_history(db, session.id)

    user_msg = ChatMessage(
        session_id=session.id,
        role="user",
        content=payload.text,
        language=payload.language,
    )
    db.add(user_msg)
    await db.flush()
    await db.refresh(user_msg)

    result = await dhruva_pipeline.answer_text(
        query=payload.text,
        history=history,
        language=payload.language,
    )
    citations = [CitationOut(**c) for c in result.get("citations", [])]

    assistant_msg = ChatMessage(
        session_id=session.id,
        role="assistant",
        content=result["response"],
        language=result["language"],
        citations_json=json.dumps([c.model_dump() for c in citations]),
    )
    db.add(assistant_msg)
    db.add(
        QueryMetric(
            user_id=user.id,
            modality="text",
            language=result["language"],
            citation_count=len(citations),
            cache_hit=bool(result.get("cache_hit", False)),
            latency_ms=float(result.get("latency_ms", 0.0)),
        )
    )
    await db.flush()
    await db.refresh(assistant_msg)

    return ChatTextResponse(
        response=result["response"],
        language=result["language"],
        citations=citations,
        cache_hit=bool(result.get("cache_hit", False)),
        latency_ms=float(result.get("latency_ms", 0.0)),
        session_id=session.id,
        messages=[_to_message_out(user_msg), _to_message_out(assistant_msg)],
    )


@router.post("/audio", response_model=ChatAudioResponse, summary="Audio upload -> Whisper ASR -> Hybrid RAG")
async def chat_audio(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    file: UploadFile = File(...),
    session_id: int | None = Form(None),
    language: str | None = Form(None),
) -> ChatAudioResponse:
    ext = Path(file.filename or "audio.webm").suffix or ".webm"
    tmp_path = _AUDIO_TMP / f"{uuid.uuid4().hex}{ext}"
    raw = await file.read()
    tmp_path.write_bytes(raw)

    try:
        session = await _get_or_create_session(session_id, user, db, "Voice query")
        history = await _get_recent_history(db, session.id)
        result = await dhruva_pipeline.transcribe_and_answer(
            str(tmp_path),
            history=history,
            language=language,
        )
    finally:
        if tmp_path.exists():
            os.remove(tmp_path)

    transcription = result.get("transcription", "")
    user_msg = ChatMessage(
        session_id=session.id,
        role="user",
        content=transcription or "[Unintelligible audio]",
        language=result.get("language", "en"),
        transcription=transcription,
    )
    db.add(user_msg)
    await db.flush()
    await db.refresh(user_msg)

    citations = [CitationOut(**c) for c in result.get("citations", [])]
    assistant_msg = ChatMessage(
        session_id=session.id,
        role="assistant",
        content=result["response"],
        language=result.get("language", "en"),
        citations_json=json.dumps([c.model_dump() for c in citations]),
    )
    db.add(assistant_msg)
    db.add(
        QueryMetric(
            user_id=user.id,
            modality="audio",
            language=result.get("language", "en"),
            citation_count=len(citations),
            cache_hit=bool(result.get("cache_hit", False)),
            latency_ms=float(result.get("latency_ms", 0.0)),
        )
    )
    await db.flush()
    await db.refresh(assistant_msg)

    return ChatAudioResponse(
        response=result["response"],
        transcription=transcription,
        language=result.get("language", "en"),
        citations=citations,
        cache_hit=bool(result.get("cache_hit", False)),
        latency_ms=float(result.get("latency_ms", 0.0)),
        session_id=session.id,
        messages=[_to_message_out(user_msg), _to_message_out(assistant_msg)],
    )


@router.get("/sessions", response_model=list[ChatSessionOut], summary="List user sessions")
async def list_sessions(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[ChatSessionOut]:
    stmt = (
        select(
            ChatSession,
            func.count(ChatMessage.id).label("message_count"),
        )
        .outerjoin(ChatMessage, ChatMessage.session_id == ChatSession.id)
        .where(ChatSession.user_id == user.id)
        .group_by(ChatSession.id)
        .order_by(ChatSession.updated_at.desc())
    )
    rows = (await db.execute(stmt)).all()
    return [
        ChatSessionOut(
            id=s.id,
            title=s.title,
            created_at=s.created_at,
            updated_at=s.updated_at,
            message_count=cnt,
        )
        for s, cnt in rows
    ]


@router.post("/sessions", response_model=ChatSessionOut, status_code=status.HTTP_201_CREATED)
async def create_session(
    payload: CreateSessionRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ChatSessionOut:
    session = ChatSession(user_id=user.id, title=payload.title)
    db.add(session)
    await db.flush()
    await db.refresh(session)
    return ChatSessionOut(
        id=session.id,
        title=session.title,
        created_at=session.created_at,
        updated_at=session.updated_at,
        message_count=0,
    )


@router.get("/sessions/{session_id}", response_model=list[ChatMessageOut])
async def get_session_messages(
    session_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[ChatMessageOut]:
    session = await _get_or_create_session(session_id, user, db)
    res = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session.id)
        .order_by(ChatMessage.created_at.asc())
    )
    return [_to_message_out(m) for m in res.scalars().all()]


@router.patch("/sessions/{session_id}", response_model=ChatSessionOut)
async def rename_session(
    session_id: int,
    payload: RenameSessionRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ChatSessionOut:
    session = await _get_or_create_session(session_id, user, db)
    session.title = payload.title
    await db.flush()
    await db.refresh(session)
    cnt_res = await db.execute(
        select(func.count(ChatMessage.id)).where(ChatMessage.session_id == session.id)
    )
    return ChatSessionOut(
        id=session.id,
        title=session.title,
        created_at=session.created_at,
        updated_at=session.updated_at,
        message_count=int(cnt_res.scalar() or 0),
    )


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(
    session_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    session = await _get_or_create_session(session_id, user, db)
    await db.delete(session)
    await db.flush()
