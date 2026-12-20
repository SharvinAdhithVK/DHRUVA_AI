"""Pydantic v2 schemas for DHRUVA AI chat, citations, and sessions."""

from datetime import datetime

from pydantic import BaseModel, Field


class CitationOut(BaseModel):
    doc_id: str
    title: str
    source: str
    snippet: str
    score: float
    chunk_index: int = 0


class ChatTextRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4096)
    session_id: int | None = Field(
        None,
        description="Existing session to append to. Omit to auto-create.",
    )
    language: str | None = Field(None, max_length=32)


class ChatMessageOut(BaseModel):
    id: int
    session_id: int
    role: str
    content: str
    language: str | None = None
    transcription: str | None = None
    citations: list[CitationOut] = Field(default_factory=list)
    created_at: datetime


class ChatTextResponse(BaseModel):
    response: str
    language: str = "en"
    citations: list[CitationOut] = Field(default_factory=list)
    cache_hit: bool = False
    latency_ms: float = 0.0
    session_id: int
    messages: list[ChatMessageOut]


class ChatAudioResponse(BaseModel):
    response: str
    transcription: str
    language: str = "en"
    citations: list[CitationOut] = Field(default_factory=list)
    cache_hit: bool = False
    latency_ms: float = 0.0
    session_id: int
    messages: list[ChatMessageOut]


class ChatSessionOut(BaseModel):
    id: int
    title: str
    created_at: datetime
    updated_at: datetime
    message_count: int = 0

    model_config = {"from_attributes": True}


class CreateSessionRequest(BaseModel):
    title: str = Field("New Chat", max_length=255)


class RenameSessionRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
