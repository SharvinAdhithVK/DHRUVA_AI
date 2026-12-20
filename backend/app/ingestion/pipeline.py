"""
Plane 2 Ingestion Pipeline Orchestrator (HB §06–07).
Coordinates sitemap discovery, bounded crawl, extraction, exact content dedup,
heading/table chunking, DB persistence, candidate release creation, and CSV reporting.
"""

import asyncio
import csv
import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import (
    DocumentChunk,
    DocumentVersion,
    Release,
    ReleaseMember,
    UrlInventory,
)
from app.ingestion.artifact_store import ArtifactStore, LocalArtifactStore
from app.ingestion.chunker import chunk_sections
from app.ingestion.crawler import fetch_with_policy
from app.ingestion.extractor import extract_html, extract_pdf
from app.ingestion.scope import ScopeConfig
from app.ingestion.sitemap import discover_sitemap_urls


@dataclass
class IngestionSummary:
    release_id: str
    discovered: int
    authorized: int
    indexed: int
    unchanged: int
    duplicate: int
    excluded: int
    failed: int
    stale: int


async def run_ingestion_job(
    db: AsyncSession,
    scope: ScopeConfig,
    client: httpx.AsyncClient,
    artifact_store: ArtifactStore | None = None,
    pilot_limit: int | None = None,
    check_dns: bool = True,
    csv_out: str | Path | None = None,
    is_synthetic_test: bool = False,
) -> IngestionSummary:
    """Execute a full or pilot ingestion run strictly within *scope*."""
    if not scope.approved_sitemaps or not scope.allowed_hosts:
        raise ValueError("Scope is not authorized: approved_sitemaps and allowed_hosts must be non-empty.")

    store = artifact_store or LocalArtifactStore()
    now = datetime.now(tz=UTC)

    async def _fetch_smap_bytes(url: str) -> bytes:
        res = await fetch_with_policy(client, url, scope, check_dns=check_dns)
        if res.error or res.status_code != 200:
            raise RuntimeError(res.error or f"status_{res.status_code}")
        return res.body

    approved_urls, excluded_records = await discover_sitemap_urls(
        scope, _fetch_smap_bytes, check_dns=check_dns
    )
    discovered_total = len(approved_urls) + len(excluded_records)

    if pilot_limit is not None and pilot_limit > 0:
        approved_urls = approved_urls[:pilot_limit]

    sem = asyncio.Semaphore(max(1, scope.max_concurrency_per_domain))
    indexed_cnt = 0
    unchanged_cnt = 0
    duplicate_cnt = 0
    failed_cnt = 0
    seen_hashes: dict[str, str] = {}
    release_source_ids: list[str] = []
    csv_rows: list[dict[str, str]] = []

    for ex_url, ex_reason in excluded_records:
        csv_rows.append(
            {"url": ex_url, "status": "excluded", "reason": ex_reason, "source_id": ""}
        )

    async def _process_one(url: str) -> None:
        nonlocal indexed_cnt, unchanged_cnt, duplicate_cnt, failed_cnt
        async with sem:
            if scope.request_delay_seconds > 0:
                await asyncio.sleep(scope.request_delay_seconds)

            inv = (
                await db.execute(select(UrlInventory).where(UrlInventory.canonical_url == url))
            ).scalar_one_or_none()
            prev_etag = inv.etag if inv else None

            outcome = await fetch_with_policy(client, url, scope, etag=prev_etag, check_dns=check_dns)
            if inv is None:
                inv = UrlInventory(
                    scope_version=scope.scope_version,
                    canonical_url=url,
                    is_approved=True,
                )
                db.add(inv)

            inv.last_status = outcome.status_code
            if outcome.status_code == 304:
                inv.last_successful_check = now
                unchanged_cnt += 1
                csv_rows.append({"url": url, "status": "unchanged", "reason": "http_304", "source_id": ""})
                return

            if outcome.error or outcome.status_code != 200:
                failed_cnt += 1
                inv.exclusion_reason = outcome.error or f"http_{outcome.status_code}"
                csv_rows.append({"url": url, "status": "failed", "reason": inv.exclusion_reason, "source_id": ""})
                return

            is_pdf = "pdf" in outcome.content_type.lower() or outcome.final_url.lower().endswith(".pdf")
            try:
                extracted = (
                    extract_pdf(outcome.body, title_fallback=url.rsplit("/", 1)[-1])
                    if is_pdf
                    else extract_html(outcome.body)
                )
            except ValueError as exc:
                failed_cnt += 1
                inv.exclusion_reason = str(exc)
                csv_rows.append({"url": url, "status": "failed", "reason": str(exc), "source_id": ""})
                return

            inv.etag = outcome.etag
            inv.last_successful_check = now
            inv.exclusion_reason = None

            # Exact normalized content deduplication
            if extracted.content_hash in seen_hashes:
                duplicate_cnt += 1
                csv_rows.append(
                    {
                        "url": url,
                        "status": "duplicate",
                        "reason": f"canonical_match:{seen_hashes[extracted.content_hash]}",
                        "source_id": seen_hashes[extracted.content_hash],
                    }
                )
                return

            existing_doc = (
                await db.execute(
                    select(DocumentVersion).where(DocumentVersion.content_hash == extracted.content_hash)
                )
            ).scalar_one_or_none()
            if existing_doc is not None:
                existing_doc.last_checked_at = now
                seen_hashes[extracted.content_hash] = existing_doc.source_id
                release_source_ids.append(existing_doc.source_id)
                unchanged_cnt += 1
                csv_rows.append(
                    {
                        "url": url,
                        "status": "unchanged",
                        "reason": "hash_unchanged",
                        "source_id": existing_doc.source_id,
                    }
                )
                return

            source_id = f"src_{uuid.uuid4().hex[:12]}"
            artifact_uri = store.save(source_id, ".pdf" if is_pdf else ".html", outcome.body)
            doc_ver = DocumentVersion(
                source_id=source_id,
                canonical_url=outcome.final_url,
                title=extracted.title,
                content_hash=extracted.content_hash,
                raw_artifact_uri=artifact_uri,
                parser_version="v1",
                last_checked_at=now,
                is_synthetic_test=is_synthetic_test,
            )
            db.add(doc_ver)
            await db.flush()

            chunks = chunk_sections(source_id, extracted.content_hash, extracted.sections)
            for c in chunks:
                db.add(
                    DocumentChunk(
                        chunk_id=c.chunk_id,
                        source_id=source_id,
                        section_or_page=c.section_or_page,
                        chunk_index=c.chunk_index,
                        text=c.text,
                        chunker_version="v1",
                    )
                )

            seen_hashes[extracted.content_hash] = source_id
            release_source_ids.append(source_id)
            indexed_cnt += 1
            csv_rows.append({"url": url, "status": "indexed", "reason": "ok", "source_id": source_id})

    for url in approved_urls:
        await _process_one(url)

    release_id = f"rel_{uuid.uuid4().hex[:10]}"
    manifest_hash = hashlib.sha256(",".join(sorted(release_source_ids)).encode("utf-8")).hexdigest()
    db.add(
        Release(
            release_id=release_id,
            manifest_hash=manifest_hash,
            embedding_model=settings.EMBEDDING_MODEL,
            rerank_model=settings.RERANK_MODEL,
            chunker_version="v1",
            state="candidate",
            is_synthetic_test=is_synthetic_test,
        )
    )
    await db.flush()

    for sid in dict.fromkeys(release_source_ids):
        db.add(ReleaseMember(release_id=release_id, source_id=sid))
    await db.flush()

    if csv_out:
        out_path = Path(csv_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["url", "status", "reason", "source_id"])
            writer.writeheader()
            writer.writerows(csv_rows)

    return IngestionSummary(
        release_id=release_id,
        discovered=discovered_total,
        authorized=len(approved_urls),
        indexed=indexed_cnt,
        unchanged=unchanged_cnt,
        duplicate=duplicate_cnt,
        excluded=len(excluded_records),
        failed=failed_cnt,
        stale=0,
    )
