"""
Cross-lingual presentation and independent translation verification for DHRUVA AI.
Workflow:
  1. Canonical claims are first generated and verified in the evidence language (English)
     against authoritative DB facts, freshness, revocation, and entailment checks.
  2. Verified canonical claims are translated to Hindi (hi) or Hinglish (hinglish).
  3. An independent deterministic + semantic verification gate validates that amounts,
     dates, units, product variants, and conditions are preserved without unsupported additions.
  4. Fail-closed: if translation verification fails, the verified English canonical answer
     is returned with a clear language-limitation notice.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from app.core.config import settings
from app.trust.verifier import VerifiedClaim

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
_DEVANAGARI_CHAR_RE = re.compile(r"[\u0900-\u097F]")

# Qualifier / negation groups: if English claim has a term in group, translation must retain a match
_QUALIFIER_GROUPS: list[tuple[re.Pattern[str], re.Pattern[str]]] = [
    (
        re.compile(r"\b(?:not|no|never|without|except|unless)\b", re.I),
        re.compile(r"(?:नहीं|ना|बिना|केवल|सिवाय|छोड़कर|nahi|nahin|na|bina|no|not|never|without)", re.I),
    ),
    (
        re.compile(r"\b(?:minimum|at\s+least)\b", re.I),
        re.compile(r"(?:न्यूनतम|कम\s+से\s+कम|minimum|kam\s+se\s+kam|at\s+least)", re.I),
    ),
    (
        re.compile(r"\b(?:maximum|up\s+to|upto)\b", re.I),
        re.compile(r"(?:अधिकतम|ज्यादा\s+से\s+ज्यादा|तक|maximum|up\s*to|upto|tak)", re.I),
    ),
    (
        re.compile(r"\b(?:mandatory|required|must)\b", re.I),
        re.compile(r"(?:अनिवार्य|आवश्यक|जरूरी|चाहिए|होना\s+चाहिए|mandatory|required|zaroori|chahiye|hone\s+chahiye|must)", re.I),
    ),
]

# Product variants: if mentioned in translation, must be supported by canonical English
_PRODUCT_CHECKS: list[tuple[str, re.Pattern[str], re.Pattern[str]]] = [
    ("savings_account", re.compile(r"\bsavings?\b", re.I), re.compile(r"(?:savings?|बचत)", re.I)),
    ("current_account", re.compile(r"\bcurrent\s+account\b", re.I), re.compile(r"(?:current\s+account|चालू\s+खाता)", re.I)),
    ("fixed_deposit", re.compile(r"\bfixed\s+deposit|\bfd\b", re.I), re.compile(r"(?:fixed\s+deposit|\bfd\b|फिक्स्ड\s+डिपॉजिट|सावधि\s+जमा)", re.I)),
    ("recurring_deposit", re.compile(r"\brecurring\s+deposit|\brd\b", re.I), re.compile(r"(?:recurring\s+deposit|\brd\b|आवर्ती\s+जमा|रिकरिंग\s+डिपॉजिट)", re.I)),
    ("personal_loan", re.compile(r"\bpersonal\s+loan\b", re.I), re.compile(r"(?:personal\s+loan|पर्सनल\s+लोन|व्यक्तिगत\s+ऋण)", re.I)),
    ("gold_loan", re.compile(r"\bgold\s+loan\b", re.I), re.compile(r"(?:gold\s+loan|गोल्ड\s+लोन|स्वर्ण\s+ऋण)", re.I)),
    ("credit_card", re.compile(r"\bcredit\s+card\b", re.I), re.compile(r"(?:credit\s+card|क्रेडिट\s+कार्ड)", re.I)),
    ("debit_card", re.compile(r"\bdebit\s+card\b", re.I), re.compile(r"(?:debit\s+card|डेबिट\s+कार्ड)", re.I)),
]


@dataclass
class TranslationCheckResult:
    valid: bool
    reason: str = "ok"


def _extract_normalized_numbers(text: str) -> list[str]:
    norm = (text or "").translate(_DEVANAGARI_DIGITS)
    nums: list[str] = []
    for raw in _NUMBER_RE.findall(norm):
        cleaned = raw.replace(",", "").rstrip(".")
        if cleaned:
            nums.append(cleaned)
    return nums


def verify_translation_integrity(
    canonical_en: str,
    translated: str,
    target_language: str,
) -> TranslationCheckResult:
    """
    Deterministic cross-lingual integrity check.
    Rejects altered/invented numbers, omitted conditions, wrong product variants,
    missing target script (for hi), and disproportionate length additions.
    """
    en = (canonical_en or "").strip()
    tr = (translated or "").strip()
    if not en or not tr:
        return TranslationCheckResult(False, "empty_translation")

    if target_language == "hi" and not _DEVANAGARI_CHAR_RE.search(tr):
        return TranslationCheckResult(False, "missing_devanagari_script")

    ratio = len(tr) / max(1, len(en))
    if ratio < 0.35 or ratio > 2.8:
        return TranslationCheckResult(False, f"length_ratio_out_of_bounds:{ratio:.2f}")

    # 1. Numeric fidelity: every number in English must exist in translation, no invented numbers
    en_nums = set(_extract_normalized_numbers(en))
    tr_nums = set(_extract_normalized_numbers(tr))
    missing_nums = en_nums - tr_nums
    extra_nums = tr_nums - en_nums
    if missing_nums:
        return TranslationCheckResult(False, f"missing_or_altered_numbers:{sorted(missing_nums)}")
    if extra_nums:
        return TranslationCheckResult(False, f"invented_numbers:{sorted(extra_nums)}")

    # 2. Qualifier & negation preservation
    for en_pat, tr_pat in _QUALIFIER_GROUPS:
        if en_pat.search(en) and not tr_pat.search(tr):
            return TranslationCheckResult(False, "omitted_condition_or_qualifier")

    # 3. Wrong product variant check (translation introduces a product absent from English)
    for prod_name, en_pat, tr_pat in _PRODUCT_CHECKS:
        if tr_pat.search(tr) and not en_pat.search(en):
            return TranslationCheckResult(False, f"wrong_or_added_product_variant:{prod_name}")

    return TranslationCheckResult(True, "ok")


def _call_azure_or_local(sys_prompt: str, user_prompt: str) -> str:
    provider = settings.MODEL_PROVIDER
    if provider == "approved_azure_openai":
        from openai import AzureOpenAI

        client = AzureOpenAI(
            api_key=settings.AZURE_OPENAI_API_KEY,
            azure_endpoint=settings.AZURE_OPENAI_ENDPOINT.rstrip("/"),
            api_version=settings.AZURE_OPENAI_API_VERSION,
            timeout=settings.AZURE_OPENAI_TIMEOUT_SECONDS,
            max_retries=1,
        )
        resp = client.chat.completions.create(
            model=settings.AZURE_OPENAI_DEPLOYMENT,
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.0,
            max_tokens=450,
            response_format={"type": "json_object"},
        )
        return resp.choices[0].message.content or "{}"
    if provider == "local_openai_compat":
        from openai import OpenAI

        client = OpenAI(
            api_key=settings.LLM_API_KEY or "local-no-key",
            base_url=settings.LLM_BASE_URL.rstrip("/") + "/",
            timeout=45.0,
            max_retries=0,
        )
        resp = client.chat.completions.create(
            model=settings.MODEL_ID,
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.0,
            max_tokens=450,
            response_format={"type": "json_object"},
        )
        return resp.choices[0].message.content or "{}"
    raise RuntimeError(f"Unsupported provider for translation: {provider}")


def _independent_semantic_audit(canonical_en: str, translated: str, target_language: str) -> TranslationCheckResult:
    """
    Independent bilingual verification call (separate from translation generation)
    checking for altered amounts, omitted conditions, wrong products, or unsupported additions.
    """
    if settings.MODEL_PROVIDER == "mock":
        return TranslationCheckResult(True, "mock_skip")

    sys_prompt = (
        "You are an independent banking translation auditor. Compare the English source claim "
        "with the translated claim. Output ONLY JSON: {\"valid\": true/false, \"reason\": \"...\"}. "
        "Mark valid=false if the translation alters any number/amount/date, omits any condition/qualifier, "
        "changes the banking product, or adds any unsupported fact not in the English source."
    )
    user_prompt = (
        f"Target language: {target_language}\n"
        f"English canonical claim: {canonical_en}\n"
        f"Translated claim: {translated}"
    )
    try:
        raw = _call_azure_or_local(sys_prompt, user_prompt)
        data = json.loads(raw)
        if bool(data.get("valid")):
            return TranslationCheckResult(True, "ok")
        return TranslationCheckResult(False, f"semantic_audit_rejected:{data.get('reason', 'unknown')}")
    except Exception as exc:
        return TranslationCheckResult(False, f"semantic_audit_error:{type(exc).__name__}")


def translate_and_verify_claims(
    verified_claims: list[VerifiedClaim],
    target_language: str,
) -> tuple[list[VerifiedClaim], bool, str | None]:
    """
    Translate already-verified canonical English claims to *target_language* ('hi' or 'hinglish')
    and run independent deterministic + semantic verification.
    Returns (output_claims, translated_ok, limitation_note).
    Fail-closed: if verification fails, returns original canonical English claims + limitation_note.
    """
    if target_language not in ("hi", "hinglish") or not verified_claims:
        return verified_claims, False, None

    if settings.MODEL_PROVIDER == "mock":
        # In mock mode, preserve canonical English with clear language note rather than inventing translations
        return (
            verified_claims,
            False,
            "Verified banking facts are shown in English to preserve exact official terms.",
        )

    lang_desc = "Hindi (Devanagari script)" if target_language == "hi" else "Hinglish (natural Hindi in Roman/Latin script)"
    sys_prompt = (
        f"Translate the verified AU Small Finance Bank English claims into {lang_desc}. "
        "Preserve ALL exact product names, numbers, currency amounts, dates, units, and conditions. "
        "Do NOT add any new facts or drop any conditions. Keep ASCII digits (0-9) for numbers. "
        "Output ONLY JSON: {\"translations\": [\"...\"]} with the exact same count and order as input."
    )
    en_list = [c.statement for c in verified_claims]
    try:
        raw = _call_azure_or_local(sys_prompt, json.dumps({"claims": en_list}, ensure_ascii=False))
        data = json.loads(raw)
        translations = data.get("translations") or []
        if not isinstance(translations, list) or len(translations) != len(verified_claims):
            raise ValueError("translation_count_mismatch")
    except Exception:
        note = (
            "नोट: सटीक बैंकिंग शर्तों और विवरणों की शुद्धता बनाए रखने के लिए सत्यापित उत्तर अंग्रेजी में दिखाया गया है।"
            if target_language == "hi"
            else "Note: Verified banking facts are shown in English to preserve exact official terms."
        )
        return verified_claims, False, note

    localized_claims: list[VerifiedClaim] = []
    for claim, tr_text in zip(verified_claims, translations, strict=True):
        tr_clean = str(tr_text or "").strip()
        det_check = verify_translation_integrity(claim.statement, tr_clean, target_language)
        if not det_check.valid:
            note = (
                "नोट: सटीक बैंकिंग शर्तों और विवरणों की शुद्धता बनाए रखने के लिए सत्यापित उत्तर अंग्रेजी में दिखाया गया है।"
                if target_language == "hi"
                else "Note: Verified banking facts are shown in English to preserve exact official terms."
            )
            return verified_claims, False, note

        sem_check = _independent_semantic_audit(claim.statement, tr_clean, target_language)
        if not sem_check.valid:
            note = (
                "नोट: सटीक बैंकिंग शर्तों और विवरणों की शुद्धता बनाए रखने के लिए सत्यापित उत्तर अंग्रेजी में दिखाया गया है।"
                if target_language == "hi"
                else "Note: Verified banking facts are shown in English to preserve exact official terms."
            )
            return verified_claims, False, note

        localized_claims.append(
            VerifiedClaim(
                claim_id=claim.claim_id,
                statement=tr_clean,
                evidence_ids=claim.evidence_ids,
            )
        )

    return localized_claims, True, None
