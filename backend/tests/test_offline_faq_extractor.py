"""Synthetic HTML fixture tests for scripts/extract_offline_faqs.py."""

import csv
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from scripts.extract_offline_faqs import run_extraction


def test_offline_html_extractor_handles_all_patterns(tmp_path):
    wp_dir = tmp_path / "webpages"
    out_dir = tmp_path / "extracted"
    wp_dir.mkdir(parents=True)

    # 1. Valid AU Bank page with JSON-LD, <details>, aria-controls, duplicate Q, missing Q, and unsafe script
    valid_html = """<!DOCTYPE html>
<html>
<head>
  <title>Digital Savings Account | AU Small Finance Bank</title>
  <link rel="canonical" href="https://www.au.bank.in/personal-banking/savings-account/digital-savings-account">
  <script type="application/ld+json">
  {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    "mainEntity": [
      {
        "@type": "Question",
        "name": "How do I open a Digital Savings Account?",
        "acceptedAnswer": {"@type": "Answer", "text": "Start Video KYC on AU 0101 and verify Aadhaar and PAN."}
      },
      {
        "@type": "Question",
        "name": "How do I open a Digital Savings Account?",
        "acceptedAnswer": {"@type": "Answer", "text": "Short"}
      },
      {
        "@type": "Question",
        "name": "What is the dynamic FAQ without answer?",
        "acceptedAnswer": {"@type": "Answer", "text": ""}
      }
    ]
  }
  </script>
  <script>alert('xss_should_be_stripped')</script>
</head>
<body>
  <nav>Menu Home Login</nav>
  <div class="cookie-banner">Accept cookies</div>
  <details>
    <summary>Is Video KYC mandatory?</summary>
    Yes, Video KYC is required for full KYC completion of your AU Digital Savings Account.
  </details>
  <button aria-controls="ans-1" class="accordion-button">What documents are needed?</button>
  <div id="ans-1">Keep your original PAN Card and Aadhaar details ready during Video KYC.</div>
  <ol><li>Enter mobile number</li><li>Verify PAN and Aadhaar</li><li>Complete Video KYC</li></ol>
</body>
</html>"""
    (wp_dir / "valid_savings.html").write_text(valid_html, encoding="utf-8")

    # 2. Malformed HTML from an unapproved host -> must be marked uncertain_provenance
    bad_html = """<html><head><title>Fake Bank</title><link rel="canonical" href="https://evil.example.com/faq">
    <body><h3>What is interest?</h3><p>Some unverified text here for testing malformed html<div>unclosed"""
    (wp_dir / "untrusted.htm").write_text(bad_html, encoding="utf-8")

    # 3. Chrome *_files directory should be skipped
    asset_dir = wp_dir / "valid_savings_files"
    asset_dir.mkdir()
    (asset_dir / "widget.html").write_text("<html><body>Ignored frame</body></html>", encoding="utf-8")

    scope_path = _ROOT / "configs" / "approved_scope.yaml"
    summary = run_extraction(wp_dir, out_dir, scope_path)

    assert summary["saved_pages_discovered"] == 2
    assert summary["verified_scope_pages"] == 1
    assert summary["uncertain_provenance_pages"] == 1
    assert summary["complete_faq_pairs"] == 4  # 3 from valid + 1 from untrusted (flagged uncertain_provenance)
    assert summary["missing_faq_answers"] == 1

    faqs = [json.loads(line) for line in (out_dir / "extracted_faqs.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    answers_by_q = {f["question"]: f["content"] for f in faqs}
    assert "Start Video KYC on AU 0101" in answers_by_q["How do I open a Digital Savings Account?"]
    assert "Yes, Video KYC is required" in answers_by_q["Is Video KYC mandatory?"]
    assert "PAN Card" in answers_by_q["What documents are needed?"]
    assert "xss_should_be_stripped" not in (out_dir / "extracted_product_content.jsonl").read_text(encoding="utf-8")

    with (out_dir / "missing_faqs.csv").open("r", encoding="utf-8") as f:
        missing = list(csv.DictReader(f))
    assert len(missing) == 1
    assert missing[0]["faq_question"] == "What is the dynamic FAQ without answer?"
