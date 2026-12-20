"""
HTML & PDF extraction with script/form sanitization and structural preservation (HB §06).
Preserves headings, FAQ pairs, table row/column headers, effective dates, and source anchors.
Treats all extracted text as untrusted data (never executable instructions).
"""

import hashlib
import re
from dataclasses import dataclass, field

import pymupdf
from bs4 import BeautifulSoup

_EFFECTIVE_DATE_RE = re.compile(
    r"\b(?:effective\s+(?:from|date)|w\.e\.f\.?)\s*[:\-]?\s*([0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{4}|[0-9]{4}-[0-9]{2}-[0-9]{2})",
    re.I,
)


@dataclass
class ExtractedSection:
    anchor: str
    heading: str
    text: str
    is_table: bool = False


@dataclass
class ExtractedDocument:
    title: str
    canonical_hint: str | None
    normalized_text: str
    content_hash: str
    effective_date_str: str | None
    sections: list[ExtractedSection] = field(default_factory=list)
    faq_pairs: list[tuple[str, str]] = field(default_factory=list)


def _normalize_whitespace(text: str) -> str:
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", text)).strip()


def _table_to_markdown(table_tag) -> str:
    rows: list[list[str]] = []
    for tr in table_tag.find_all("tr"):
        cells = [
            " ".join(c.get_text(" ", strip=True).split())
            for c in tr.find_all(["th", "td"])
        ]
        if any(cells):
            rows.append(cells)
    if not rows:
        return ""
    header = rows[0]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(["---"] * len(header)) + " |",
    ]
    for r in rows[1:]:
        padded = r + [""] * max(0, len(header) - len(r))
        lines.append("| " + " | ".join(padded[: len(header)]) + " |")
    return "\n".join(lines)


def extract_html(raw_html: bytes) -> ExtractedDocument:
    """Sanitize HTML and extract headings, tables, FAQ pairs, and effective date hints."""
    soup = BeautifulSoup(raw_html.decode("utf-8", errors="replace"), "lxml")

    canonical_tag = soup.find("link", rel=lambda v: v and "canonical" in v)
    canonical_hint = (
        canonical_tag.get("href", "").strip() if canonical_tag and canonical_tag.get("href") else None
    )
    title = soup.title.get_text(" ", strip=True) if soup.title else "Untitled Document"

    # Strip dangerous or non-content elements
    for bad in soup(["script", "style", "noscript", "iframe", "form", "svg", "nav", "footer"]):
        bad.decompose()

    sections: list[ExtractedSection] = []
    current_heading = title
    current_anchor = "top"
    faq_pairs: list[tuple[str, str]] = []

    body = soup.body or soup
    for el in body.find_all(["h1", "h2", "h3", "h4", "p", "li", "table", "dt", "dd"]):
        name = el.name.lower()
        if name in ("h1", "h2", "h3", "h4"):
            current_heading = " ".join(el.get_text(" ", strip=True).split())
            current_anchor = el.get("id") or re.sub(r"[^a-z0-9]+", "-", current_heading.lower()).strip("-") or "section"
        elif name == "table":
            md = _table_to_markdown(el)
            if md:
                sections.append(
                    ExtractedSection(
                        anchor=current_anchor,
                        heading=current_heading,
                        text=md,
                        is_table=True,
                    )
                )
        elif name == "dt":
            q = " ".join(el.get_text(" ", strip=True).split())
            dd = el.find_next_sibling("dd")
            if q and dd:
                a = " ".join(dd.get_text(" ", strip=True).split())
                faq_pairs.append((q, a))
                sections.append(
                    ExtractedSection(
                        anchor=current_anchor,
                        heading=current_heading,
                        text=f"Q: {q}\nA: {a}",
                    )
                )
        elif name in ("p", "li"):
            if el.find_parent("table") is not None:
                continue
            txt = " ".join(el.get_text(" ", strip=True).split())
            if txt:
                sections.append(
                    ExtractedSection(
                        anchor=current_anchor,
                        heading=current_heading,
                        text=txt,
                    )
                )

    full_text = _normalize_whitespace("\n\n".join(s.text for s in sections))
    if not full_text:
        raise ValueError("empty_html_text")

    eff_match = _EFFECTIVE_DATE_RE.search(full_text)
    eff_date = eff_match.group(1) if eff_match else None
    content_hash = hashlib.sha256(full_text.encode("utf-8")).hexdigest()

    return ExtractedDocument(
        title=title,
        canonical_hint=canonical_hint,
        normalized_text=full_text,
        content_hash=content_hash,
        effective_date_str=eff_date,
        sections=sections,
        faq_pairs=faq_pairs,
    )


def extract_pdf(raw_pdf: bytes, title_fallback: str = "PDF Document") -> ExtractedDocument:
    """Extract page-by-page text from PDF using PyMuPDF; fails closed on scanned/empty PDFs."""
    try:
        doc = pymupdf.open(stream=raw_pdf, filetype="pdf")
    except Exception as exc:
        raise ValueError(f"malformed_pdf:{exc}") from exc

    sections: list[ExtractedSection] = []
    for idx, page in enumerate(doc, start=1):
        text = _normalize_whitespace(page.get_text("text") or "")
        if text:
            sections.append(
                ExtractedSection(
                    anchor=f"page-{idx}",
                    heading=f"{title_fallback} (Page {idx})",
                    text=text,
                )
            )

    full_text = _normalize_whitespace("\n\n".join(s.text for s in sections))
    if not full_text:
        raise ValueError("empty_pdf_text")

    eff_match = _EFFECTIVE_DATE_RE.search(full_text)
    eff_date = eff_match.group(1) if eff_match else None
    content_hash = hashlib.sha256(full_text.encode("utf-8")).hexdigest()
    meta_title = (doc.metadata or {}).get("title") or title_fallback

    return ExtractedDocument(
        title=meta_title,
        canonical_hint=None,
        normalized_text=full_text,
        content_hash=content_hash,
        effective_date_str=eff_date,
        sections=sections,
    )
