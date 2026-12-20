"""
Public Widget Config & Feedback endpoints (HB §10):
  GET  /api/v1/widget/config
  POST /api/v1/feedback
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.db.models import GapAggregate, PublicSession

router = APIRouter(prefix="/api/v1", tags=["widget"])


class WidgetConfigOut(BaseModel):
    app_name: str
    prototype_label: str
    version: str
    supported_languages: list[str]
    modes: list[str]
    max_input_chars: int
    max_audio_bytes: int


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: Literal["helpful", "not_helpful"]
    reason_code: Literal[
        "accurate_cited",
        "missing_info",
        "wrong_variant",
        "unclear_language",
        "other",
    ]
    language: Literal["en", "hi", "hinglish"] = "en"
    release_id: str | None = Field(None, max_length=64)


class FeedbackResponse(BaseModel):
    status: Literal["recorded"] = "recorded"


@router.get("/widget/config", response_model=WidgetConfigOut)
async def get_widget_config() -> WidgetConfigOut:
    """Return public safe branding, placement, and capability configuration."""
    return WidgetConfigOut(
        app_name=settings.APP_NAME,
        prototype_label="DHRUVA AI – hackathon prototype",
        version=settings.APP_VERSION,
        supported_languages=["en", "hi", "hinglish"],
        modes=["search", "chat", "voice"],
        max_input_chars=settings.MAX_INPUT_CHARS,
        max_audio_bytes=settings.MAX_AUDIO_BYTES,
    )


@router.post("/feedback", response_model=FeedbackResponse, status_code=status.HTTP_201_CREATED)
async def submit_feedback(
    payload: FeedbackRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    x_dhruva_session: Annotated[str | None, Header(alias="X-Dhruva-Session")] = None,
) -> FeedbackResponse:
    """Record structured rating and reason code only (no free-form sensitive text)."""
    if not x_dhruva_session:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing X-Dhruva-Session token.")
    sess = (
        await db.execute(select(PublicSession).where(PublicSession.session_token == x_dhruva_session))
    ).scalar_one_or_none()
    if sess is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid session.")

    from datetime import UTC, datetime

    bucket = datetime.now(tz=UTC).strftime("%Y-%m-%d")
    db.add(
        GapAggregate(
            bucket_date=bucket,
            language=payload.language,
            category=f"feedback:{payload.rating}",
            reason_code=payload.reason_code,
            hit_count=1,
        )
    )
    await db.flush()
    return FeedbackResponse()
