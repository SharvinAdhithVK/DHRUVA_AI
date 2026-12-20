"""
Multilingual Query Planner for EN / HI / Hinglish (HB §08).
Preserves exact banking entities/numbers and decomposes comparisons into
bounded product x field subqueries (max 6).
"""

import re
from dataclasses import dataclass, field

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_HINGLISH_MARKERS = frozenset(
    {"kya", "hai", "kitna", "kaise", "chahiye", "khata", "byaj", "shulk", "aur", "mein", "ka", "ki"}
)

_TYPO_MAP = {
    "savngs": "savings",
    "acount": "account",
    "intrest": "interest",
    "eligiblity": "eligibility",
    "chargess": "charges",
    "kholun": "kholu",
}

_PHRASE_VARIANTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bayo\s+bank\b", re.I), "AU Bank"),
    (re.compile(r"\ba\.?\s*u\.?\s+bank\b", re.I), "AU Bank"),
    (re.compile(r"\bsavings?\s+bank\s+account\b", re.I), "savings account"),
    (re.compile(r"\bsaving\s+account\b", re.I), "savings account"),
    (re.compile(r"\bfix\s+deposit\b", re.I), "fixed deposit"),
]


@dataclass
class QueryPlan:
    original_query: str
    normalized_query: str
    detected_language: str
    intent: str  # "info" | "comparison" | "eligibility" | "troubleshooting" | "account_opening" | "charges"
    subqueries: list[str] = field(default_factory=list)
    question_type: str = "info"  # granular intent: greeting, account_opening_procedure, documents_required, eligibility, interest_rates, charges, comparison, terminology, service_instructions, followup, info
    is_followup: bool = False


def detect_language(text: str) -> str:
    if _DEVANAGARI_RE.search(text):
        return "hi"
    tokens = set(re.findall(r"[a-zA-Z]+", text.lower()))
    if tokens & _HINGLISH_MARKERS:
        return "hinglish"
    return "en"


def normalize_query(text: str) -> str:
    cleaned = text.strip()
    for pat, repl in _PHRASE_VARIANTS:
        cleaned = pat.sub(repl, cleaned)
    words = cleaned.split()
    fixed = [_TYPO_MAP.get(w.lower(), w) for w in words]
    return " ".join(fixed)


_FOLLOWUP_MARKERS = frozenset(
    {"it", "its", "this", "that", "these", "those", "same", "above", "iska", "iski", "isme"}
)


_PROCEDURE_RE = re.compile(
    r"(?:walk\s+me\s+through|step\s+by\s+step|steps\s+to|procedure|process|how\s+(?:can|do|to)\s+i\s+(?:open|create|apply)|"
    r"what\s+should\s+i\s+do|kaise\s+(?:khol|khole|banaye|open)|kol\s+saktha|khol\s+sakt[ae]|खोल\s+सकते|कैसे\s+खोल)",
    re.I,
)
_DOCUMENTS_RE = re.compile(
    r"(?:documents?\s+(?:required|needed|need)|what\s+documents|kyc\s+documents|dastavez|kya\s+chahiye|दस्तावेज़|कागजात)",
    re.I,
)
_GREETING_ONLY_RE = re.compile(
    r"^\s*(?:hi+|hello+|hey+|namaste|namaskar|hola|good\s+(?:morning|afternoon|evening)|नमस्ते|नमस्कार|हेलो|हाय)\s*[!.,?]*\s*$",
    re.I,
)


def build_query_plan(
    query: str,
    last_product: str | None = None,
    max_subqueries: int = 6,
) -> QueryPlan:
    """Build a bounded query plan without mutating exact numeric/banking terms."""
    norm = normalize_query(query)
    lang = detect_language(norm)
    lower = norm.lower()

    is_followup = bool(
        last_product
        and last_product.lower() not in lower
        and (set(re.findall(r"[a-zA-Z]+", lower)) & _FOLLOWUP_MARKERS)
    )

    if _GREETING_ONLY_RE.match(norm):
        intent = "info"
        question_type = "greeting"
    elif any(k in lower for k in ("compare", "vs", "versus", "difference between", "aur")):
        intent = "comparison"
        question_type = "comparison"
    elif any(k in lower for k in ("open", "create", "new savings", "new account", "khata khol", "kholun", "kholu", "kol saktha", "khol sakt", "खोल")):
        intent = "account_opening"
        question_type = "account_opening_procedure" if _PROCEDURE_RE.search(norm) else "account_opening_procedure"
    elif _DOCUMENTS_RE.search(norm):
        intent = "eligibility"
        question_type = "documents_required"
    elif any(k in lower for k in ("eligible", "eligibility", "documents", "required", "kyc", "kya chahiye")):
        intent = "eligibility"
        question_type = "eligibility"
    elif any(k in lower for k in ("interest rate", "interest rates", "byaj", "ब्याज")):
        intent = "info"
        question_type = "interest_rates"
    elif any(k in lower for k in ("charge", "charges", "fee", "fees", "schedule of charges", "shulk", "शुल्क")):
        intent = "charges"
        question_type = "charges"
    elif any(k in lower for k in ("what is", "what are", "meaning of", "define", "explain", "kya hai", "क्या है")):
        intent = "info"
        question_type = "terminology"
    elif any(k in lower for k in ("overdraft", "activate", "block", "pin", "limit", "statement", "how to")):
        intent = "info"
        question_type = "service_instructions"
    elif any(k in lower for k in ("unable", "failed", "error", "stuck", "not working")):
        intent = "troubleshooting"
        question_type = "troubleshooting"
    else:
        intent = "info"
        question_type = "followup" if is_followup else "info"

    subqueries: list[str] = [norm]
    if intent == "comparison":
        parts = re.split(r"\b(?:vs|versus|and|aur|,)\b", norm, flags=re.I)
        for p in parts:
            cleaned = p.strip()
            if cleaned and cleaned.lower() != lower and len(subqueries) < max_subqueries:
                subqueries.append(cleaned)
    elif is_followup and len(subqueries) < max_subqueries:
        subqueries.append(f"{last_product} {norm}")

    return QueryPlan(
        original_query=query,
        normalized_query=norm,
        detected_language=lang,
        intent=intent,
        subqueries=subqueries[:max_subqueries],
        question_type=question_type,
        is_followup=is_followup,
    )
