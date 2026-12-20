"""
Analytics summary endpoint for DHRUVA AI dashboard.
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.dependencies import get_current_user
from app.models.user import ChatMessage, ChatSession, QueryMetric, User
from app.schemas.knowledge import AnalyticsSummaryOut

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


@router.get("/summary", response_model=AnalyticsSummaryOut)
async def analytics_summary(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AnalyticsSummaryOut:
    total_sessions = int(
        (await db.execute(select(func.count(ChatSession.id)).where(ChatSession.user_id == user.id))).scalar() or 0
    )
    total_messages = int(
        (
            await db.execute(
                select(func.count(ChatMessage.id))
                .join(ChatSession, ChatMessage.session_id == ChatSession.id)
                .where(ChatSession.user_id == user.id)
            )
        ).scalar()
        or 0
    )

    metrics = list(
        (
            await db.execute(
                select(QueryMetric)
                .where(QueryMetric.user_id == user.id)
                .order_by(QueryMetric.created_at.desc())
            )
        )
        .scalars()
        .all()
    )

    total_queries = len(metrics)
    audio_queries = sum(1 for m in metrics if m.modality == "audio")
    text_queries = sum(1 for m in metrics if m.modality == "text")
    avg_latency = round(sum(m.latency_ms for m in metrics) / total_queries, 2) if total_queries else 0.0
    cache_hits = sum(1 for m in metrics if m.cache_hit)
    cache_hit_rate = round(cache_hits / total_queries, 4) if total_queries else 0.0
    avg_citations = round(sum(m.citation_count for m in metrics) / total_queries, 2) if total_queries else 0.0

    lang_dist: dict[str, int] = {}
    for m in metrics:
        lang_dist[m.language] = lang_dist.get(m.language, 0) + 1

    return AnalyticsSummaryOut(
        total_sessions=total_sessions,
        total_messages=total_messages,
        total_queries=total_queries,
        audio_queries=audio_queries,
        text_queries=text_queries,
        avg_latency_ms=avg_latency,
        cache_hit_rate=cache_hit_rate,
        avg_citations_per_query=avg_citations,
        language_distribution=lang_dist,
    )
