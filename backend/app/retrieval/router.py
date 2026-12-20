"""
Adaptive Query Router for P13-V-PERF04.
Routes requests across:
  - fast_deterministic: standalone greetings, policy/clarify/official routes,
    and unambiguous single-fact verified lookups (still verified via Trust Gate).
  - standard_hybrid: ordinary queries via BGE-M3 + BM25 + RRF + bounded rerank + LLM + Trust Gate.
  - deep_retrieval: comparisons, follow-ups, multi-product/conflicting evidence, or >1 subquery.
"""

import re
from dataclasses import dataclass
from typing import Any, Literal

from app.retrieval.planner import QueryPlan

RouteKind = Literal["fast_deterministic", "standard_hybrid", "deep_retrieval"]

_GREETING_RE = re.compile(
    r"^\s*(?:hi+|hello+|hey+|namaste|namaskar|hola|good\s+(?:morning|afternoon|evening)|"
    r"नमस्ते|नमस्कार|हेलो|हाय)\s*[!.,?]*\s*$",
    re.I,
)

_COMPLEX_MARKERS = re.compile(
    r"\b(?:compare|vs|versus|difference|better|which\s+is|all\s+types|list\s+all|"
    r"compare\s+with|breakdown|eligibility\s+and\s+charges|both|between|aur\s+kya)\b",
    re.I,
)

_GREETING_COPY = {
    "en": (
        "Hello! I am DHRUVA AI, AU Small Finance Bank's informational discovery assistant. "
        "Ask me about savings accounts, fixed deposits, cards, loans, or service charges."
    ),
    "hi": (
        "नमस्ते! मैं DHRUVA AI हूँ, AU स्मॉल फाइनेंस बैंक का सूचना सहायक। "
        "आप मुझसे बचत खाते, फिक्स्ड डिपॉजिट, कार्ड, लोन या सेवा शुल्कों के बारे में पूछ सकते हैं।"
    ),
    "hinglish": (
        "Namaste! Main DHRUVA AI hoon, AU Small Finance Bank ka informational assistant. "
        "Aap mujhse savings account, FD, cards, loans ya service charges ke baare mein pooch sakte hain."
    ),
}


@dataclass(frozen=True)
class RoutingDecision:
    route: RouteKind
    reason: str
    is_greeting: bool = False
    greeting_answer: str | None = None


def is_standalone_greeting(query: str) -> bool:
    """Return True only when the entire query is a greeting with no banking question."""
    return bool(_GREETING_RE.match((query or "").strip()))


def get_greeting_answer(language: str) -> str:
    return _GREETING_COPY.get(language, _GREETING_COPY["en"])


def classify_query_route(
    plan: QueryPlan,
    matched_facts: list[Any],
    *,
    is_followup: bool = False,
    language: str = "en",
) -> RoutingDecision:
    """
    Classify a query into fast_deterministic, standard_hybrid, or deep_retrieval.
    Never assumes an ambiguous product on the fast path.
    """
    if is_standalone_greeting(plan.normalized_query):
        return RoutingDecision(
            route="fast_deterministic",
            reason="standalone_greeting",
            is_greeting=True,
            greeting_answer=get_greeting_answer(language),
        )

    if (
        plan.intent == "comparison"
        or len(plan.subqueries) > 1
        or is_followup
        or bool(_COMPLEX_MARKERS.search(plan.normalized_query))
    ):
        return RoutingDecision(route="deep_retrieval", reason="complex_or_followup")

    if not matched_facts:
        return RoutingDecision(route="standard_hybrid", reason="no_fact_prematch")

    # Fast deterministic exact-fact path is eligible ONLY when:
    # 1. Exactly one distinct (product_variant, field_name) is matched, OR
    # 2. Exactly one fact row matches unambiguously with complete verified value + unit/excerpt.
    distinct_pairs = {
        (
            (getattr(f, "product_variant", "") or "").strip().lower(),
            (getattr(f, "field_name", "") or "").strip().lower(),
        )
        for f in matched_facts
    }
    distinct_values = {
        (getattr(f, "normalized_value", "") or "").strip().lower()
        for f in matched_facts
    }

    if len(distinct_pairs) == 1 and len(distinct_values) == 1:
        f0 = matched_facts[0]
        if (
            getattr(f0, "product_variant", None)
            and getattr(f0, "field_name", None)
            and getattr(f0, "normalized_value", None)
            and getattr(f0, "evidence_id", None)
        ):
            return RoutingDecision(route="fast_deterministic", reason="unambiguous_exact_fact")

    if len(distinct_pairs) > 2:
        return RoutingDecision(route="deep_retrieval", reason="multi_variant_or_ambiguous_facts")

    return RoutingDecision(route="standard_hybrid", reason="ordinary_hybrid_rag")
