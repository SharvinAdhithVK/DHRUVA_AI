"""
Offline HTML FAQ & Product Content Extractor for DHRUVA AI.
- Recursively inspects saved HTML/HTM snapshots (skipping *_files/ asset dirs).
- Never executes JavaScript or makes external network requests.
- Extracts FAQPage JSON-LD, <details>/<summary>, aria-controls, Bootstrap
  accordions, question headings, tables, and ordered procedural steps.
- Records missing/dynamically-loaded FAQ answers in missing_faqs.csv and
  provides an interactive --capture-missing mode.
- Validates provenance against configs/approved_scope.yaml without assuming
  filename/URL authenticity blindly.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html as html_lib
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

from bs4 import BeautifulSoup, Tag

_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = _ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.ingestion.scope import ScopeConfig, ScopeViolationError, validate_url_against_scope

_SAVED_FROM_RE = re.compile(r"saved from url=\(\d+\)(https?://[^\s>]+)", re.I)
_EFFECTIVE_DATE_RE = re.compile(
    r"\b(?:effective\s+(?:from|date)|w\.e\.f\.?)\s*[:\-]?\s*"
    r"([0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{4}|[0-9]{4}-[0-9]{2}-[0-9]{2})",
    re.I,
)
_NOISE_SELECTORS = (
    "script, style, noscript, iframe, svg, nav, footer, header, "
    "[class*='cookie'], [id*='cookie'], [class*='consent'], [class*='popup'], "
    "[class*='modal'], [class*='breadcrumb'], [class*='chat-widget']"
)


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(text or "")).strip()


def _strip_html_fragment(fragment: str) -> str:
    if not fragment:
        return ""
    if "<" in fragment and ">" in fragment:
        frag_soup = BeautifulSoup(fragment, "html.parser")
        return _clean_text(frag_soup.get_text(" ", strip=True))
    return _clean_text(fragment)


def _strip_tracking_params(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url.strip())
    if not parsed.scheme or not parsed.netloc:
        return url.strip()
    if parsed.query:
        kept = [
            p for p in parsed.query.split("&")
            if p and not p.lower().startswith(("utm_", "fbclid=", "gclid=", "_ga="))
        ]
        query = "&".join(kept)
    else:
        query = ""
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", query, ""))


def _infer_category_and_product(url: str, title: str) -> tuple[str, str]:
    low = f"{url} {title}".lower()
    if "digital-savings" in low or "video kyc" in low and "savings" in low:
        return "savings_accounts", "AU Digital Savings Account"
    if "savings-account" in low or "savings account" in low:
        return "savings_accounts", "AU Savings Account"
    if "recurring-deposit" in low or "recurring deposit" in low:
        return "deposits", "AU Recurring Deposit"
    if "fixed-deposit" in low or "term-deposit" in low:
        return "deposits", "AU Fixed Deposit"
    if "personal-loan" in low or "personal loan" in low:
        return "loans", "AU Personal Loan"
    if "au-0101" in low or "mobile-banking" in low or "netbanking" in low:
        return "digital_banking", "AU 0101 App & NetBanking"
    if "video-banking" in low or "video banking" in low:
        return "digital_banking", "AU Video Banking"
    if "credit-card" in low or "debit-card" in low:
        return "cards", "AU Bank Cards"
    return "general_banking", title.split("|")[0].strip() or "AU Small Finance Bank"


def _table_to_markdown(table: Tag) -> str:
    rows: list[list[str]] = []
    for tr in table.find_all("tr"):
        cells = [_clean_text(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
        if any(cells):
            rows.append(cells)
    if not rows:
        return ""
    header = rows[0]
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join(["---"] * len(header)) + " |"]
    for r in rows[1:]:
        padded = r + [""] * max(0, len(header) - len(r))
        lines.append("| " + " | ".join(padded[: len(header)]) + " |")
    return "\n".join(lines)


def _extract_faq_jsonld(soup: BeautifulSoup) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for script in soup.find_all("script", attrs={"type": re.compile(r"application/ld\+json", re.I)}):
        raw = (script.string or script.get_text() or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue
        queue: list[Any] = data if isinstance(data, list) else [data]
        while queue:
            obj = queue.pop(0)
            if not isinstance(obj, dict):
                continue
            if "@graph" in obj and isinstance(obj["@graph"], list):
                queue.extend(obj["@graph"])
            typ = obj.get("@type")
            is_faq = typ == "FAQPage" or (isinstance(typ, list) and "FAQPage" in typ)
            if is_faq:
                for item in obj.get("mainEntity") or []:
                    if not isinstance(item, dict):
                        continue
                    q = _strip_html_fragment(str(item.get("name") or ""))
                    ans_obj = item.get("acceptedAnswer")
                    if isinstance(ans_obj, dict):
                        a = _strip_html_fragment(str(ans_obj.get("text") or ""))
                    elif isinstance(ans_obj, str):
                        a = _strip_html_fragment(ans_obj)
                    else:
                        a = ""
                    if q:
                        pairs.append((q, a))
    return pairs


def _extract_dom_faqs(body: Tag) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []

    # 1. <details>/<summary>
    for det in body.find_all("details"):
        summ = det.find("summary")
        if not summ:
            continue
        q = _clean_text(summ.get_text(" ", strip=True))
        summ_text = summ.get_text(" ", strip=True)
        full = _clean_text(det.get_text(" ", strip=True))
        a = _clean_text(full[len(summ_text):] if full.startswith(summ_text) else full)
        if q:
            pairs.append((q, a))

    # 2. aria-controls & Bootstrap collapse triggers
    for btn in body.find_all(attrs={"aria-controls": True}):
        cid = str(btn.get("aria-controls") or "").strip()
        q = _clean_text(btn.get_text(" ", strip=True))
        if not q or len(q) < 8:
            continue
        panel = body.find(id=cid) if cid else None
        a = _clean_text(panel.get_text(" ", strip=True)) if panel else ""
        if "?" in q or "faq" in " ".join(btn.get("class") or []).lower() or "accordion" in " ".join(btn.get("class") or []).lower():
            pairs.append((q, a))

    for trig in body.select("[data-bs-toggle='collapse'], [data-toggle='collapse']"):
        target = str(trig.get("data-bs-target") or trig.get("data-target") or trig.get("href") or "").lstrip("#").strip()
        q = _clean_text(trig.get_text(" ", strip=True))
        if not q or len(q) < 8:
            continue
        panel = body.find(id=target) if target else None
        a = _clean_text(panel.get_text(" ", strip=True)) if panel else ""
        pairs.append((q, a))

    # 3. Accordion items (.accordion-item / .faq-item)
    for item in body.select(".accordion-item, .faq-item, [class*='faq-card'], [class*='accordion__item']"):
        q_el = item.select_one("button, summary, h2, h3, h4, [class*='question'], [class*='title']")
        a_el = item.select_one(".accordion-body, .accordion-collapse, [class*='answer'], [class*='content'], p")
        if q_el:
            q = _clean_text(q_el.get_text(" ", strip=True))
            a = _clean_text(a_el.get_text(" ", strip=True)) if a_el and a_el is not q_el else ""
            if q and len(q) >= 8:
                pairs.append((q, a))

    # 4. Question headings followed by answer siblings
    for h in body.find_all(["h2", "h3", "h4"]):
        q = _clean_text(h.get_text(" ", strip=True))
        if not q.endswith("?") or len(q) < 10:
            continue
        ans_parts: list[str] = []
        for sib in h.find_next_siblings():
            if sib.name in ("h1", "h2", "h3", "h4"):
                break
            if sib.name in ("p", "ul", "ol", "div"):
                txt = _clean_text(sib.get_text(" ", strip=True))
                if txt:
                    ans_parts.append(txt)
            if len(" ".join(ans_parts)) > 800:
                break
        pairs.append((q, " ".join(ans_parts).strip()))

    return pairs


def _extract_product_sections(body: Tag, page_title: str) -> list[dict[str, str]]:
    sections: list[dict[str, str]] = []
    cur_heading = page_title
    buf: list[str] = []
    seen_texts: set[str] = set()

    def _flush(is_table: bool = False) -> None:
        if not buf:
            return
        text = "\n".join(buf).strip()
        buf.clear()
        if len(text) < 25:
            return
        norm = text.lower()
        if norm in seen_texts:
            return
        seen_texts.add(norm)
        sections.append({"heading": cur_heading, "content": text, "is_table": "true" if is_table else "false"})

    for el in body.find_all(["h1", "h2", "h3", "h4", "p", "ol", "ul", "table"]):
        name = el.name.lower()
        if name in ("h1", "h2", "h3", "h4"):
            _flush()
            h_txt = _clean_text(el.get_text(" ", strip=True))
            if h_txt:
                cur_heading = h_txt
        elif name == "table":
            _flush()
            md = _table_to_markdown(el)
            if md:
                buf.append(md)
                _flush(is_table=True)
        elif name == "ol":
            steps = [
                f"{idx}. {_clean_text(li.get_text(' ', strip=True))}"
                for idx, li in enumerate(el.find_all("li", recursive=False), start=1)
            ]
            steps = [s for s in steps if len(s) > 4]
            if steps:
                buf.append("\n".join(steps))
        elif name == "ul":
            items = [f"- {_clean_text(li.get_text(' ', strip=True))}" for li in el.find_all("li", recursive=False)]
            items = [i for i in items if len(i) > 4]
            if items and len(items) <= 20:
                buf.append("\n".join(items))
        elif name == "p":
            txt = _clean_text(el.get_text(" ", strip=True))
            if len(txt) >= 20:
                buf.append(txt)

    _flush()
    return sections


def extract_single_html(
    html_path: Path,
    root_dir: Path,
    scope: ScopeConfig | None = None,
) -> dict[str, Any]:
    raw_bytes = html_path.read_bytes()
    raw_text = raw_bytes.decode("utf-8", errors="replace")
    content_sha = hashlib.sha256(raw_bytes).hexdigest()
    capture_ts = datetime.fromtimestamp(html_path.stat().st_mtime, tz=UTC).isoformat()

    saved_m = _SAVED_FROM_RE.search(raw_text[:2000])
    saved_url = _strip_tracking_params(saved_m.group(1)) if saved_m else ""

    soup = BeautifulSoup(raw_text, "html.parser")
    canon_tag = soup.find("link", rel=lambda v: v and "canonical" in v)
    canon_url = _strip_tracking_params(canon_tag.get("href", "")) if canon_tag and canon_tag.get("href") else ""
    source_url = canon_url or saved_url
    title = _clean_text(soup.title.get_text(" ", strip=True)) if soup.title else html_path.stem

    # 1. Extract FAQPage JSON-LD BEFORE removing script tags
    raw_faqs = _extract_faq_jsonld(soup)

    # 2. Remove scripts, styles, nav, footer, cookie banners, tracking markup
    for bad in soup.select(_NOISE_SELECTORS):
        bad.decompose()

    body = soup.body or soup
    raw_faqs.extend(_extract_dom_faqs(body))
    product_sections = _extract_product_sections(body, title)

    eff_m = _EFFECTIVE_DATE_RE.search(body.get_text(" ", strip=True))
    effective_date = eff_m.group(1) if eff_m else ""

    # Provenance check: do not trust filename/URL blindly
    has_au_marker = "au small finance bank" in raw_text.lower() or "au bank" in raw_text.lower()
    scope_ok = False
    if scope and source_url:
        try:
            source_url = validate_url_against_scope(source_url, scope, check_dns=False)
            scope_ok = True
        except ScopeViolationError:
            scope_ok = False

    provenance_status = "verified_scope" if (scope_ok and has_au_marker) else "uncertain_provenance"
    category, product_variant = _infer_category_and_product(source_url, title)

    # Deduplicate FAQs while keeping the richest answer for each normalized question
    dedup_faqs: dict[str, dict[str, Any]] = {}
    missing_faqs: list[dict[str, str]] = []
    for q, a in raw_faqs:
        q_norm = re.sub(r"\s+", " ", q).strip()
        q_key = q_norm.lower().rstrip("?.! ")
        if not q_key or len(q_key) < 6:
            continue
        existing = dedup_faqs.get(q_key)
        if existing is None or len(a) > len(existing["content"]):
            dedup_faqs[q_key] = {
                "source_url": source_url,
                "source_title": title,
                "category": category,
                "product_variant": product_variant,
                "question": q_norm,
                "content": a,
                "source_file": html_path.relative_to(root_dir).as_posix(),
                "capture_timestamp": capture_ts,
                "effective_date": effective_date,
                "checksum": hashlib.sha256(f"{source_url}|{q_norm}|{a}".encode("utf-8")).hexdigest()[:16],
                "provenance_status": provenance_status,
                "review_verdict": "pending",
            }

    complete_faqs: list[dict[str, Any]] = []
    for item in dedup_faqs.values():
        if len(item["content"]) < 15:
            missing_faqs.append(
                {
                    "source_url": source_url,
                    "page_title": title,
                    "faq_question": item["question"],
                    "missing_content_status": "answer_absent_in_saved_html",
                    "required_manual_acquisition": "Expand FAQ in browser and capture official answer via --capture-missing",
                }
            )
        else:
            complete_faqs.append(item)

    return {
        "source_url": source_url,
        "source_title": title,
        "category": category,
        "product_variant": product_variant,
        "source_file": html_path.relative_to(root_dir).as_posix(),
        "capture_timestamp": capture_ts,
        "effective_date": effective_date,
        "content_sha256": content_sha,
        "provenance_status": provenance_status,
        "complete_faqs": complete_faqs,
        "missing_faqs": missing_faqs,
        "product_sections": [
            {
                "source_url": source_url,
                "source_title": title,
                "category": category,
                "product_variant": product_variant,
                "heading": sec["heading"],
                "content": sec["content"],
                "is_table": sec["is_table"] == "true",
                "source_file": html_path.relative_to(root_dir).as_posix(),
                "capture_timestamp": capture_ts,
                "effective_date": effective_date,
                "checksum": hashlib.sha256(f"{source_url}|{sec['heading']}|{sec['content']}".encode("utf-8")).hexdigest()[:16],
                "provenance_status": provenance_status,
                "review_verdict": "pending",
            }
            for sec in product_sections
        ],
    }


def _write_clean_html(doc: dict[str, Any], clean_dir: Path) -> Path:
    clean_dir.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", doc["product_variant"].lower()).strip("-") or "au-page"
    short_hash = doc["content_sha256"][:12]
    out_file = clean_dir / f"{short_hash}_{slug}.html"

    parts = [
        "<!DOCTYPE html>",
        "<html lang='en'>",
        "<head>",
        "<meta charset='utf-8'>",
        f"<title>{html_lib.escape(doc['source_title'])}</title>",
        f"<link rel='canonical' href='{html_lib.escape(doc['source_url'])}'>",
        "</head>",
        "<body>",
        f"<h1>{html_lib.escape(doc['product_variant'])}</h1>",
    ]
    if doc["effective_date"]:
        parts.append(f"<p>Effective from {html_lib.escape(doc['effective_date'])}</p>")

    if doc["complete_faqs"]:
        parts.append("<h2>Frequently Asked Questions</h2>")
        for faq in doc["complete_faqs"]:
            parts.append(f"<h3>{html_lib.escape(faq['question'])}</h3>")
            parts.append(f"<p>{html_lib.escape(faq['content'])}</p>")

    for sec in doc["product_sections"]:
        parts.append(f"<h2>{html_lib.escape(sec['heading'])}</h2>")
        parts.append(f"<p>{html_lib.escape(sec['content'])}</p>")

    parts.extend(["</body>", "</html>"])
    out_file.write_text("\n".join(parts), encoding="utf-8")
    return out_file


def run_extraction(
    webpages_dir: Path,
    out_dir: Path,
    scope_path: Path,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    clean_dir = out_dir / "clean_html"
    scope = ScopeConfig.from_yaml(scope_path) if scope_path.is_file() else None

    html_files = sorted(
        p for p in webpages_dir.rglob("*")
        if p.is_file()
        and p.suffix.lower() in (".html", ".htm")
        and not any(part.endswith("_files") for part in p.parts)
    )

    all_faqs: list[dict[str, Any]] = []
    all_sections: list[dict[str, Any]] = []
    all_missing: list[dict[str, str]] = []
    manifest_sources: list[dict[str, Any]] = []
    import_entries: list[dict[str, Any]] = []
    seen_faq_keys: set[tuple[str, str]] = set()
    dups_removed = 0

    for hp in html_files:
        doc = extract_single_html(hp, webpages_dir, scope=scope)
        for faq in doc["complete_faqs"]:
            fkey = (faq["source_url"], faq["question"].lower())
            if fkey in seen_faq_keys:
                dups_removed += 1
                continue
            seen_faq_keys.add(fkey)
            all_faqs.append(faq)

        all_sections.extend(doc["product_sections"])
        all_missing.extend(doc["missing_faqs"])

        clean_path = _write_clean_html(doc, clean_dir)
        manifest_sources.append(
            {
                "source_url": doc["source_url"],
                "source_title": doc["source_title"],
                "category": doc["category"],
                "product_variant": doc["product_variant"],
                "source_file": doc["source_file"],
                "clean_html_file": clean_path.relative_to(out_dir).as_posix(),
                "capture_timestamp": doc["capture_timestamp"],
                "effective_date": doc["effective_date"],
                "content_sha256": doc["content_sha256"],
                "provenance_status": doc["provenance_status"],
                "faq_count": len(doc["complete_faqs"]),
                "missing_faq_count": len(doc["missing_faqs"]),
                "product_section_count": len(doc["product_sections"]),
                "review_verdict": "pending",
            }
        )
        if doc["provenance_status"] == "verified_scope":
            import_entries.append(
                {
                    "url": doc["source_url"],
                    "file": f"extracted/{clean_path.relative_to(out_dir).as_posix()}",
                    "file_type": "html",
                    "sha256": hashlib.sha256(clean_path.read_bytes()).hexdigest(),
                    "downloaded_at": doc["capture_timestamp"],
                    "effective_from": doc["effective_date"] or None,
                    "authorization_source": "manual_offline_snapshot_verified_scope",
                }
            )

    # Write outputs
    (out_dir / "extracted_faqs.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in all_faqs) + ("\n" if all_faqs else ""),
        encoding="utf-8",
    )
    (out_dir / "extracted_product_content.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in all_sections) + ("\n" if all_sections else ""),
        encoding="utf-8",
    )
    (out_dir / "source_manifest.json").write_text(
        json.dumps(manifest_sources, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (out_dir / "offline_import_manifest.json").write_text(
        json.dumps(import_entries, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    with (out_dir / "missing_faqs.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "source_url",
                "page_title",
                "faq_question",
                "missing_content_status",
                "required_manual_acquisition",
            ],
        )
        writer.writeheader()
        writer.writerows(all_missing)

    summary = {
        "saved_pages_discovered": len(html_files),
        "verified_scope_pages": sum(1 for s in manifest_sources if s["provenance_status"] == "verified_scope"),
        "uncertain_provenance_pages": sum(1 for s in manifest_sources if s["provenance_status"] != "verified_scope"),
        "complete_faq_pairs": len(all_faqs),
        "missing_faq_answers": len(all_missing),
        "duplicate_faqs_removed": dups_removed,
        "product_sections_extracted": len(all_sections),
        "categories": sorted({s["category"] for s in manifest_sources}),
    }

    report_lines = [
        "# Offline HTML Knowledge Extraction Report",
        "",
        f"- **Saved HTML pages discovered:** {summary['saved_pages_discovered']}",
        f"- **Verified-scope pages:** {summary['verified_scope_pages']}",
        f"- **Uncertain-provenance pages:** {summary['uncertain_provenance_pages']}",
        f"- **Complete FAQ Q&A pairs:** {summary['complete_faq_pairs']}",
        f"- **Missing FAQ answers:** {summary['missing_faq_answers']}",
        f"- **Duplicate FAQs removed:** {summary['duplicate_faqs_removed']}",
        f"- **Product content sections:** {summary['product_sections_extracted']}",
        "",
        "## Per-Page Breakdown",
        "",
        "| Product | Category | FAQs | Missing | Sections | Provenance | Source URL |",
        "|---|---|---:|---:|---:|---|---|",
    ]
    for s in manifest_sources:
        report_lines.append(
            f"| {s['product_variant']} | {s['category']} | {s['faq_count']} | {s['missing_faq_count']} | "
            f"{s['product_section_count']} | `{s['provenance_status']}` | {s['source_url']} |"
        )
    (out_dir / "extraction_report.md").write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    return summary


def capture_missing_faqs_interactive(out_dir: Path) -> None:
    missing_csv = out_dir / "missing_faqs.csv"
    if not missing_csv.is_file():
        print("No missing_faqs.csv found. Run extraction first.")
        return
    with missing_csv.open("r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        print("No missing FAQ answers found! All discovered FAQs already have complete answers.")
        return

    print(f"Found {len(rows)} FAQs with missing answers.")
    faqs_path = out_dir / "extracted_faqs.jsonl"
    remaining: list[dict[str, str]] = []
    added = 0
    for idx, row in enumerate(rows, start=1):
        print(f"\n[{idx}/{len(rows)}] {row['page_title']} ({row['source_url']})")
        print("Question:", row["faq_question"])
        ans = input("Paste official answer (or press Enter to skip, 'q' to quit): ").strip()
        if ans.lower() == "q":
            remaining.extend(rows[idx - 1:])
            break
        if not ans:
            remaining.append(row)
            continue
        rec = {
            "source_url": row["source_url"],
            "source_title": row["page_title"],
            "category": "manual_capture",
            "product_variant": row["page_title"].split("|")[0].strip(),
            "question": row["faq_question"],
            "content": ans,
            "source_file": "manual_capture",
            "capture_timestamp": datetime.now(tz=UTC).isoformat(),
            "effective_date": "",
            "checksum": hashlib.sha256(f"{row['source_url']}|{row['faq_question']}|{ans}".encode("utf-8")).hexdigest()[:16],
            "provenance_status": "manual_verified_capture",
            "review_verdict": "pending",
        }
        with faqs_path.open("a", encoding="utf-8") as ff:
            ff.write(json.dumps(rec, ensure_ascii=False) + "\n")
        added += 1

    with missing_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["source_url", "page_title", "faq_question", "missing_content_status", "required_manual_acquisition"])
        writer.writeheader()
        writer.writerows(remaining)
    print(f"\nCaptured {added} FAQ answer(s). Remaining missing: {len(remaining)}.")


def review_extracted_knowledge(out_dir: Path, approve_verified: bool = False) -> None:
    manifest_path = out_dir / "source_manifest.json"
    if not manifest_path.is_file():
        print("No source_manifest.json found. Run extraction first.")
        return
    sources = json.loads(manifest_path.read_text(encoding="utf-8"))
    print("=== EXTRACTED KNOWLEDGE REVIEW ===")
    for i, s in enumerate(sources, start=1):
        print(
            f"{i}. [{s['provenance_status']}] {s['product_variant']} | "
            f"FAQs={s['faq_count']} Missing={s['missing_faq_count']} Sections={s['product_section_count']} | "
            f"verdict={s['review_verdict']}"
        )
        print(f"   URL: {s['source_url']}")
    if approve_verified:
        for s in sources:
            if s["provenance_status"] == "verified_scope":
                s["review_verdict"] = "approved"
        manifest_path.write_text(json.dumps(sources, indent=2, ensure_ascii=False), encoding="utf-8")
        print("\nApproved all verified_scope sources in source_manifest.json.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract FAQs and product content from saved offline HTML pages.")
    parser.add_argument("--webpages-dir", default=str(_ROOT / "data" / "sources" / "offline" / "webpages"))
    parser.add_argument("--out-dir", default=str(_ROOT / "data" / "sources" / "offline" / "extracted"))
    parser.add_argument("--scope", default=str(_ROOT / "configs" / "approved_scope.yaml"))
    parser.add_argument("--capture-missing", action="store_true")
    parser.add_argument("--review", action="store_true")
    parser.add_argument("--approve-verified", action="store_true")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    if args.capture_missing:
        capture_missing_faqs_interactive(out_dir)
        return
    if args.review or args.approve_verified:
        review_extracted_knowledge(out_dir, approve_verified=args.approve_verified)
        return

    summary = run_extraction(Path(args.webpages_dir), out_dir, Path(args.scope))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
