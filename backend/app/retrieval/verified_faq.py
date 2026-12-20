"""
Reusable Verified FAQ & Structured Fact schema for P13-V.
Every entry is grounded in an exact evidence_id, canonical_url, product_variant,
language, effective_date, and review_verdict ('pending' until reviewed).
"""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, HttpUrl


class VerifiedFAQEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    faq_id: str
    release_id: str
    question_pattern: str
    answer_text: str
    evidence_id: str
    source_id: str
    product_variant: str
    language: Literal["en", "hi", "hinglish"] = "en"
    review_verdict: Literal["pending", "approved", "rejected"] = "pending"
    effective_date: str
    canonical_url: HttpUrl
    exact_excerpt: str


def load_approved_faq_entries(faq_path: str | Path, release_id: str) -> list[VerifiedFAQEntry]:
    """Return ONLY review_verdict=='approved' FAQ entries belonging to *release_id*."""
    p = Path(faq_path)
    if not p.is_file():
        return []
    raw = json.loads(p.read_text(encoding="utf-8"))
    out: list[VerifiedFAQEntry] = []
    for item in raw.get("entries", []):
        entry = VerifiedFAQEntry.model_validate(item)
        if entry.release_id == release_id and entry.review_verdict == "approved":
            out.append(entry)
    return out
