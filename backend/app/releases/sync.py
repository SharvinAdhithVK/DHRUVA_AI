"""
Authoritative release metadata export/import synchronization between the local
ingestion/worker DB and the hosted Render PostgreSQL DB (Alternative B).
Syncs Release, DocumentVersion, DocumentChunk, BankingFact, ReleaseMember, and
Revocation state without transferring heavy ChromaDB/BM25/ML files to Render.
"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import (
    BankingFact,
    DocumentChunk,
    DocumentVersion,
    Release,
    ReleaseMember,
    Revocation,
)
from app.releases.manager import activate_release


def _dt_to_iso(val: datetime | None) -> str | None:
    if val is None:
        return None
    if val.tzinfo is None:
        val = val.replace(tzinfo=UTC)
    return val.isoformat()


def _iso_to_dt(val: str | None) -> datetime | None:
    if not val:
        return None
    dt_val = datetime.fromisoformat(val)
    return dt_val if dt_val.tzinfo else dt_val.replace(tzinfo=UTC)


async def export_release_bundle(db: AsyncSession, release_id: str) -> dict:
    """Export all authoritative metadata for *release_id* as a JSON-serializable bundle."""
    rel = (
        await db.execute(select(Release).where(Release.release_id == release_id))
    ).scalar_one_or_none()
    if rel is None:
        raise ValueError(f"Release '{release_id}' not found.")

    member_sids = list(
        (
            await db.execute(
                select(ReleaseMember.source_id).where(ReleaseMember.release_id == release_id)
            )
        )
        .scalars()
        .all()
    )
    docs = (
        list(
            (
                await db.execute(
                    select(DocumentVersion).where(DocumentVersion.source_id.in_(member_sids))
                )
            )
            .scalars()
            .all()
        )
        if member_sids
        else []
    )
    chunks = (
        list(
            (
                await db.execute(
                    select(DocumentChunk).where(DocumentChunk.source_id.in_(member_sids))
                )
            )
            .scalars()
            .all()
        )
        if member_sids
        else []
    )
    facts = (
        list(
            (
                await db.execute(
                    select(BankingFact).where(BankingFact.source_id.in_(member_sids))
                )
            )
            .scalars()
            .all()
        )
        if member_sids
        else []
    )
    revocations = list((await db.execute(select(Revocation))).scalars().all())

    return {
        "schema_version": "dhruva_release_bundle_v1",
        "exported_at": datetime.now(tz=UTC).isoformat(),
        "release": {
            "release_id": rel.release_id,
            "manifest_hash": rel.manifest_hash,
            "embedding_model": rel.embedding_model,
            "rerank_model": rel.rerank_model,
            "embedding_dim": rel.embedding_dim,
            "state": rel.state,
            "is_synthetic_test": rel.is_synthetic_test,
        },
        "documents": [
            {
                "source_id": d.source_id,
                "canonical_url": d.canonical_url,
                "title": d.title,
                "content_hash": d.content_hash,
                "raw_artifact_uri": d.raw_artifact_uri,
                "parser_version": d.parser_version,
                "effective_from": _dt_to_iso(d.effective_from),
                "effective_to": _dt_to_iso(d.effective_to),
                "last_checked_at": _dt_to_iso(d.last_checked_at),
                "is_synthetic_test": d.is_synthetic_test,
            }
            for d in docs
        ],
        "chunks": [
            {
                "chunk_id": c.chunk_id,
                "source_id": c.source_id,
                "section_or_page": c.section_or_page,
                "chunk_index": c.chunk_index,
                "text": c.text,
                "product_tag": c.product_tag,
                "chunker_version": c.chunker_version,
            }
            for c in chunks
        ],
        "facts": [
            {
                "evidence_id": f.evidence_id,
                "source_id": f.source_id,
                "product_variant": f.product_variant,
                "field_name": f.field_name,
                "normalized_value": f.normalized_value,
                "unit": f.unit,
                "periodicity": f.periodicity,
                "exact_excerpt": f.exact_excerpt,
                "effective_from": _dt_to_iso(f.effective_from),
                "effective_to": _dt_to_iso(f.effective_to),
                "review_verdict": f.review_verdict,
            }
            for f in facts
        ],
        "revocations": [
            {
                "target_type": r.target_type,
                "target_id": r.target_id,
                "reason": r.reason,
            }
            for r in revocations
        ],
    }


async def import_release_bundle(
    db: AsyncSession,
    bundle: dict,
    activate: bool = False,
    actor: str = "release_sync",
    role: str = "release-admin",
) -> str:
    """Import a release bundle into the target DB and optionally activate it."""
    if bundle.get("schema_version") != "dhruva_release_bundle_v1":
        raise ValueError("Unsupported release bundle schema_version.")

    rel_data = bundle["release"]
    release_id = rel_data["release_id"]
    if settings.APP_ENV == "demo" and rel_data.get("is_synthetic_test", False):
        raise ValueError("Refusing to import synthetic TEST release into demo environment.")

    for d in bundle.get("documents", []):
        existing_d = (
            await db.execute(select(DocumentVersion).where(DocumentVersion.source_id == d["source_id"]))
        ).scalar_one_or_none()
        if existing_d is None:
            db.add(
                DocumentVersion(
                    source_id=d["source_id"],
                    canonical_url=str(d["canonical_url"])[:1024],
                    title=str(d["title"])[:512],
                    content_hash=str(d["content_hash"])[:64],
                    raw_artifact_uri=str(d.get("raw_artifact_uri", ""))[:1024],
                    parser_version=str(d.get("parser_version", "v1"))[:32],
                    effective_from=_iso_to_dt(d.get("effective_from")),
                    effective_to=_iso_to_dt(d.get("effective_to")),
                    last_checked_at=_iso_to_dt(d.get("last_checked_at")) or datetime.now(tz=UTC),
                    is_synthetic_test=bool(d.get("is_synthetic_test", False)),
                )
            )
    await db.flush()

    for c in bundle.get("chunks", []):
        existing_c = (
            await db.execute(select(DocumentChunk).where(DocumentChunk.chunk_id == c["chunk_id"]))
        ).scalar_one_or_none()
        if existing_c is None:
            ptag = c.get("product_tag")
            db.add(
                DocumentChunk(
                    chunk_id=str(c["chunk_id"])[:128],
                    source_id=str(c["source_id"])[:128],
                    section_or_page=str(c.get("section_or_page", "main"))[:255],
                    chunk_index=int(c.get("chunk_index", 0)),
                    text=c["text"],
                    product_tag=(str(ptag)[:128] if ptag is not None else None),
                    chunker_version=str(c.get("chunker_version", "v1"))[:32],
                )
            )
    await db.flush()

    for f in bundle.get("facts", []):
        existing_f = (
            await db.execute(select(BankingFact).where(BankingFact.evidence_id == f["evidence_id"]))
        ).scalar_one_or_none()
        if existing_f is None:
            db.add(
                BankingFact(
                    evidence_id=str(f["evidence_id"])[:128],
                    source_id=str(f["source_id"])[:128],
                    product_variant=str(f["product_variant"])[:255],
                    field_name=str(f["field_name"])[:128],
                    normalized_value=str(f["normalized_value"])[:255],
                    unit=str(f.get("unit", ""))[:64],
                    periodicity=str(f.get("periodicity", ""))[:64],
                    exact_excerpt=f["exact_excerpt"],
                    effective_from=_iso_to_dt(f.get("effective_from")),
                    effective_to=_iso_to_dt(f.get("effective_to")),
                    review_verdict=str(f.get("review_verdict", "pending"))[:32],
                )
            )
    await db.flush()

    existing_r = (
        await db.execute(select(Release).where(Release.release_id == release_id))
    ).scalar_one_or_none()
    if existing_r is None:
        db.add(
            Release(
                release_id=release_id,
                manifest_hash=rel_data["manifest_hash"],
                embedding_model=rel_data["embedding_model"],
                rerank_model=rel_data["rerank_model"],
                embedding_dim=rel_data.get("embedding_dim"),
                index_dir="",
                state="validated",
                is_synthetic_test=bool(rel_data.get("is_synthetic_test", False)),
            )
        )
        await db.flush()

    for d in bundle.get("documents", []):
        exists_m = (
            await db.execute(
                select(ReleaseMember).where(
                    ReleaseMember.release_id == release_id,
                    ReleaseMember.source_id == d["source_id"],
                )
            )
        ).scalar_one_or_none()
        if exists_m is None:
            db.add(ReleaseMember(release_id=release_id, source_id=d["source_id"]))

    for r in bundle.get("revocations", []):
        exists_rev = (
            await db.execute(
                select(Revocation).where(
                    Revocation.target_type == r["target_type"],
                    Revocation.target_id == r["target_id"],
                )
            )
        ).scalar_one_or_none()
        if exists_rev is None:
            db.add(
                Revocation(
                    target_type=r["target_type"],
                    target_id=r["target_id"],
                    reason=r["reason"],
                )
            )

    await db.flush()
    if activate:
        await activate_release(db, release_id, actor=actor, role=role, reason="sync_import_activate")
    await db.flush()
    return release_id
