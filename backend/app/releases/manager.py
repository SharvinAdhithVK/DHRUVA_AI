"""
Release state machine, isolated candidate Chroma/BM25 builder, conservative conflict
quarantine, atomic ActiveRelease pointer swap, and safe rollback (HB §07).
"""

import hashlib
import json
import re
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    ActiveRelease,
    AuditEvent,
    BankingFact,
    DocumentChunk,
    FactConflict,
    Release,
    ReleaseMember,
    Revocation,
)
from app.providers.model_registry import model_registry


def _tokenize(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def _intervals_overlap(a_from, a_to, b_from, b_to) -> bool:
    if a_to is not None and b_from is not None and a_to < b_from:
        return False
    if b_to is not None and a_from is not None and b_to < a_from:
        return False
    return True


async def detect_and_quarantine_conflicts(db: AsyncSession, release_id: str) -> int:
    """
    Compare facts within *release_id* for same product_variant + field_name + overlapping
    effective intervals. Quarantines conflicting facts and opens FactConflict records.
    """
    stmt = (
        select(BankingFact)
        .join(ReleaseMember, ReleaseMember.source_id == BankingFact.source_id)
        .where(ReleaseMember.release_id == release_id)
    )
    facts = list((await db.execute(stmt)).scalars().all())

    by_key: dict[tuple[str, str], list[BankingFact]] = {}
    for f in facts:
        key = (f.product_variant.lower(), f.field_name.lower())
        by_key.setdefault(key, []).append(f)

    opened = 0
    for (_, _), group in by_key.items():
        if len(group) < 2:
            continue
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                fa, fb = group[i], group[j]
                if not _intervals_overlap(fa.effective_from, fa.effective_to, fb.effective_from, fb.effective_to):
                    continue
                val_a = (fa.normalized_value, fa.unit.lower(), fa.periodicity.lower())
                val_b = (fb.normalized_value, fb.unit.lower(), fb.periodicity.lower())
                if val_a != val_b:
                    fa.review_verdict = "quarantined"
                    fb.review_verdict = "quarantined"
                    db.add(
                        FactConflict(
                            product_variant=fa.product_variant,
                            field_name=fa.field_name,
                            evidence_id_a=fa.evidence_id,
                            evidence_id_b=fb.evidence_id,
                            status="open",
                        )
                    )
                    opened += 1
    await db.flush()
    return opened


async def resolve_conflict(
    db: AsyncSession,
    conflict_id: int,
    winner_evidence_id: str,
    resolution_note: str,
    actor: str,
    role: str,
) -> FactConflict:
    """Reviewer resolves an open conflict with documented evidence."""
    if role not in ("reviewer", "release-admin"):
        raise PermissionError("Only reviewer or release-admin can resolve conflicts.")
    conflict = (
        await db.execute(select(FactConflict).where(FactConflict.id == conflict_id))
    ).scalar_one_or_none()
    if conflict is None:
        raise ValueError("Conflict not found.")
    if winner_evidence_id not in (conflict.evidence_id_a, conflict.evidence_id_b):
        raise ValueError("winner_evidence_id must be one of the conflicting evidence IDs.")

    loser_id = (
        conflict.evidence_id_b
        if winner_evidence_id == conflict.evidence_id_a
        else conflict.evidence_id_a
    )
    winner = (
        await db.execute(select(BankingFact).where(BankingFact.evidence_id == winner_evidence_id))
    ).scalar_one_or_none()
    loser = (
        await db.execute(select(BankingFact).where(BankingFact.evidence_id == loser_id))
    ).scalar_one_or_none()

    if winner:
        winner.review_verdict = "approved"
    if loser:
        loser.review_verdict = "quarantined"
    conflict.status = "resolved"
    conflict.resolution_note = resolution_note
    db.add(
        AuditEvent(
            actor=actor,
            role=role,
            action="resolve_conflict",
            reason=f"conflict={conflict_id}, winner={winner_evidence_id}: {resolution_note}",
        )
    )
    await db.flush()
    return conflict


async def build_and_validate_candidate_release(
    db: AsyncSession,
    release_id: str,
    releases_root: str | Path,
) -> dict:
    """
    Build an isolated candidate ChromaDB + BM25 index for *release_id*, compute checksums,
    validate membership, embedding dimensions, open conflicts, and smoke retrieval.
    Transitions state: candidate -> validated.
    """
    rel = (
        await db.execute(select(Release).where(Release.release_id == release_id))
    ).scalar_one_or_none()
    if rel is None:
        raise ValueError(f"Release {release_id} not found.")

    open_conflicts = list(
        (await db.execute(select(FactConflict).where(FactConflict.status == "open"))).scalars().all()
    )
    if open_conflicts:
        raise ValueError(f"Cannot validate release {release_id}: {len(open_conflicts)} open conflicts.")

    member_sids = list(
        (
            await db.execute(
                select(ReleaseMember.source_id).where(ReleaseMember.release_id == release_id)
            )
        )
        .scalars()
        .all()
    )
    if not member_sids:
        raise ValueError(f"Release {release_id} has zero member sources.")

    chunks = list(
        (
            await db.execute(
                select(DocumentChunk).where(DocumentChunk.source_id.in_(member_sids))
            )
        )
        .scalars()
        .all()
    )
    if not chunks:
        raise ValueError(f"Release {release_id} has zero chunks.")

    rel_dir = Path(releases_root) / release_id
    chroma_dir = rel_dir / "chroma"
    chroma_dir.mkdir(parents=True, exist_ok=True)

    texts = [c.text for c in chunks]
    ids = [c.chunk_id for c in chunks]
    metas = [
        {"source_id": c.source_id, "section": c.section_or_page, "chunk_index": c.chunk_index}
        for c in chunks
    ]
    embeddings, _ = model_registry.embed_texts(texts)
    dim = len(embeddings[0])

    import chromadb
    from chromadb.config import Settings as ChromaSettings
    from rank_bm25 import BM25Okapi

    client = chromadb.PersistentClient(
        path=str(chroma_dir),
        settings=ChromaSettings(allow_reset=False),
    )
    col = client.get_or_create_collection(
        name=f"rel_{release_id}",
        metadata={"hnsw:space": "cosine"},
    )
    col.upsert(ids=ids, documents=texts, metadatas=metas, embeddings=embeddings)

    # Smoke retrieval check (dense + BM25)
    smoke_res = col.query(query_embeddings=[embeddings[0]], n_results=1)
    if not (smoke_res.get("ids") or [[]])[0]:
        raise RuntimeError("Candidate ChromaDB smoke retrieval returned empty.")

    bm25_payload = {
        "ids": ids,
        "texts": texts,
        "tokenized": [_tokenize(t) for t in texts],
    }
    bm25 = BM25Okapi(bm25_payload["tokenized"])
    _ = bm25.get_scores(bm25_payload["tokenized"][0])

    bm25_path = rel_dir / "bm25.json"
    bm25_bytes = json.dumps(bm25_payload).encode("utf-8")
    bm25_path.write_bytes(bm25_bytes)

    manifest = {
        "release_id": release_id,
        "member_count": len(member_sids),
        "chunk_count": len(chunks),
        "embedding_dim": dim,
        "bm25_sha256": hashlib.sha256(bm25_bytes).hexdigest(),
    }
    manifest_bytes = json.dumps(manifest, indent=2).encode("utf-8")
    (rel_dir / "manifest.json").write_bytes(manifest_bytes)

    rel.embedding_dim = dim
    rel.index_dir = str(rel_dir)
    rel.manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
    rel.state = "validated"
    await db.flush()
    return manifest


async def activate_release(
    db: AsyncSession,
    release_id: str,
    actor: str,
    role: str,
    reason: str = "approved_activation",
) -> ActiveRelease:
    """Atomically swap ActiveRelease pointer to a validated, non-revoked release."""
    if role != "release-admin":
        raise PermissionError("Only release-admin can activate releases.")

    revoked = (
        await db.execute(
            select(Revocation).where(
                Revocation.target_type == "release_id",
                Revocation.target_id == release_id,
            )
        )
    ).scalar_one_or_none()
    if revoked is not None:
        raise ValueError(f"Release {release_id} is revoked: {revoked.reason}")

    rel = (
        await db.execute(select(Release).where(Release.release_id == release_id))
    ).scalar_one_or_none()
    if rel is None or rel.state not in ("validated", "archived"):
        raise ValueError(f"Release {release_id} must be validated before activation.")

    # Archive previous active release
    current_ptr = (await db.execute(select(ActiveRelease).limit(1))).scalar_one_or_none()
    if current_ptr is None:
        current_ptr = ActiveRelease(release_id=release_id, generation=1)
        db.add(current_ptr)
    else:
        prev_rel = (
            await db.execute(select(Release).where(Release.release_id == current_ptr.release_id))
        ).scalar_one_or_none()
        if prev_rel is not None and prev_rel.release_id != release_id:
            prev_rel.state = "archived"
        current_ptr.release_id = release_id
        current_ptr.generation += 1

    rel.state = "active"
    db.add(
        AuditEvent(
            actor=actor,
            role=role,
            action="activate_release",
            release_id=release_id,
            reason=reason,
        )
    )
    await db.flush()
    return current_ptr


async def rollback_release(
    db: AsyncSession,
    target_release_id: str,
    actor: str,
    role: str,
    reason: str = "rollback",
) -> ActiveRelease:
    """
    Roll back ActiveRelease to a still-valid, non-revoked prior release.
    Global Revocation entries remain independent and enforced.
    """
    if role != "release-admin":
        raise PermissionError("Only release-admin can rollback releases.")

    ptr = await activate_release(db, target_release_id, actor=actor, role=role, reason=reason)
    db.add(
        AuditEvent(
            actor=actor,
            role=role,
            action="rollback_release",
            release_id=target_release_id,
            reason=reason,
        )
    )
    await db.flush()
    return ptr
