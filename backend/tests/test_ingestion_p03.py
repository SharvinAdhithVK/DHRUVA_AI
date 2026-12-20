"""
P03 Ingestion tests using synthetic sitemap (nested + .xml.gz + loop),
synthetic HTML/PDF fixtures, SSRF/redirect checks, 304/429 handling, and CSV summary.
"""

import csv
import gzip
from pathlib import Path

import httpx
import pymupdf
import pytest

from app.core.database import AsyncSessionLocal
from app.ingestion.artifact_store import LocalArtifactStore
from app.ingestion.pipeline import run_ingestion_job
from app.ingestion.scope import ScopeConfig, ScopeViolationError, validate_url_against_scope


def _make_synthetic_pdf(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    return doc.tobytes()


def test_ssrf_and_scope_guards():
    scope = ScopeConfig(
        scope_version="test-v1",
        authorization_source="TEST",
        allowed_hosts=["bank.example.test"],
        allowed_path_prefixes=["/products", "/sitemap"],
        excluded_path_prefixes=["/products/internal"],
    )

    # Reject metadata / loopback / non-https / excluded / unapproved host
    for bad in [
        "http://bank.example.test/products/a",
        "https://169.254.169.254/latest/meta-data/",
        "https://127.0.0.1/products/a",
        "https://evil.example.com/products/a",
        "https://bank.example.test/products/internal/secret",
    ]:
        with pytest.raises(ScopeViolationError):
            validate_url_against_scope(bad, scope, check_dns=True)

    # Reject DNS rebinding to private IP
    def _fake_private_dns(host, port, type=None):
        return [(2, 1, 6, "", ("10.0.0.5", 0))]

    with pytest.raises(ScopeViolationError):
        validate_url_against_scope(
            "https://bank.example.test/products/savings",
            scope,
            check_dns=True,
            resolver=_fake_private_dns,
        )

    # Tracking params stripped; significant params kept
    scope.significant_query_params = ["variant"]
    canon = validate_url_against_scope(
        "https://bank.example.test/products/savings/?utm_source=x&variant=gold#fees",
        scope,
        check_dns=False,
    )
    assert canon == "https://bank.example.test/products/savings?variant=gold"


@pytest.mark.asyncio
async def test_synthetic_ingestion_pipeline(tmp_path: Path):
    scope = ScopeConfig(
        scope_version="synthetic-test-v1",
        authorization_source="SYNTHETIC_FIXTURE",
        approved_sitemaps=["https://bank.example.test/sitemap_index.xml"],
        allowed_hosts=["bank.example.test"],
        allowed_path_prefixes=["/"],
        excluded_path_prefixes=["/login"],
        request_delay_seconds=0.0,
        max_retries=1,
    )

    root_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <sitemap><loc>https://bank.example.test/smap_pages.xml.gz</loc></sitemap>
      <sitemap><loc>https://bank.example.test/sitemap_index.xml</loc></sitemap>
    </sitemapindex>"""

    pages_xml = gzip.compress(
        b"""<?xml version="1.0" encoding="UTF-8"?>
        <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
          <url><loc>https://bank.example.test/page-html</loc></url>
          <url><loc>https://bank.example.test/page-dup</loc></url>
          <url><loc>https://bank.example.test/page-pdf</loc></url>
          <url><loc>https://bank.example.test/page-bad-pdf</loc></url>
          <url><loc>https://bank.example.test/page-redirect-oob</loc></url>
          <url><loc>https://bank.example.test/page-429</loc></url>
          <url><loc>https://bank.example.test/login/admin</loc></url>
        </urlset>"""
    )

    html_body = b"""<html><head><title>TEST Synthetic Account</title></head><body>
    <script>alert('xss')</script>
    <h1 id="overview">TEST Account Overview</h1>
    <p>Effective date: 2026-12-01. Synthetic test page only.</p>
    <table><tr><th>Tier</th><th>Balance</th></tr><tr><td>Standard</td><td>INR 0</td></tr></table>
    <dl><dt>Is this synthetic?</dt><dd>Yes, synthetic fixture.</dd></dl>
    </body></html>"""

    pdf_body = _make_synthetic_pdf("TEST Synthetic PDF Schedule. Effective from 2026-12-01.")
    calls_429 = {"n": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if u.endswith("sitemap_index.xml"):
            return httpx.Response(200, content=root_xml, headers={"content-type": "application/xml"})
        if u.endswith("smap_pages.xml.gz"):
            return httpx.Response(200, content=pages_xml, headers={"content-type": "application/gzip"})
        if u.endswith("/page-html") or u.endswith("/page-dup"):
            return httpx.Response(200, content=html_body, headers={"content-type": "text/html", "etag": '"v1"'})
        if u.endswith("/page-pdf"):
            return httpx.Response(200, content=pdf_body, headers={"content-type": "application/pdf"})
        if u.endswith("/page-bad-pdf"):
            return httpx.Response(200, content=b"NOT_A_REAL_PDF", headers={"content-type": "application/pdf"})
        if u.endswith("/page-redirect-oob"):
            return httpx.Response(302, headers={"location": "https://evil.example.com/phish"})
        if u.endswith("/page-429"):
            calls_429["n"] += 1
            if calls_429["n"] == 1:
                return httpx.Response(429, headers={"retry-after": "0"})
            return httpx.Response(304, headers={"etag": '"v0"'})
        return httpx.Response(404)

    transport = httpx.MockTransport(_handler)
    csv_file = tmp_path / "inventory.csv"
    store = LocalArtifactStore(tmp_path / "artifacts")

    async with httpx.AsyncClient(transport=transport) as client, AsyncSessionLocal() as db:
        summary = await run_ingestion_job(
            db=db,
            scope=scope,
            client=client,
            artifact_store=store,
            check_dns=False,
            csv_out=csv_file,
            is_synthetic_test=True,
        )
        await db.commit()

    assert summary.authorized == 6
    assert summary.excluded == 1  # /login/admin
    assert summary.indexed == 2   # /page-html + /page-pdf
    assert summary.duplicate == 1 # /page-dup
    assert summary.unchanged == 1 # /page-429 -> 304 after retry
    assert summary.failed == 2    # /page-bad-pdf + /page-redirect-oob
    assert csv_file.is_file()
    with csv_file.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 7
