"""
Knowledge ingestion service for DHRUVA AI.
Supports text, markdown, and PDF files, with SHA-256 deduplication and SQL metadata tracking.
"""

import hashlib
import io
import uuid

from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import KnowledgeDocument
from app.services.rag.chunker import chunk_text
from app.services.rag.hybrid_retriever import HybridRetriever


def extract_text_from_bytes(filename: str, raw: bytes) -> tuple[str, str]:
    """Return (extracted_text, doc_type) from uploaded file bytes."""
    lower = filename.lower()
    if lower.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(raw))
        pages = [(p.extract_text() or "").strip() for p in reader.pages]
        return "\n\n".join(p for p in pages if p), "pdf"
    if lower.endswith(".md"):
        return raw.decode("utf-8", errors="ignore"), "markdown"
    return raw.decode("utf-8", errors="ignore"), "text"


async def ingest_document(
    db: AsyncSession,
    retriever: HybridRetriever,
    title: str,
    content: str,
    source_path: str = "manual_upload",
    doc_type: str = "text",
) -> KnowledgeDocument:
    """Chunk, embed, index into HybridRetriever, and record KnowledgeDocument in DB."""
    content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
    existing = await db.execute(
        select(KnowledgeDocument).where(KnowledgeDocument.content_hash == content_hash)
    )
    found = existing.scalar_one_or_none()
    if found is not None:
        return found

    doc_id = f"doc_{uuid.uuid4().hex[:12]}"
    chunks = chunk_text(content)
    if not chunks:
        raise ValueError("Document contains no indexable text.")

    chunk_ids = [f"{doc_id}_c{i}" for i in range(len(chunks))]
    metadatas = [
        {
            "doc_id": doc_id,
            "title": title,
            "source_path": source_path,
            "doc_type": doc_type,
            "chunk_index": i,
        }
        for i in range(len(chunks))
    ]
    retriever.add_chunks(ids=chunk_ids, texts=chunks, metadatas=metadatas)

    doc = KnowledgeDocument(
        doc_id=doc_id,
        title=title,
        source_path=source_path,
        doc_type=doc_type,
        chunk_count=len(chunks),
        content_hash=content_hash,
    )
    db.add(doc)
    await db.flush()
    await db.refresh(doc)
    return doc
