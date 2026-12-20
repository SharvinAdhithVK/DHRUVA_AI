"""
Consistent backup and isolated restore of DB state, release manifests, and index artifacts (HB §07, §12).
Never includes customer conversations or raw audio.
"""

import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    ActiveRelease,
    BankingFact,
    DocumentChunk,
    DocumentVersion,
    Release,
    ReleaseMember,
    Revocation,
)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


async def export_consistent_backup(
    db: AsyncSession,
    backup_dir: str | Path,
) -> Path:
    """Export DB knowledge/release tables and release index artifacts with SHA-256 manifest."""
    out = Path(backup_dir)
    out.mkdir(parents=True, exist_ok=True)

    docs = [
        {
            "source_id": d.source_id,
            "canonical_url": d.canonical_url,
            "title": d.title,
            "content_hash": d.content_hash,
            "parser_version": d.parser_version,
            "last_checked_at": d.last_checked_at.isoformat(),
            "is_synthetic_test": d.is_synthetic_test,
        }
        for d in (await db.execute(select(DocumentVersion))).scalars().all()
    ]
    chunks = [
        {
            "chunk_id": c.chunk_id,
            "source_id": c.source_id,
            "section_or_page": c.section_or_page,
            "chunk_index": c.chunk_index,
            "text": c.text,
            "chunker_version": c.chunker_version,
        }
        for c in (await db.execute(select(DocumentChunk))).scalars().all()
    ]
    facts = [
        {
            "evidence_id": f.evidence_id,
            "source_id": f.source_id,
            "product_variant": f.product_variant,
            "field_name": f.field_name,
            "normalized_value": f.normalized_value,
            "unit": f.unit,
            "periodicity": f.periodicity,
            "exact_excerpt": f.exact_excerpt,
            "review_verdict": f.review_verdict,
        }
        for f in (await db.execute(select(BankingFact))).scalars().all()
    ]
    releases = [
        {
            "release_id": r.release_id,
            "manifest_hash": r.manifest_hash,
            "embedding_model": r.embedding_model,
            "embedding_dim": r.embedding_dim,
            "rerank_model": r.rerank_model,
            "chunker_version": r.chunker_version,
            "index_dir": r.index_dir,
            "state": r.state,
            "is_synthetic_test": r.is_synthetic_test,
        }
        for r in (await db.execute(select(Release))).scalars().all()
    ]
    members = [
        {"release_id": m.release_id, "source_id": m.source_id}
        for m in (await db.execute(select(ReleaseMember))).scalars().all()
    ]
    active = [
        {"release_id": a.release_id, "generation": a.generation}
        for a in (await db.execute(select(ActiveRelease))).scalars().all()
    ]
    revocations = [
        {"target_type": rv.target_type, "target_id": rv.target_id, "reason": rv.reason}
        for rv in (await db.execute(select(Revocation))).scalars().all()
    ]

    db_dump_path = out / "db_snapshot.json"
    db_dump_path.write_text(
        json.dumps(
            {
                "exported_at": datetime.now(tz=UTC).isoformat(),
                "document_version": docs,
                "chunk": chunks,
                "banking_fact": facts,
                "release": releases,
                "release_members": members,
                "active_release": active,
                "revocation": revocations,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    artifacts_dir = out / "releases"
    artifacts_dir.mkdir(exist_ok=True)
    for r in releases:
        src_dir = Path(r["index_dir"]) if r["index_dir"] else None
        if src_dir and src_dir.is_dir():
            shutil.copytree(src_dir, artifacts_dir / r["release_id"], dirs_exist_ok=True)

    checksums: dict[str, str] = {}
    for file_path in sorted(out.rglob("*")):
        if file_path.is_file() and file_path.name != "checksums.json":
            rel_key = file_path.relative_to(out).as_posix()
            checksums[rel_key] = _sha256_file(file_path)

    (out / "checksums.json").write_text(json.dumps(checksums, indent=2), encoding="utf-8")
    return out


def verify_and_restore_backup(
    backup_dir: str | Path,
    restore_root: str | Path,
) -> dict:
    """Verify SHA-256 checksums of *backup_dir* and restore artifacts into isolated *restore_root*."""
    bdir = Path(backup_dir)
    checksums = json.loads((bdir / "checksums.json").read_text(encoding="utf-8"))
    for rel_key, expected in checksums.items():
        fpath = bdir / rel_key
        if not fpath.is_file():
            raise FileNotFoundError(f"Missing backup file: {rel_key}")
        actual = _sha256_file(fpath)
        if actual != expected:
            raise ValueError(f"Checksum mismatch for {rel_key}: {actual} != {expected}")

    dest = Path(restore_root)
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(bdir / "db_snapshot.json", dest / "db_snapshot.json")
    if (bdir / "releases").is_dir():
        shutil.copytree(bdir / "releases", dest / "releases", dirs_exist_ok=True)

    snapshot = json.loads((dest / "db_snapshot.json").read_text(encoding="utf-8"))
    return {
        "verified_files": len(checksums),
        "releases_restored": len(snapshot.get("release", [])),
        "active_release": snapshot.get("active_release", []),
    }
