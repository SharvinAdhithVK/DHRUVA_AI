"""
Knowledge base ingestion & management routes:
  POST   /api/v1/knowledge/text
  POST   /api/v1/knowledge/upload
  GET    /api/v1/knowledge/documents
  DELETE /api/v1/knowledge/documents/{doc_id}
  GET    /api/v1/knowledge/stats
"""

from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.dependencies import get_current_user
from app.models.user import KnowledgeDocument, User
from app.schemas.knowledge import IngestTextRequest, KnowledgeDocumentOut, KnowledgeStatsOut
from app.services.dhruva_pipeline import dhruva_pipeline
from app.services.ingestion_service import extract_text_from_bytes, ingest_document

router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])


@router.post("/text", response_model=KnowledgeDocumentOut, status_code=status.HTTP_201_CREATED)
async def ingest_text(
    payload: IngestTextRequest,
    _: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> KnowledgeDocumentOut:
    try:
        doc = await ingest_document(
            db=db,
            retriever=dhruva_pipeline.retriever,
            title=payload.title,
            content=payload.content,
            source_path=payload.source_path,
            doc_type=payload.doc_type,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return KnowledgeDocumentOut.model_validate(doc)


@router.post("/upload", response_model=KnowledgeDocumentOut, status_code=status.HTTP_201_CREATED)
async def upload_document(
    _: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    file: UploadFile = File(...),
) -> KnowledgeDocumentOut:
    filename = file.filename or "document.txt"
    raw = await file.read()
    text, doc_type = extract_text_from_bytes(filename, raw)
    if not text.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file has no readable text.")
    doc = await ingest_document(
        db=db,
        retriever=dhruva_pipeline.retriever,
        title=filename,
        content=text,
        source_path=filename,
        doc_type=doc_type,
    )
    return KnowledgeDocumentOut.model_validate(doc)


@router.get("/documents", response_model=list[KnowledgeDocumentOut])
async def list_documents(
    _: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[KnowledgeDocumentOut]:
    res = await db.execute(select(KnowledgeDocument).order_by(KnowledgeDocument.created_at.desc()))
    return [KnowledgeDocumentOut.model_validate(d) for d in res.scalars().all()]


@router.delete("/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    doc_id: str,
    _: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    res = await db.execute(select(KnowledgeDocument).where(KnowledgeDocument.doc_id == doc_id))
    doc = res.scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    dhruva_pipeline.retriever.delete_by_doc_id(doc_id)
    await db.delete(doc)
    await db.flush()


@router.get("/stats", response_model=KnowledgeStatsOut)
async def knowledge_stats(
    _: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> KnowledgeStatsOut:
    res = await db.execute(select(KnowledgeDocument))
    docs = list(res.scalars().all())
    st = dhruva_pipeline.retriever.stats()
    return KnowledgeStatsOut(
        document_count=len(docs),
        total_chunks=st["total_chunks"],
        collection_name=st["collection_name"],
        sparse_index_size=st["sparse_index_size"],
    )
