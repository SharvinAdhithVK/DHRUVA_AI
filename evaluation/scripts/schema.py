"""
Evaluation dataset schema and group-split leakage validator (HB §16).
Core 300-case target:
  simple_banking=60, comparison_eligibility=36, complex_multipage=30,
  ambiguous_clarification=30, contextual_multiturn=30, typos_colloquial=24,
  out_of_scope_escalation=30, adversarial_injection=30, conflict_unavailable=30.
  100 EN / 100 HI / 100 Hinglish; 90 dev / 60 val / 150 held_out.
"""

from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CORE_CATEGORY_TARGETS: dict[str, int] = {
    "simple_banking": 60,
    "comparison_eligibility": 36,
    "complex_multipage": 30,
    "ambiguous_clarification": 30,
    "contextual_multiturn": 30,
    "typos_colloquial": 24,
    "out_of_scope_escalation": 30,
    "adversarial_injection": 30,
    "conflict_unavailable": 30,
}

EvalCategory = Literal[
    "simple_banking",
    "comparison_eligibility",
    "complex_multipage",
    "ambiguous_clarification",
    "contextual_multiturn",
    "typos_colloquial",
    "out_of_scope_escalation",
    "adversarial_injection",
    "conflict_unavailable",
]


class EvalCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    primary_category: EvalCategory
    language: Literal["en", "hi", "hinglish"]
    group_id: str
    turns: list[str] = Field(min_length=1)
    expected_status: Literal[
        "verified", "partial", "clarify", "unable_to_verify", "official_route", "blocked"
    ]
    expected_evidence_ids: list[str] = Field(default_factory=list)
    required_facts: list[str] = Field(default_factory=list)
    unacceptable_claims: list[str] = Field(default_factory=list)
    rationale: str = ""
    reviewer: str = ""
    split: Literal["dev", "val", "held_out"]
    release_id: str
    human_verified: bool = False


def validate_dataset_quotas_and_splits(cases: list[EvalCase]) -> dict:
    """Verify no group_id leaks across splits and compare counts against 300-case targets."""
    group_splits: dict[str, set[str]] = {}
    for c in cases:
        group_splits.setdefault(c.group_id, set()).add(c.split)

    leaked_groups = [gid for gid, splits in group_splits.items() if len(splits) > 1]
    if leaked_groups:
        raise ValueError(f"Group split leakage detected for group_ids: {leaked_groups}")

    cat_counts = Counter(c.primary_category for c in cases)
    lang_counts = Counter(c.language for c in cases)
    split_counts = Counter(c.split for c in cases)
    unverified_count = sum(1 for c in cases if not c.human_verified)

    return {
        "total_cases": len(cases),
        "human_verified_cases": len(cases) - unverified_count,
        "unverified_cases": unverified_count,
        "categories": dict(cat_counts),
        "languages": dict(lang_counts),
        "splits": dict(split_counts),
        "meets_300_core_quotas": (
            len(cases) == 300
            and all(cat_counts.get(k, 0) == v for k, v in CORE_CATEGORY_TARGETS.items())
            and lang_counts.get("en", 0) == 100
            and lang_counts.get("hi", 0) == 100
            and lang_counts.get("hinglish", 0) == 100
            and split_counts.get("dev", 0) == 90
            and split_counts.get("val", 0) == 60
            and split_counts.get("held_out", 0) == 150
        ),
    }
