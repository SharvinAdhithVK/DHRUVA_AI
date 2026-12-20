"""
Recursive sitemap parser supporting <sitemapindex>, <urlset>, gzip (.xml.gz),
depth/size/URL limits, and visited-set loop detection.
"""

import gzip
import xml.etree.ElementTree as ET
from collections.abc import Awaitable, Callable

from app.ingestion.scope import ScopeConfig, ScopeViolationError, validate_url_against_scope


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def parse_sitemap_xml(raw: bytes, is_gzip: bool = False, max_bytes: int = 10 * 1024 * 1024) -> tuple[list[str], list[str]]:
    """
    Parse a sitemap XML (or gzipped XML) payload.
    Returns (child_sitemaps, page_urls).
    """
    data = gzip.decompress(raw) if is_gzip or raw[:2] == b"\x1f\x8b" else raw
    if len(data) > max_bytes:
        raise ValueError(f"Sitemap XML exceeds max_xml_bytes ({len(data)} > {max_bytes}).")

    root = ET.fromstring(data)
    root_name = _strip_ns(root.tag)
    child_sitemaps: list[str] = []
    page_urls: list[str] = []

    if root_name == "sitemapindex":
        for child in root:
            if _strip_ns(child.tag) == "sitemap":
                for sub in child:
                    if _strip_ns(sub.tag) == "loc" and sub.text:
                        child_sitemaps.append(sub.text.strip())
    elif root_name == "urlset":
        for child in root:
            if _strip_ns(child.tag) == "url":
                for sub in child:
                    if _strip_ns(sub.tag) == "loc" and sub.text:
                        page_urls.append(sub.text.strip())
    else:
        raise ValueError(f"Unsupported sitemap root element: {root.tag}")

    return child_sitemaps, page_urls


async def discover_sitemap_urls(
    scope: ScopeConfig,
    fetch_bytes: Callable[[str], Awaitable[bytes]],
    check_dns: bool = True,
) -> tuple[list[str], list[tuple[str, str]]]:
    """
    Recursively discover approved page URLs starting from scope.approved_sitemaps.
    Returns (approved_urls, excluded_or_failed_records).
    """
    visited_sitemaps: set[str] = set()
    discovered_pages: list[str] = []
    seen_pages: set[str] = set()
    excluded: list[tuple[str, str]] = []

    async def _walk(smap_url: str, depth: int) -> None:
        if depth > scope.max_depth:
            excluded.append((smap_url, "sitemap_max_depth_exceeded"))
            return
        try:
            canon_smap = validate_url_against_scope(smap_url, scope, check_dns=check_dns)
        except ScopeViolationError as exc:
            excluded.append((smap_url, str(exc)))
            return

        if canon_smap in visited_sitemaps:
            return  # Loop prevention
        visited_sitemaps.add(canon_smap)

        try:
            raw = await fetch_bytes(canon_smap)
            child_smaps, pages = parse_sitemap_xml(
                raw,
                is_gzip=canon_smap.endswith(".gz"),
                max_bytes=scope.max_xml_bytes,
            )
        except Exception as exc:
            excluded.append((canon_smap, f"sitemap_parse_error:{exc}"))
            return

        for p in pages:
            if len(discovered_pages) >= scope.max_urls:
                return
            try:
                canon_p = validate_url_against_scope(p, scope, check_dns=check_dns)
                if canon_p not in seen_pages:
                    seen_pages.add(canon_p)
                    discovered_pages.append(canon_p)
            except ScopeViolationError as exc:
                excluded.append((p, str(exc)))

        for child in child_smaps:
            if len(discovered_pages) >= scope.max_urls:
                return
            await _walk(child, depth + 1)

    for root_smap in scope.approved_sitemaps:
        await _walk(root_smap, 0)

    return discovered_pages, excluded
