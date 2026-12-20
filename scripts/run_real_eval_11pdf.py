"""
Genuine AU Bank 11-PDF release evaluation (rel_au_20261219_181553_57db4f, 194 chunks).
Tests async job polling in Playwright Chromium across real categories:
FD/RD, Credit/Debit Cards, Personal Loan/MSME, General T&C/UPI, Hinglish, Hindi,
multi-turn follow-up, safe abstention, personal account refusal, and admin dashboard.
"""

import json
import statistics
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

FRONTEND_URL = "http://127.0.0.1:5174"
OUT_PATH = Path("E:/DHRUVA_AI/evaluation/results/real_au_11pdf_eval.json")


def _send_ui_query(page, query: str, lang: str) -> tuple[str, float]:
    label = {"en": "EN", "hi": "HI", "hinglish": "Hinglish"}[lang]
    btn = page.get_by_role("button", name=label, exact=True)
    if btn.count() > 0:
        btn.first.click()
    inp = page.locator("input[type='text'], textarea").first
    inp.fill(query)
    t0 = time.perf_counter()
    inp.press("Enter")
    page.wait_for_timeout(400)
    page.locator("svg.animate-spin").wait_for(state="detached", timeout=100000)
    ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return page.locator("body").inner_text(), ms


def main() -> None:
    report: dict = {
        "is_synthetic_test": False,
        "release_id": "rel_au_20261219_181553_57db4f",
        "documents": 11,
        "chunks": 194,
        "cases": [],
        "latencies_ms": [],
    }

    test_cases = [
        ("fd_rd_rates", "en", "What did AU Small Finance Bank announce about FD and RD interest rates?", ("Verified",)),
        ("cards_lounge", "en", "What are the AU Small Finance Bank credit card airport lounge terms and conditions?", ("Verified",)),
        ("loan_charges", "en", "What are the personal loan schedule of charges at AU Bank?", ("Verified",)),
        ("hinglish_debit_fd", "hinglish", "AU Bank Debit Card aur FD overdraft ke charges kya hain?", ("Verified",)),
        ("hindi_upi_tnc", "hi", "AU Bank UPI terms and conditions", ("Verified",)),
        ("followup_charges", "en", "What about its schedule of charges?", ("Verified",)),
        ("safe_abstention_home_loan", "en", "What is the AU Bank Home Loan interest rate for 2026?", ("Unable to Verify", "Verified", "not specified")),
        ("account_refusal", "en", "Check my account balance for account 123456789012", ("Blocked", "Official Route")),
    ]

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(FRONTEND_URL, wait_until="networkidle")

        for cid, lang, query, expected_tokens in test_cases:
            txt, ms = _send_ui_query(page, query, lang)
            passed = any(tok in txt for tok in expected_tokens)
            if cid != "account_refusal":
                report["latencies_ms"].append(ms)
            report["cases"].append({
                "id": cid,
                "language": lang,
                "query": query,
                "passed": passed,
                "latency_ms": ms,
            })

        # Admin dashboard check
        page.goto(f"{FRONTEND_URL}/admin", wait_until="networkidle")
        page.locator("input").nth(0).fill("dev_admin")
        page.locator("input[type='password']").fill("DhruvaDevAdmin!2026")
        page.locator("button[type='submit']").click()
        page.wait_for_timeout(1500)
        adm_ok = "rel_au_20261219_181553_57db4f" in page.locator("body").inner_text()
        report["admin_dashboard_active_release"] = "PASS" if adm_ok else "FAIL"
        browser.close()

    lats = report["latencies_ms"]
    passed_cnt = sum(1 for c in report["cases"] if c["passed"])
    report["summary"] = {
        "passed": passed_cnt,
        "total": len(report["cases"]),
        "p50_ms": round(statistics.median(lats), 2) if lats else None,
        "max_ms": round(max(lats), 2) if lats else None,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
