"""Pydantic v2 schemas for knowledge ingestion and analytics."""

from datetime import datetime

from pydantic import BaseModel, Field


class IngestTextRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    content: str = Field(..., min_length=1)
    source_path: str = Field("manual_upload", max_length=512)
    doc_type: str = Field("text", max_length=32)


class KnowledgeDocumentOut(BaseModel):
    id: int
    doc_id: str
    title: str
    source_path: str
    doc_type: str
    chunk_count: int
    created_at: datetime

    model_config = {"from_attributes": True}


class KnowledgeStatsOut(BaseModel):
    document_count: int
    total_chunks: int
    collection_name: str
    sparse_index_size: int


class AnalyticsSummaryOut(BaseModel):
    total_sessions: int
    total_messages: int
    total_queries: int
    audio_queries: int
    text_queries: int
    avg_latency_ms: float
    cache_hit_rate: float
    avg_citations_per_query: float
    language_distribution: dict[str, int]
    recent_queries: list[dict] | None = None
