"""
Public anonymous scoped session routes (HB §10):
  POST   /api/v1/session
  DELETE /api/v1/session
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.security import generate_opaque_session_token
from app.db.models import PublicSession

router = APIRouter(prefix="/api/v1", tags=["session"])


class SessionCreateResponse(BaseModel):
    session_token: str
    expires_at: datetime
    ttl_seconds: int


@router.post("/session", response_model=SessionCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_public_session(
    db: Annotated[AsyncSession, Depends(get_db)],
) -> SessionCreateResponse:
    """Issue a new opaque anonymous scoped session token with TTL (no bank login)."""
    token = generate_opaque_session_token()
    expires_at = datetime.now(tz=UTC) + timedelta(seconds=settings.SESSION_TTL_SECONDS)
    row = PublicSession(session_token=token, language="en", expires_at=expires_at)
    db.add(row)
    await db.flush()
    return SessionCreateResponse(
        session_token=token,
        expires_at=expires_at,
        ttl_seconds=settings.SESSION_TTL_SECONDS,
    )


@router.delete("/session", status_code=status.HTTP_204_NO_CONTENT)
async def delete_public_session(
    db: Annotated[AsyncSession, Depends(get_db)],
    x_dhruva_session: Annotated[str | None, Header(alias="X-Dhruva-Session")] = None,
) -> None:
    """Clear only the caller's authenticated current anonymous session."""
    if not x_dhruva_session:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-Dhruva-Session token.",
        )
    existing = (
        await db.execute(
            select(PublicSession).where(PublicSession.session_token == x_dhruva_session)
        )
    ).scalar_one_or_none()
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found.",
        )
    await db.execute(delete(PublicSession).where(PublicSession.id == existing.id))
    await db.flush()
