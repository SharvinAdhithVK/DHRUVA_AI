# DHRUVA AI — Scope Authorization & Extraction Limitations Guide

## 1. Pre-Crawl Authorization Checklist
Before running `scripts/ingest_corpus.py` against any live domain:
1. Obtain organizer-authorized sitemap URL(s), permitted hosts, path allowlists/exclusions, `robots.txt` rules, and rate-limit policy.
2. Record `scope_version`, `authorization_date`, and `authorization_source` in `configs/approved_scope.yaml`.
3. Run a **20–50 page pilot** (`--pilot 30`) first to measure throughput, HTTP status distribution, and extraction quality.
4. Estimate full-corpus crawl duration against the 24-hour refresh budget before running the full inventory.
5. Never claim `3,000+` pages indexed without an actual `inventory_summary.csv` generated from the run.

## 2. Security & SSRF Controls
- **No user-controlled fetch endpoint:** Crawl targets come exclusively from `approved_scope.yaml`.
- **DNS & IP Revalidation:** Every URL and every redirect hop is resolved and checked against private, loopback (`127.0.0.0/8`, `::1`), link-local/cloud metadata (`169.254.0.0/16`, `fe80::/10`), multicast, and reserved IP ranges.
- **Untrusted Document Content:** `<script>`, `<style>`, `<form>`, `<iframe>`, and hidden prompt-like instructions are stripped during HTML sanitization; extracted text is treated strictly as untrusted data.

## 3. Documented Extraction Limitations
- **Scanned / Image-Only PDFs:** `ocr_scanned_pdfs` defaults to `false`; image-only PDFs with zero extractable text are recorded as `failed` (`empty_pdf_text`) rather than guessed.
- **JS-Rendered Pages:** `allow_playwright_fallback` defaults to `false`; pages that require client-side JS hydration to render content are flagged for manual review or approved Playwright fallback.
- **Complex Merged PDF Tables:** Multi-page or heavily merged table cells are preserved as best-effort row/column markdown blocks; unreadable tables are marked unavailable rather than fabricated.
