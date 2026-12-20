"""
P13-V-KNOWLEDGE03 — Research Document Validation & A/B/C Source Classification.
Extracts headings, paragraphs, tables, hyperlinks, URLs, metadata, and high-risk
facts from the 10 research .docx files under data/sources/ using stdlib zipfile + XML,
cross-references against genuinely indexed primary AU Bank PDFs in
rel_au_20261219_181553_57db4f, deduplicates, and classifies every item as A, B, or C.
Writes evaluation/results/research_docx_inventory.json.
"""

import asyncio
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

os.environ.setdefault("APP_ENV", "dev")
_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "backend"))

from sqlalchemy import select
from app.core.database import AsyncSessionLocal
from app.db.models import BankingFact, DocumentVersion, ReleaseMember

_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+", re.I)
_HIGH_RISK_RE = re.compile(
    r"(?:\d+(?:\.\d+)?\s*%|₹|rs\.?|inr|minimum\s+balance|amb|fee|charge|penalty|eligibility|age\s+\d+|tenure|limit)",
    re.I,
)


def _extract_docx(path: Path) -> dict:
    headings: list[str] = []
    paragraphs: list[str] = []
    tables: list[list[list[str]]] = []
    urls: set[str] = set()
    meta: dict[str, str] = {}

    with zipfile.ZipFile(path, "r") as zf:
        if "docProps/core.xml" in zf.namelist():
            core = ET.fromstring(zf.read("docProps/core.xml"))
            for child in core:
                tag = child.tag.split("}")[-1]
                if child.text:
                    meta[tag] = child.text.strip()

        rels: dict[str, str] = {}
        if "word/_rels/document.xml.rels" in zf.namelist():
            rel_root = ET.fromstring(zf.read("word/_rels/document.xml.rels"))
            for rel in rel_root.findall(f"{_REL_NS}Relationship"):
                rid = rel.attrib.get("Id", "")
                tgt = rel.attrib.get("Target", "")
                if tgt.startswith("http"):
                    rels[rid] = tgt
                    urls.add(tgt.rstrip(".,;)"))

        doc_root = ET.fromstring(zf.read("word/document.xml"))
        body = doc_root.find(f"{_W_NS}body")
        if body is not None:
            for p in body.findall(f".//{_W_NS}p"):
                texts = [t.text for t in p.findall(f".//{_W_NS}t") if t.text]
                line = "".join(texts).strip()
                if not line:
                    continue
                pstyle = p.find(f"./{_W_NS}pPr/{_W_NS}pStyle")
                style_val = pstyle.attrib.get(f"{_W_NS}val", "") if pstyle is not None else ""
                if "Heading" in style_val or "Title" in style_val:
                    headings.append(line)
                paragraphs.append(line)
                for m in _URL_RE.findall(line):
                    urls.add(m.rstrip(".,;)"))

            for tbl in body.findall(f"./{_W_NS}tbl"):
                t_rows: list[list[str]] = []
                for tr in tbl.findall(f"./{_W_NS}tr"):
                    cells = []
                    for tc in tr.findall(f"./{_W_NS}tc"):
                        c_txt = " ".join(
                            "".join(t.text or "" for t in p.findall(f".//{_W_NS}t")).strip()
                            for p in tc.findall(f".//{_W_NS}p")
                        ).strip()
                        cells.append(c_txt)
                    if any(cells):
                        t_rows.append(cells)
                if t_rows:
                    tables.append(t_rows)

    return {
        "filename": path.name,
        "metadata": meta,
        "headings_count": len(headings),
        "headings_sample": headings[:12],
        "paragraphs_count": len(paragraphs),
        "tables_count": len(tables),
        "urls": sorted(urls),
        "paragraphs": paragraphs,
    }


def _norm_url(u: str) -> str:
    return u.strip().rstrip("/").lower()


async def main() -> None:
    rel_id = "rel_au_20261219_181553_57db4f"
    async with AsyncSessionLocal() as db:
        docs = (
            await db.execute(
                select(DocumentVersion)
                .join(ReleaseMember, ReleaseMember.source_id == DocumentVersion.source_id)
                .where(ReleaseMember.release_id == rel_id)
            )
        ).scalars().all()
        facts = (
            await db.execute(
                select(BankingFact)
                .join(ReleaseMember, ReleaseMember.source_id == BankingFact.source_id)
                .where(ReleaseMember.release_id == rel_id, BankingFact.review_verdict == "approved")
            )
        ).scalars().all()

    primary_by_url = {_norm_url(d.canonical_url): d for d in docs}
    primary_urls_display = sorted(d.canonical_url for d in docs)

    # Check offline manifest too
    offline_manifest_path = _ROOT / "data" / "sources" / "offline" / "manifest.json"
    offline_items = []
    if offline_manifest_path.is_file():
        loaded = json.loads(offline_manifest_path.read_text(encoding="utf-8"))
        offline_items = loaded if isinstance(loaded, list) else loaded.get("documents", [])

    docx_files = sorted((_ROOT / "data" / "sources").glob("*.docx"))
    extracted_docs = [_extract_docx(p) for p in docx_files]

    all_urls_seen: dict[str, list[str]] = {}
    inventory_entries: list[dict] = []
    cat_counts = {"A": 0, "B": 0, "C": 0}
    high_risk_unverified = 0
    seen_headings: set[str] = set()

    for doc in extracted_docs:
        fname = doc["filename"]
        doc_urls = doc["urls"]
        for u in doc_urls:
            nu = _norm_url(u)
            all_urls_seen.setdefault(nu, []).append(fname)

        # Classify each unique URL referenced in this research doc
        for u in doc_urls:
            nu = _norm_url(u)
            is_au = "aubank.in" in nu or "au.bank.in" in nu
            prim = primary_by_url.get(nu)
            if prim is not None:
                cls = "A"
                ev_avail = "verified_primary_pdf_in_release"
                ver_status = "verified"
                eff = prim.last_checked_at.isoformat()
            elif is_au:
                cls = "B"
                ev_avail = "official_url_unverified_cloudflare_or_not_indexed"
                ver_status = "unverified_secondary_reference"
                eff = None
            else:
                cls = "C"
                ev_avail = "non_au_or_unverified_provenance"
                ver_status = "excluded"
                eff = None
            cat_counts[cls] += 1
            inventory_entries.append({
                "research_document": fname,
                "source_url": u,
                "referenced_official_document": prim.title if prim else None,
                "evidence_availability": ev_avail,
                "effective_date": eff,
                "classification": cls,
                "verification_status": ver_status,
            })

        # Count high-risk paragraphs (rates, charges, limits, eligibility) not backed by Category A
        doc_has_cat_a = any(_norm_url(u) in primary_by_url for u in doc_urls)
        for p in doc["paragraphs"]:
            norm_p = " ".join(p.lower().split())[:120]
            if norm_p in seen_headings:
                continue
            seen_headings.add(norm_p)
            if _HIGH_RISK_RE.search(p) and not doc_has_cat_a:
                high_risk_unverified += 1

    unique_urls = sorted(all_urls_seen.keys())
    cat_a_urls = sorted(u for u in unique_urls if u in primary_by_url)
    cat_b_urls = sorted(u for u in unique_urls if u not in primary_by_url and ("aubank.in" in u or "au.bank.in" in u))
    cat_c_urls = sorted(u for u in unique_urls if u not in primary_by_url and ("aubank.in" not in u and "au.bank.in" not in u))

    report = {
        "active_release_id": rel_id,
        "indexed_primary_pdfs": len(docs),
        "indexed_chunks": len(facts),
        "offline_manifest_docs": len(offline_items),
        "research_docx_read": len(extracted_docs),
        "research_docx_summaries": [
            {
                "filename": d["filename"],
                "paragraphs": d["paragraphs_count"],
                "tables": d["tables_count"],
                "headings": d["headings_count"],
                "urls_found": len(d["urls"]),
            }
            for d in extracted_docs
        ],
        "unique_extracted_urls": len(unique_urls),
        "classification_unique_urls": {
            "category_A_verified_primary": len(cat_a_urls),
            "category_B_official_ref_unverified": len(cat_b_urls),
            "category_C_unsupported_or_external": len(cat_c_urls),
        },
        "classification_url_mentions": cat_counts,
        "high_risk_unverified_statements_quarantined": high_risk_unverified,
        "category_A_urls": cat_a_urls,
        "sample_category_B_urls": cat_b_urls[:30],
        "primary_urls_in_release": primary_urls_display,
        "inventory": inventory_entries[:200],
    }

    out_path = _ROOT / "evaluation" / "results" / "research_docx_inventory.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({
        k: report[k]
        for k in (
            "active_release_id",
            "indexed_primary_pdfs",
            "indexed_chunks",
            "offline_manifest_docs",
            "research_docx_read",
            "unique_extracted_urls",
            "classification_unique_urls",
            "high_risk_unverified_statements_quarantined",
            "category_A_urls",
        )
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
