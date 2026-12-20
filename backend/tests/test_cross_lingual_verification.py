"""Adversarial & unit tests for cross-lingual claim verification (app/trust/translator.py)."""

import json

from app.core.config import settings
from app.trust.translator import translate_and_verify_claims, verify_translation_integrity
from app.trust.verifier import VerifiedClaim


def test_legitimate_hindi_and_hinglish_translations():
    en = "To open an AU Digital Savings Account with Video KYC, PAN Card and Aadhaar Card are mandatory, with personal loan up to Rs. 15,00,000."
    hi = "वीडियो केवाईसी के साथ AU डिजिटल बचत खाता खोलने के लिए पैन कार्ड और आधार कार्ड अनिवार्य है, और पर्सनल लोन 15,00,000 रुपये तक उपलब्ध है।"
    hg = "Video KYC ke saath AU Digital Savings Account kholne ke liye PAN Card aur Aadhaar Card zaroori hai, aur Personal Loan Rs. 15,00,000 tak milta hai."

    assert verify_translation_integrity(en, hi, "hi").valid is True
    assert verify_translation_integrity(en, hg, "hinglish").valid is True


def test_rejects_altered_and_invented_amounts():
    en = "Debit card replacement charges are Rs. 200."
    altered_hi = "डेबिट कार्ड बदलने का शुल्क 500 रुपये है।"
    invented_hi = "डेबिट कार्ड बदलने का शुल्क 200 रुपये और 50 रुपये अतिरिक्त है।"

    r1 = verify_translation_integrity(en, altered_hi, "hi")
    assert r1.valid is False
    assert "missing_or_altered_numbers" in r1.reason

    r2 = verify_translation_integrity(en, invented_hi, "hi")
    assert r2.valid is False
    assert "invented_numbers" in r2.reason


def test_rejects_omitted_condition_and_negation():
    en = "AU ivy Debit Card has no annual fee, and Video KYC is mandatory."
    dropped_neg = "AU ivy डेबिट कार्ड का वार्षिक शुल्क है और वीडियो केवाईसी अनिवार्य है।"
    dropped_mand = "AU ivy डेबिट कार्ड का कोई वार्षिक शुल्क नहीं है, और वीडियो केवाईसी विकल्प है।"

    r1 = verify_translation_integrity(en, dropped_neg, "hi")
    assert r1.valid is False
    assert "omitted_condition" in r1.reason

    r2 = verify_translation_integrity(en, dropped_mand, "hi")
    assert r2.valid is False
    assert "omitted_condition" in r2.reason


def test_rejects_wrong_product_variant_and_unsupported_additions():
    en = "Debit card replacement fee is Rs. 200."
    wrong_prod = "गोल्ड लोन का शुल्क 200 रुपये है।"
    bloated = "डेबिट कार्ड बदलने का शुल्क 200 रुपये है। " + ("यह एक अतिरिक्त असत्यापित वाक्य है जो मूल स्रोत में नहीं है। " * 5)

    r1 = verify_translation_integrity(en, wrong_prod, "hi")
    assert r1.valid is False
    assert "wrong_or_added_product_variant" in r1.reason

    r2 = verify_translation_integrity(en, bloated, "hi")
    assert r2.valid is False
    assert "length_ratio_out_of_bounds" in r2.reason


def test_fail_closed_fallback_when_translation_corrupted(monkeypatch):
    claims = [
        VerifiedClaim(
            claim_id="c1",
            statement="Debit card replacement charges are Rs. 200.",
            evidence_ids=["ev_1"],
        )
    ]
    monkeypatch.setattr(settings, "MODEL_PROVIDER", "approved_azure_openai")
    # Simulate translator corrupting the amount 200 -> 999
    monkeypatch.setattr(
        "app.trust.translator._call_azure_or_local",
        lambda _sys, _usr: json.dumps({"translations": ["डेबिट कार्ड बदलने का शुल्क 999 रुपये है।"]}),
    )

    out_claims, translated_ok, note = translate_and_verify_claims(claims, "hi")
    assert translated_ok is False
    assert out_claims[0].statement == "Debit card replacement charges are Rs. 200."
    assert note is not None and "अंग्रेजी" in note
