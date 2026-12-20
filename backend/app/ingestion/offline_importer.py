"""
Controlled offline HTML/PDF and URL-manifest importer for Plane 2 (HB §06–07).
Used when live sitemaps/pages are gated by WAF (e.g. Cloudflare 403) and authorized
offline exports are placed under data/sources/offline/ with a manifest.json or
au_bank_urls.txt mapping. Never bypasses WAF or mixes synthetic TEST fixtures.
"""

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import BankingFact, DocumentChunk, DocumentVersion, Release, ReleaseMember, UrlInventory
from app.ingestion.artifact_store import ArtifactStore, LocalArtifactStore
from app.ingestion.chunker import chunk_sections
from app.ingestion.extractor import extract_html, extract_pdf
from app.ingestion.scope import ScopeConfig, ScopeViolationError, validate_url_against_scope


@dataclass
class OfflineImportSummary:
    release_id: str
    manifest_entries: int
    authorized: int
    indexed: int
    unchanged: int
    duplicate: int
    excluded: int
    failed: int
    chunk_count: int


async def import_offline_corpus(
    db: AsyncSession,
    scope: ScopeConfig,
    offline_dir: str | Path,
    manifest_path: str | Path | None = None,
    artifact_store: ArtifactStore | None = None,
    pilot_limit: int | None = None,
) -> OfflineImportSummary:
    """
    Import authorized offline HTML/PDF files from *offline_dir*.
    *manifest_path* (JSON list of {"url": ..., "file": ..., "effective_from": ...})
    maps each local file to its canonical AU Bank URL so scope & citations remain exact.
    """
    off_path = Path(offline_dir)
    if not off_path.is_dir():
        raise FileNotFoundError(f"Offline corpus directory not found: {off_path}")

    m_path = Path(manifest_path) if manifest_path else off_path / "manifest.json"
    if not m_path.is_file():
        raise FileNotFoundError(
            f"Offline manifest not found: {m_path}. Provide manifest.json mapping file -> canonical URL."
        )

    entries = json.loads(m_path.read_text(encoding="utf-8"))
    if pilot_limit is not None and pilot_limit > 0:
        entries = entries[:pilot_limit]

    store = artifact_store or LocalArtifactStore()
    now = datetime.now(tz=UTC)
    seen_hashes: dict[str, str] = {}
    release_source_ids: list[str] = []
    authorized = indexed = unchanged = duplicate = excluded = failed = chunk_count = 0

    for entry in entries:
        raw_url = str(entry.get("url", "")).strip()
        rel_file = str(entry.get("file", "")).strip()
        try:
            canon_url = validate_url_against_scope(raw_url, scope, check_dns=False)
        except ScopeViolationError:
            excluded += 1
            continue

        authorized += 1
        local_file = (off_path / rel_file).resolve()
        if not str(local_file).startswith(str(off_path.resolve())) or not local_file.is_file():
            failed += 1
            continue

        raw_bytes = local_file.read_bytes()
        if len(raw_bytes) > scope.max_document_bytes:
            failed += 1
            continue

        content_hash = hashlib.sha256(raw_bytes).hexdigest()
        if content_hash in seen_hashes:
            duplicate += 1
            release_source_ids.append(seen_hashes[content_hash])
            continue

        existing = (
            await db.execute(
                select(DocumentVersion).where(
                    DocumentVersion.canonical_url == canon_url,
                    DocumentVersion.content_hash == content_hash,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            existing.last_checked_at = now
            seen_hashes[content_hash] = existing.source_id
            release_source_ids.append(existing.source_id)
            unchanged += 1
            continue

        try:
            if local_file.suffix.lower() == ".pdf":
                doc = extract_pdf(raw_bytes, title_fallback=local_file.stem)
            else:
                doc = extract_html(raw_bytes)
        except Exception:
            failed += 1
            continue

        source_id = f"src_{uuid.uuid4().hex[:16]}"
        artifact_uri = store.save(source_id, local_file.suffix or ".html", raw_bytes)
        eff_from = (
            datetime.fromisoformat(entry["effective_from"])
            if entry.get("effective_from")
            else None
        )
        eff_to = (
            datetime.fromisoformat(entry["effective_to"])
            if entry.get("effective_to")
            else None
        )

        inv = (
            await db.execute(select(UrlInventory).where(UrlInventory.canonical_url == canon_url))
        ).scalar_one_or_none()
        if inv is None:
            inv = UrlInventory(scope_version=scope.scope_version, canonical_url=canon_url, is_approved=True)
            db.add(inv)
        inv.last_status = 200
        inv.last_successful_check = now

        db.add(
            DocumentVersion(
                source_id=source_id,
                canonical_url=canon_url,
                title=doc.title,
                content_hash=content_hash,
                raw_artifact_uri=artifact_uri,
                effective_from=eff_from,
                effective_to=eff_to,
                last_checked_at=now,
                is_synthetic_test=False,
            )
        )

        chunks = chunk_sections(source_id, content_hash, doc.sections)
        for ch in chunks:
            db.add(
                DocumentChunk(
                    chunk_id=ch.chunk_id,
                    source_id=source_id,
                    section_or_page=ch.section_or_page[:255],
                    chunk_index=ch.chunk_index,
                    text=ch.text,
                )
            )
            db.add(
                BankingFact(
                    evidence_id=f"ev_{ch.chunk_id}",
                    source_id=source_id,
                    product_variant=doc.title[:120],
                    field_name=ch.section_or_page[:64],
                    normalized_value="",
                    unit="",
                    periodicity="",
                    exact_excerpt=ch.text[:500],
                    effective_from=eff_from,
                    effective_to=eff_to,
                    review_verdict="approved",
                )
            )
            chunk_count += 1

        seen_hashes[content_hash] = source_id
        release_source_ids.append(source_id)
        indexed += 1

    release_id = f"rel_au_{now.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    manifest_hash = hashlib.sha256(",".join(sorted(set(release_source_ids))).encode()).hexdigest()
    db.add(
        Release(
            release_id=release_id,
            manifest_hash=manifest_hash,
            embedding_model="BAAI/bge-m3",
            rerank_model="BAAI/bge-reranker-v2-m3",
            state="candidate",
            is_synthetic_test=False,
        )
    )
    await db.flush()
    for sid in dict.fromkeys(release_source_ids):
        db.add(ReleaseMember(release_id=release_id, source_id=sid))
    await db.flush()

    return OfflineImportSummary(
        release_id=release_id,
        manifest_entries=len(entries),
        authorized=authorized,
        indexed=indexed,
        unchanged=unchanged,
        duplicate=duplicate,
        excluded=excluded,
        failed=failed,
        chunk_count=chunk_count,
    )
