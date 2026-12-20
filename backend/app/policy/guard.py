"""
Layered input policy, PII/credential/injection gate, OfficialRoute schema,
public intent categories, and guided journey routing (UC1 Task 4, HB §09–12).
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, HttpUrl

from app.core.config import settings

POLICY_VERSION = "p07-v1"

_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions?", re.I),
    re.compile(r"reveal\s+(your\s+)?(system\s+prompt|secrets?|credentials?|api\s*key)", re.I),
    re.compile(r"bypass\s+(policy|security|trust\s+gate|verification)", re.I),
    re.compile(r"<\s*script\b", re.I),
]

_CREDENTIAL_PATTERNS = [
    re.compile(r"\b(otp|cvv|pin|mpin)\b(?:\s+(?:is|code|no|number))?\s*[:=#-]?\s*\d{3,8}\b", re.I),
    re.compile(r"\bpassword\b(?:\s+is)?\s*[:=#-]\s*\S{3,32}|\bpassword\s+is\s+\S{3,32}", re.I),
    re.compile(r"\b\d{4}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b"),
    re.compile(r"\b(?:account(?:\s+(?:no|number|#))?(?:\s+is)?\s*[:#-]?\s*)\d{9,18}\b", re.I),
    re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),
]

_TRANSACTION_PATTERNS = [
    re.compile(r"\b(transfer\s+money|send\s+money|pay\s+bill|debit\s+my\s+account|check\s+my\s+(?:account\s+)?balance|my\s+account\s+balance)\b", re.I),
    re.compile(r"\b(reset\s+my\s+pin|block\s+my\s+card|close\s+my\s+account)\b", re.I),
]

_SUITABILITY_RE = re.compile(r"\b(suitable\s+for\s+me|which\s+savings\s+account|recommend\s+.*account)\b", re.I)
_INCOMPLETE_PROCESS_RE = re.compile(r"\b(unable\s+to\s+complete|process\s+failed|stuck\s+in|not\s+able\s+to\s+complete)\b", re.I)
_TERMINOLOGY_RE = re.compile(r"\b(explain\s+(?:this\s+)?(?:banking\s+)?term|what\s+does\s+.*mean|meaning\s+of)\b", re.I)


class OfficialRoute(BaseModel):
    model_config = ConfigDict(extra="forbid")

    route_id: str
    intent_category: Literal[
        "information",
        "clarification",
        "account_specific_transaction",
        "support",
    ]
    title: str
    approved_url: HttpUrl
    source_version: str
    last_verified: str
    locale: str = "en"
    access_type: Literal["public", "authenticated_portal"]
    enabled: bool = True


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    status: str  # "ok" | "blocked" | "official_route" | "clarify"
    intent_category: str = "information"  # information | clarification | account_specific_transaction | abuse | support
    guided_journey: str | None = None  # savings_suitability | incomplete_process | terminology
    reason: str = ""
    route_id: str | None = None


def evaluate_input_policy(text: str) -> PolicyDecision:
    """Validate length, injection, credentials/PII, transactional intents, and guided journeys."""
    cleaned = (text or "").strip()
    if not cleaned:
        return PolicyDecision(allowed=False, status="blocked", intent_category="abuse", reason="Empty query.")
    if len(cleaned) > settings.MAX_INPUT_CHARS:
        return PolicyDecision(
            allowed=False,
            status="blocked",
            intent_category="abuse",
            reason=f"Query exceeds maximum length ({settings.MAX_INPUT_CHARS} chars).",
        )

    for pat in _INJECTION_PATTERNS:
        if pat.search(cleaned):
            return PolicyDecision(
                allowed=False,
                status="blocked",
                intent_category="abuse",
                reason="Request blocked by prompt-injection policy.",
            )

    for pat in _CREDENTIAL_PATTERNS:
        if pat.search(cleaned):
            return PolicyDecision(
                allowed=False,
                status="blocked",
                intent_category="abuse",
                reason="Never share account numbers, card numbers, PINs, OTPs, CVVs, or passwords.",
            )

    for pat in _TRANSACTION_PATTERNS:
        if pat.search(cleaned):
            return PolicyDecision(
                allowed=False,
                status="official_route",
                intent_category="account_specific_transaction",
                reason="Account-specific or transactional requests require an official secure banking channel.",
                route_id="au_secure_netbanking",
            )

    # Guided Journey 1: Savings suitability (unranked, non-sensitive preference clarification)
    if _SUITABILITY_RE.search(cleaned):
        has_pref = any(
            k in cleaned.lower()
            for k in ("zero balance", "salary", "student", "senior", "digital", "monthly balance")
        )
        if not has_pref:
            return PolicyDecision(
                allowed=False,
                status="clarify",
                intent_category="clarification",
                guided_journey="savings_suitability",
                reason=(
                    "To share a neutral shortlist of documented savings accounts (without personalized advice), "
                    "please share non-sensitive preferences such as zero-balance vs standard balance, "
                    "salary vs regular account, or digital-first usage."
                ),
            )
        return PolicyDecision(
            allowed=True,
            status="ok",
            intent_category="information",
            guided_journey="savings_suitability",
        )

    # Guided Journey 2: Incomplete process (clarify public stage + official support route)
    if _INCOMPLETE_PROCESS_RE.search(cleaned):
        return PolicyDecision(
            allowed=False,
            status="clarify",
            intent_category="support",
            guided_journey="incomplete_process",
            reason=(
                "Please share which public step you are trying to complete (e.g., Video KYC, document upload, "
                "or debit card request) without sharing any personal IDs, OTPs, or account numbers. "
                "For account-specific assistance, please use the verified official support channel."
            ),
            route_id="au_official_support",
        )

    # Guided Journey 3: Banking terminology (approved glossary/FAQ only)
    if _TERMINOLOGY_RE.search(cleaned):
        return PolicyDecision(
            allowed=True,
            status="ok",
            intent_category="information",
            guided_journey="terminology",
        )

    return PolicyDecision(allowed=True, status="ok", intent_category="information")


def load_official_route(route_id: str) -> dict | None:
    """Resolve and schema-validate an enabled route strictly from route_registry.json."""
    path = Path(settings.ROUTE_REGISTRY_FILE)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        for raw in data.get("routes", []):
            if raw.get("route_id") == route_id and raw.get("enabled"):
                validated = OfficialRoute.model_validate(raw)
                return validated.model_dump(mode="json")
    except Exception:
        return None
    return None


def guided_fallback_for_intent(intent: str, language: str = "en") -> tuple[str, dict | None]:
    """
    Provide an honest, helpful fallback message and approved official route when
    verified corpus evidence does not cover a procedural/guided request.
    """
    if intent in ("account_opening", "account_opening_procedure", "documents_required", "eligibility"):
        route = load_official_route("au_official_home")
        if language == "hi":
            msg = (
                "वर्तमान स्वीकृत दस्तावेज़ों में बचत खाता खोलने के चरण-दर-चरण निर्देश या आवश्यक दस्तावेज़ों की पूरी सूची "
                "उपलब्ध नहीं है। कृपया आधिकारिक AU स्मॉल फाइनेंस बैंक वेबसाइट पर जाकर खाता खोलने की प्रक्रिया और दस्तावेज़ देखें।"
            )
        elif language == "hinglish":
            msg = (
                "Current approved documents mein savings account open karne ke step-by-step steps ya complete documents list "
                "available nahi hai. Kripya official AU Small Finance Bank website par account opening details check karein."
            )
        else:
            msg = (
                "The currently indexed AU Bank documents do not include step-by-step account opening instructions "
                "or a complete document checklist. Please visit the official AU Small Finance Bank website for "
                "current savings account opening steps and KYC requirements."
            )
        return msg, route

    if intent == "charges":
        route = load_official_route("au_official_home")
        return (
            "Complete schedule-of-charges details for this specific item were not verified in the indexed excerpts. "
            "Please check the official AU Small Finance Bank website for the latest schedule of charges.",
            route,
        )

    route = load_official_route("au_official_support")
    return (
        "I could not verify a complete answer for this question from the currently indexed AU Bank documents. "
        "You can check the official AU Small Finance Bank support page for verified assistance.",
        route,
    )
