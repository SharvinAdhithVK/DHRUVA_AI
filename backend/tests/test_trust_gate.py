"""Unit tests for the DHRUVA AI Banking Trust Gate (HB §09)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.core.database import AsyncSessionLocal
from app.db.models import BankingFact, DocumentVersion, Revocation
from app.trust.verifier import ProposedClaim, verify_proposed_claims


@pytest.mark.asyncio
async def test_trust_gate_rejects_mismatch_stale_expired_and_revoked():
    now = datetime.now(tz=UTC)
    async with AsyncSessionLocal() as db:
        db.add_all(
            [
                DocumentVersion(
                    source_id="src_fresh",
                    canonical_url="https://example.test/fresh",
                    title="TEST Fresh Schedule",
                    content_hash="h1",
                    last_checked_at=now - timedelta(hours=2),
                    is_synthetic_test=True,
                ),
                DocumentVersion(
                    source_id="src_stale",
                    canonical_url="https://example.test/stale",
                    title="TEST Stale Schedule",
                    content_hash="h2",
                    last_checked_at=now - timedelta(hours=30),
                    is_synthetic_test=True,
                ),
                BankingFact(
                    evidence_id="ev_fee_ok",
                    source_id="src_fresh",
                    product_variant="TEST Savings Gold",
                    field_name="annual_fee",
                    normalized_value="500",
                    unit="INR",
                    periodicity="per_year",
                    exact_excerpt="TEST Savings Gold annual fee is INR 500 per year.",
                    review_verdict="approved",
                ),
                BankingFact(
                    evidence_id="ev_fee_expired",
                    source_id="src_fresh",
                    product_variant="TEST Savings Gold",
                    field_name="promo_rate",
                    normalized_value="7.0",
                    unit="percent",
                    periodicity="per_annum",
                    exact_excerpt="TEST promo rate expired yesterday.",
                    effective_to=now - timedelta(days=1),
                    review_verdict="approved",
                ),
                BankingFact(
                    evidence_id="ev_fee_stale",
                    source_id="src_stale",
                    product_variant="TEST Savings Silver",
                    field_name="annual_fee",
                    normalized_value="250",
                    unit="INR",
                    periodicity="per_year",
                    exact_excerpt="TEST Savings Silver annual fee is INR 250 per year.",
                    review_verdict="approved",
                ),
                Revocation(
                    target_type="evidence_id",
                    target_id="ev_revoked",
                    reason="Synthetic revocation test",
                ),
            ]
        )
        await db.commit()

        # 1. Valid claim passes
        ok_claims, cits, rej = await verify_proposed_claims(
            db,
            [
                ProposedClaim(
                    claim_id="c1",
                    statement="TEST Savings Gold annual fee is INR 500 per year.",
                    evidence_ids=["ev_fee_ok"],
                    product_variant="TEST Savings Gold",
                    numeric_value="500",
                    unit="INR",
                    periodicity="per_year",
                )
            ],
            now=now,
        )
        assert len(ok_claims) == 1
        assert len(cits) == 1
        assert not rej

        # 2. Wrong periodicity (per_month vs per_year) -> rejected
        # 3. Wrong variant -> rejected
        # 4. Invented evidence ID -> rejected
        # 5. Stale (>24h) -> rejected
        # 6. Expired -> rejected
        # 7. Revoked -> rejected
        bad_claims, _, reasons = await verify_proposed_claims(
            db,
            [
                ProposedClaim(
                    claim_id="c_period",
                    statement="INR 500 per month",
                    evidence_ids=["ev_fee_ok"],
                    product_variant="TEST Savings Gold",
                    numeric_value="500",
                    unit="INR",
                    periodicity="per_month",
                ),
                ProposedClaim(
                    claim_id="c_variant",
                    statement="Wrong variant",
                    evidence_ids=["ev_fee_ok"],
                    product_variant="TEST Savings Platinum",
                    numeric_value="500",
                ),
                ProposedClaim(
                    claim_id="c_invented",
                    statement="Invented ID",
                    evidence_ids=["ev_does_not_exist"],
                ),
                ProposedClaim(
                    claim_id="c_stale",
                    statement="Stale source",
                    evidence_ids=["ev_fee_stale"],
                ),
                ProposedClaim(
                    claim_id="c_expired",
                    statement="Expired fact",
                    evidence_ids=["ev_fee_expired"],
                ),
                ProposedClaim(
                    claim_id="c_revoked",
                    statement="Revoked fact",
                    evidence_ids=["ev_revoked"],
                ),
            ],
            now=now,
        )
        assert len(bad_claims) == 0
        assert len(reasons) == 6
