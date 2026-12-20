"""
Banking Trust Gate & Claim-Level Evidence Ledger (PDF pp. 12–13, HB §09).
- Model proposes claims with opaque evidence IDs; it NEVER assigns 'verified' status.
- Backend resolves IDs against PostgreSQL document_version, banking_fact, revocation, and freshness (>24h).
- Fails closed on any mismatch (unit, periodicity, variant, expired, revoked, stale, or invented ID).
"""

import re
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import BankingFact, DocumentVersion, Revocation

STALE_AFTER_HOURS = 24


class ProposedClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: str
    statement: str
    evidence_ids: list[str] = Field(min_length=1)
    product_variant: str | None = None
    numeric_value: str | None = None
    unit: str | None = None
    periodicity: str | None = None


class VerifiedCitation(BaseModel):
    evidence_id: str
    source_id: str
    title: str
    canonical_url: str
    exact_excerpt: str
    last_checked_at: str


class VerifiedClaim(BaseModel):
    claim_id: str
    statement: str
    evidence_ids: list[str]
    status: Literal["verified"] = "verified"


class DiscoveryResponse(BaseModel):
    status: Literal[
        "verified",
        "partial",
        "clarify",
        "unable_to_verify",
        "official_route",
        "blocked",
        "unavailable",
    ]
    answer: str
    language: str = "en"
    release_id: str | None = None
    provider_mode: str = "mock"
    is_mock_fixture: bool = False
    claims: list[VerifiedClaim] = Field(default_factory=list)
    citations: list[VerifiedCitation] = Field(default_factory=list)
    comparison_table: list[dict] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    official_route: dict | None = None
    route_used: str | None = None
    cache_hit: bool = False


async def verify_proposed_claims(
    db: AsyncSession,
    proposed: list[ProposedClaim],
    now: datetime | None = None,
    query: str = "",
    original_query: str = "",
    intent: str = "info",
) -> tuple[list[VerifiedClaim], list[VerifiedCitation], list[str]]:
    """
    Verify every proposed claim against authoritative DB facts, freshness, revocations,
    anti-echo quality gate, intent-evidence applicability, and non-numeric entailment.
    Returns (verified_claims, resolved_citations, rejected_reasons).
    """
    current = now or datetime.now(tz=UTC)
    stale_cutoff = current - timedelta(hours=STALE_AFTER_HOURS)

    verified_claims: list[VerifiedClaim] = []
    citations_by_id: dict[str, VerifiedCitation] = {}
    rejected_reasons: list[str] = []

    for claim in proposed:
        if (query and is_query_echo(claim.statement, query)) or (
            original_query and is_query_echo(claim.statement, original_query)
        ):
            rejected_reasons.append(f"{claim.claim_id}: query_echo")
            continue
        if _INTERNAL_FILENAME_RE.search(claim.statement or ""):
            rejected_reasons.append(f"{claim.claim_id}: internal_filename_leak")
            continue

        claim_ok = True
        claim_citations: list[VerifiedCitation] = []

        for ev_id in claim.evidence_ids:
            # 1. Check global revocation for evidence_id
            rev_ev = (
                await db.execute(
                    select(Revocation).where(
                        Revocation.target_type == "evidence_id",
                        Revocation.target_id == ev_id,
                    )
                )
            ).scalar_one_or_none()
            if rev_ev is not None:
                claim_ok = False
                rejected_reasons.append(f"{claim.claim_id}: evidence {ev_id} is revoked")
                break

            # 2. Resolve banking_fact + document_version
            fact = (
                await db.execute(
                    select(BankingFact).where(BankingFact.evidence_id == ev_id)
                )
            ).scalar_one_or_none()
            if fact is None or fact.review_verdict != "approved":
                claim_ok = False
                rejected_reasons.append(f"{claim.claim_id}: evidence {ev_id} missing or unapproved")
                break

            doc = (
                await db.execute(
                    select(DocumentVersion).where(DocumentVersion.source_id == fact.source_id)
                )
            ).scalar_one_or_none()
            if doc is None:
                claim_ok = False
                rejected_reasons.append(f"{claim.claim_id}: source {fact.source_id} not found")
                break

            # 3. Check global revocation for source_id
            rev_src = (
                await db.execute(
                    select(Revocation).where(
                        Revocation.target_type == "source_id",
                        Revocation.target_id == doc.source_id,
                    )
                )
            ).scalar_one_or_none()
            if rev_src is not None:
                claim_ok = False
                rejected_reasons.append(f"{claim.claim_id}: source {doc.source_id} is revoked")
                break

            # 4. Freshness (>24h stale) and effective date checks
            checked_at = doc.last_checked_at
            if checked_at.tzinfo is None:
                checked_at = checked_at.replace(tzinfo=UTC)
            if checked_at < stale_cutoff:
                claim_ok = False
                rejected_reasons.append(f"{claim.claim_id}: source {doc.source_id} is stale (>24h)")
                break

            if fact.effective_to is not None:
                eff_to = (
                    fact.effective_to
                    if fact.effective_to.tzinfo is not None
                    else fact.effective_to.replace(tzinfo=UTC)
                )
                if eff_to < current:
                    claim_ok = False
                    rejected_reasons.append(f"{claim.claim_id}: fact {ev_id} expired")
                    break

            # 5. Deterministic product variant, numeric value, unit, and periodicity checks
            if claim.product_variant and claim.product_variant.lower() != fact.product_variant.lower():
                claim_ok = False
                rejected_reasons.append(
                    f"{claim.claim_id}: product variant mismatch ({claim.product_variant} != {fact.product_variant})"
                )
                break
            if claim.numeric_value and claim.numeric_value.strip() != fact.normalized_value.strip():
                claim_ok = False
                rejected_reasons.append(
                    f"{claim.claim_id}: value mismatch ({claim.numeric_value} != {fact.normalized_value})"
                )
                break
            if claim.unit and fact.unit and claim.unit.lower() != fact.unit.lower():
                claim_ok = False
                rejected_reasons.append(
                    f"{claim.claim_id}: unit mismatch ({claim.unit} != {fact.unit})"
                )
                break
            if claim.periodicity and fact.periodicity and claim.periodicity.lower() != fact.periodicity.lower():
                claim_ok = False
                rejected_reasons.append(
                    f"{claim.claim_id}: periodicity mismatch ({claim.periodicity} != {fact.periodicity})"
                )
                break
            if not claim.numeric_value and not verify_nonnumeric_entailment(claim.statement, fact.exact_excerpt):
                claim_ok = False
                rejected_reasons.append(f"{claim.claim_id}: unsupported_nonnumeric_claim")
                break
            if intent in ("account_opening", "account_opening_procedure", "documents_required"):
                is_generic_tc = "general_tc" in (fact.source_id or "").lower() or "general_tc" in (fact.product_variant or "").lower()
                if is_generic_tc and not _PROCEDURAL_KYC_RE.search(f"{claim.statement} {fact.exact_excerpt}"):
                    claim_ok = False
                    rejected_reasons.append(f"{claim.claim_id}: irrelevant_generic_tc")
                    break

            claim_citations.append(
                VerifiedCitation(
                    evidence_id=ev_id,
                    source_id=doc.source_id,
                    title=doc.title,
                    canonical_url=doc.canonical_url,
                    exact_excerpt=fact.exact_excerpt,
                    last_checked_at=checked_at.isoformat(),
                )
            )

        if claim_ok and claim_citations:
            verified_claims.append(
                VerifiedClaim(
                    claim_id=claim.claim_id,
                    statement=claim.statement,
                    evidence_ids=claim.evidence_ids,
                )
            )
            for cit in claim_citations:
                citations_by_id[cit.evidence_id] = cit

    return verified_claims, list(citations_by_id.values()), rejected_reasons


_OUT_SECRET_PATTERNS = [
    re.compile(r"\b\d{4}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b"),
    re.compile(r"\b(sk-|ghp_|AKIA)[A-Za-z0-9_\-]{8,}\b"),
]


def scan_output_for_secrets(text: str) -> bool:
    """Return True if output is clean; False if potential PII/secret leaked."""
    return not any(p.search(text or "") for p in _OUT_SECRET_PATTERNS)


_INTERNAL_FILENAME_RE = re.compile(r"[0-9a-f]{12,32}_|\(Pag[:)]", re.I)
_PROCEDURAL_KYC_RE = re.compile(
    r"\b(?:kyc|pan\s*card|aadhaar|video\s*kyc|identity\s*proof|address\s*proof|biometric|ovd|form\s*60|"
    r"step\s*1|visit\s+(?:the\s+)?branch|online\s+application)\b",
    re.I,
)

_ECHO_STOPWORDS = frozenset({
    "hello", "hi", "hey", "namaste", "how", "can", "i", "create", "open", "new",
    "what", "is", "are", "the", "a", "an", "in", "of", "for", "to", "my", "me",
    "please", "tell", "about", "do", "does", "need", "au", "bank", "ayo",
    "small", "finance", "savings", "account", "mein", "kaise", "kya", "hai",
    "you", "will", "should", "could", "would", "walk", "through", "follow",
    "procedure", "process", "steps", "step", "banking", "details", "information",
})


def is_query_echo(statement: str, query: str) -> bool:
    """Return True if *statement* substantially repeats/echoes *query* without factual substance."""
    s_clean = re.sub(r"[^\w\u0900-\u097F\s]", " ", (statement or "").lower()).strip()
    q_clean = re.sub(r"[^\w\u0900-\u097F\s]", " ", (query or "").lower()).strip()
    if not s_clean or not q_clean:
        return True
    if s_clean in q_clean or q_clean in s_clean:
        return True
    s_toks = [t for t in s_clean.split() if len(t) > 1]
    q_toks = [t for t in q_clean.split() if len(t) > 1]
    if not s_toks or not q_toks:
        return False
    s_set, q_set = set(s_toks), set(q_toks)
    novel_tokens = s_set - q_set - _ECHO_STOPWORDS
    overlap = len(s_set & q_set) / max(1, len(s_set))
    if len(s_toks) <= 12 and overlap >= 0.65 and len(novel_tokens) < 3:
        return True
    return overlap >= 0.65 and len(novel_tokens) < 3


def verify_nonnumeric_entailment(statement: str, excerpt: str) -> bool:
    """Conservative lexical-overlap entailment check for non-numeric claims."""
    stmt_toks = {w for w in re.findall(r"[\w\u0900-\u097F]+", statement.lower()) if len(w) > 2}
    exc_toks = {w for w in re.findall(r"[\w\u0900-\u097F]+", excerpt.lower()) if len(w) > 2}
    if not stmt_toks:
        return False
    overlap = len(stmt_toks & exc_toks) / len(stmt_toks)
    return overlap >= 0.30


async def revalidate_cached_response(
    db: AsyncSession,
    cached: DiscoveryResponse,
    active_release_id: str,
    now: datetime | None = None,
) -> bool:
    """
    Recheck release match, freshness (<=24h), approval, and global revocation
    before returning a cached banking answer.
    """
    if cached.release_id != active_release_id:
        return False
    if cached.status not in ("verified", "partial") or cached.is_mock_fixture:
        return False
    if not cached.citations or not cached.claims:
        return False

    current = now or datetime.now(tz=UTC)
    stale_cutoff = current - timedelta(hours=STALE_AFTER_HOURS)

    for cit in cached.citations:
        rev = (
            await db.execute(
                select(Revocation).where(
                    (
                        (Revocation.target_type == "evidence_id")
                        & (Revocation.target_id == cit.evidence_id)
                    )
                    | (
                        (Revocation.target_type == "source_id")
                        & (Revocation.target_id == cit.source_id)
                    )
                    | (
                        (Revocation.target_type == "canonical_url")
                        & (Revocation.target_id == cit.canonical_url)
                    )
                )
            )
        ).scalar_one_or_none()
        if rev is not None:
            return False

        fact = (
            await db.execute(
                select(BankingFact).where(BankingFact.evidence_id == cit.evidence_id)
            )
        ).scalar_one_or_none()
        if fact is None or fact.review_verdict != "approved":
            return False
        if fact.effective_to is not None:
            eff_to = fact.effective_to if fact.effective_to.tzinfo else fact.effective_to.replace(tzinfo=UTC)
            if eff_to < current:
                return False

        doc = (
            await db.execute(
                select(DocumentVersion).where(DocumentVersion.source_id == fact.source_id)
            )
        ).scalar_one_or_none()
        if doc is None:
            return False
        checked_at = doc.last_checked_at if doc.last_checked_at.tzinfo else doc.last_checked_at.replace(tzinfo=UTC)
        if checked_at < stale_cutoff:
            return False

    return True
