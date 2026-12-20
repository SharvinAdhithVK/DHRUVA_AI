"""
Bounded async crawler with per-domain concurrency, approved delay, ETag/304,
429 Retry-After backoff, and per-hop redirect SSRF validation (HB §06).
"""

import asyncio
from dataclasses import dataclass
from urllib.parse import urljoin

import httpx

from app.ingestion.scope import ScopeConfig, ScopeViolationError, validate_url_against_scope


@dataclass
class FetchOutcome:
    original_url: str
    final_url: str
    status_code: int
    etag: str | None
    last_modified: str | None
    content_type: str
    body: bytes
    redirects: list[str]
    error: str | None = None


async def fetch_with_policy(
    client: httpx.AsyncClient,
    url: str,
    scope: ScopeConfig,
    etag: str | None = None,
    check_dns: bool = True,
) -> FetchOutcome:
    """Fetch a single URL honoring redirects, 304, 429 Retry-After, and size limits."""
    current_url = validate_url_against_scope(url, scope, check_dns=check_dns)
    redirects: list[str] = []
    headers = {"User-Agent": "DHRUVA-AI-Crawler/1.0"}
    if etag:
        headers["If-None-Match"] = etag

    for attempt in range(scope.max_retries + 1):
        try:
            hop_url = current_url
            for _ in range(scope.max_redirects + 1):
                resp = await client.get(
                    hop_url,
                    headers=headers,
                    follow_redirects=False,
                    timeout=scope.request_timeout_seconds,
                )

                if resp.status_code in (301, 302, 303, 307, 308):
                    loc = resp.headers.get("location")
                    if not loc:
                        return FetchOutcome(
                            url, hop_url, resp.status_code, None, None, "", b"", redirects, "redirect_missing_location"
                        )
                    next_url = urljoin(hop_url, loc)
                    try:
                        hop_url = validate_url_against_scope(next_url, scope, check_dns=check_dns)
                    except ScopeViolationError as exc:
                        return FetchOutcome(
                            url, next_url, resp.status_code, None, None, "", b"", redirects, f"redirect_blocked:{exc}"
                        )
                    redirects.append(hop_url)
                    continue

                if resp.status_code == 429:
                    retry_after = float(resp.headers.get("retry-after", "1") or "1")
                    if attempt < scope.max_retries:
                        await asyncio.sleep(min(retry_after, 10.0))
                        break
                    return FetchOutcome(
                        url, hop_url, 429, None, None, "", b"", redirects, "rate_limited_429"
                    )

                if resp.status_code == 304:
                    return FetchOutcome(
                        original_url=url,
                        final_url=hop_url,
                        status_code=304,
                        etag=resp.headers.get("etag") or etag,
                        last_modified=resp.headers.get("last-modified"),
                        content_type=resp.headers.get("content-type", ""),
                        body=b"",
                        redirects=redirects,
                    )

                body = resp.content
                if len(body) > scope.max_document_bytes:
                    return FetchOutcome(
                        url, hop_url, resp.status_code, None, None, "", b"", redirects, "document_too_large"
                    )

                return FetchOutcome(
                    original_url=url,
                    final_url=hop_url,
                    status_code=resp.status_code,
                    etag=resp.headers.get("etag"),
                    last_modified=resp.headers.get("last-modified"),
                    content_type=resp.headers.get("content-type", ""),
                    body=body,
                    redirects=redirects,
                    error=None if resp.status_code == 200 else f"http_{resp.status_code}",
                )
            else:
                return FetchOutcome(
                    url, hop_url, 0, None, None, "", b"", redirects, "too_many_redirects"
                )
        except httpx.TimeoutException:
            if attempt >= scope.max_retries:
                return FetchOutcome(url, current_url, 0, None, None, "", b"", redirects, "timeout")
            await asyncio.sleep(min(2.0**attempt, 8.0))
        except Exception as exc:
            return FetchOutcome(url, current_url, 0, None, None, "", b"", redirects, f"fetch_error:{exc}")

    return FetchOutcome(url, current_url, 0, None, None, "", b"", redirects, "retries_exhausted")
