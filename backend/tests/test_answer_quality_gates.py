"""Regression tests for query normalization, anti-echo gate, non-numeric entailment, and guided fallbacks."""

import pytest

from app.core.database import AsyncSessionLocal
from app.providers.llm_structured import ProposedClaim
from app.retrieval.planner import build_query_plan, normalize_query
from app.trust.verifier import is_query_echo, verify_proposed_claims
from tests.test_perf04_adaptive import _seed_perf04_release


def test_conservative_normalization_and_unrelated_bank_preservation():
    q = "Hello, how can I create new savings bank account in Ayo Bank?"
    plan = build_query_plan(q)
    assert plan.original_query == q
    assert "AU Bank" in plan.normalized_query
    assert "savings account" in plan.normalized_query.lower()
    assert plan.intent == "account_opening"

    other = normalize_query("How to open savings account in HDFC Bank?")
    assert "HDFC Bank" in other
    assert "AU Bank" not in other


def test_query_echo_detection():
    q = "Hello, how can I create new savings bank account in Ayo Bank?"
    assert is_query_echo("create new savings bank account in Ayo Bank", q) is True
    assert is_query_echo("How can I create a new savings account in AU Bank?", q) is True
    assert (
        is_query_echo(
            "AU Savings Account earns 3.5% p.a. interest with monthly payout.",
            q,
        )
        is False
    )


@pytest.mark.asyncio
async def test_verifier_rejects_query_echo_and_irrelevant_citation(client):
    _, _, ev_id = await _seed_perf04_release()
    q = "Hello, how can I create new savings bank account in Ayo Bank?"
    async with AsyncSessionLocal() as db:
        echo_claim = ProposedClaim(
            claim_id="c1",
            statement="create new savings bank account in Ayo Bank",
            evidence_ids=[ev_id],
        )
        v1, _, rej1 = await verify_proposed_claims(db, [echo_claim], query=q)
        assert v1 == []
        assert any("query_echo" in r for r in rej1)

        irrelevant_claim = ProposedClaim(
            claim_id="c2",
            statement="International wire transfer fees are 25 USD per transaction.",
            evidence_ids=[ev_id],
        )
        v2, _, rej2 = await verify_proposed_claims(db, [irrelevant_claim], query=q)
        assert v2 == []
        assert any("unsupported_nonnumeric_claim" in r for r in rej2)


def test_asr_hinglish_omits_unsupported_language_code(monkeypatch, tmp_path):
    from app.services.asr_service import ASRService

    captured: list[dict] = []

    class _FakeWhisper:
        def transcribe(self, _path, **kwargs):
            captured.append(kwargs)
            return {"text": "AU Bank savings account", "language": kwargs.get("language", "hi"), "segments": []}

    svc = ASRService()
    monkeypatch.setattr(svc, "_get_model", lambda: _FakeWhisper())
    monkeypatch.setattr("app.services.asr_service.resolve_ffmpeg", lambda: "ffmpeg")
    wav = tmp_path / "t.wav"
    wav.write_bytes(b"RIFF")

    res_hi = svc.transcribe_file(str(wav), language="hi")
    res_en = svc.transcribe_file(str(wav), language="en")
    res_hg = svc.transcribe_file(str(wav), language="hinglish")

    assert captured[0]["language"] == "hi"
    assert captured[1]["language"] == "en"
    assert "language" not in captured[2]
    assert captured[2]["task"] == "transcribe"
    assert "AU Small Finance Bank" in captured[2]["initial_prompt"]
    assert res_hi["language"] == "hi"
    assert res_en["language"] == "en"
    assert res_hg["language"] == "hinglish"


def test_procedural_intent_and_paraphrase_echo_rejection():
    q = "Hi, how can I create a new savings bank account in AU bank? Could you please walk me through the procedure?"
    plan = build_query_plan(q)
    assert plan.intent == "account_opening"
    assert plan.question_type == "account_opening_procedure"

    hinglish_plan = build_query_plan("kaise ek nahi savings account mein kol saktha hun")
    assert hinglish_plan.intent == "account_opening"
    assert hinglish_plan.question_type == "account_opening_procedure"

    assert is_query_echo("create a new savings bank account in AU bank.", q) is True
    assert is_query_echo("To create a new savings account in AU Bank, you can follow the procedure.", q) is True


@pytest.mark.asyncio
async def test_verifier_rejects_internal_filename_leak(client):
    _, _, ev_id = await _seed_perf04_release()
    async with AsyncSessionLocal() as db:
        leak_claim = ProposedClaim(
            claim_id="c_leak",
            statement="AU Bank terms can be found at de27f0a43091dd9e_general_tc_latest-general-terms-conditions (Pag:).",
            evidence_ids=[ev_id],
        )
        verified, _, rej = await verify_proposed_claims(db, [leak_claim], query="What are UPI terms?")
        assert verified == []
        assert any("internal_filename_leak" in r for r in rej)
