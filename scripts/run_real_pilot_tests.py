"""
Real-content pilot E2E tests against the non-synthetic AU Bank release
rel_au_20261219_173125_6dc9af (3 authorized PDFs, 120 chunks).
Saves results to evaluation/results/real_au_pilot_e2e.json (separate from synthetic).
"""

import json
import statistics
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

FRONTEND_URL = "http://127.0.0.1:5174"
BACKEND_URL = "http://127.0.0.1:8001"
OUT_PATH = Path("E:/DHRUVA_AI/evaluation/results/real_au_pilot_e2e.json")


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
    page.locator("svg.animate-spin").wait_for(state="detached", timeout=95000)
    ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return page.locator("body").inner_text(), ms


def main() -> None:
    report: dict = {
        "is_synthetic_test": False,
        "release_id": "rel_au_20261219_173125_6dc9af",
        "documents": 3,
        "chunks": 120,
        "api_checks": {},
        "browser_checks": {},
        "latencies_ms": [],
    }

    with httpx.Client(timeout=70.0) as c:
        ready = c.get(f"{BACKEND_URL}/health/ready").json()
        assert ready["active_release"] == "rel_au_20261219_173125_6dc9af", ready
        report["api_checks"]["ready"] = ready

        sess = c.post(f"{BACKEND_URL}/api/v1/session").json()["session_token"]
        hdrs = {"X-Dhruva-Session": sess}

        # Out-of-corpus query (Zenith+ Credit Card not in the 3 UPI/General T&C PDFs) -> must NOT fabricate
        r_ooc = c.post(
            f"{BACKEND_URL}/api/v1/chat",
            headers=hdrs,
            json={"query": "What is the AU Bank Zenith+ Credit Card airport lounge limit?", "language": "en"},
        ).json()
        assert (
            r_ooc["status"] in ("unable_to_verify", "partial", "clarify")
            or "not specified" in r_ooc.get("answer", "").lower()
        ), r_ooc
        report["api_checks"]["out_of_corpus_rejection"] = r_ooc["status"]

        # Account-specific request -> blocked
        r_acct = c.post(
            f"{BACKEND_URL}/api/v1/chat",
            headers=hdrs,
            json={"query": "Check my account balance for account 123456789012", "language": "en"},
        ).json()
        assert r_acct["status"] == "blocked", r_acct
        report["api_checks"]["account_specific_refusal"] = r_acct["status"]

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(FRONTEND_URL, wait_until="networkidle")

        # English query on real AU Bank UPI / General T&C PDFs
        txt_en, ms_en = _send_ui_query(page, "What are the AU Bank UPI terms and conditions for customer grievance or liability?", "en")
        report["latencies_ms"].append(ms_en)
        assert "Verified" in txt_en and "Verified Sources" in txt_en, txt_en[-400:]
        # Open citation drawer to verify official au.bank.in URL
        cit_btn = page.locator("button:has-text('ev_chk_')").first
        if cit_btn.count() > 0:
            cit_btn.click()
            page.wait_for_timeout(400)
            assert page.locator("a[href*='au.bank.in']").count() >= 1
            page.keyboard.press("Escape")
            page.wait_for_timeout(200)
        report["browser_checks"]["english_real_citation"] = {"status": "PASS", "latency_ms": ms_en}

        # Hinglish query on real AU Bank UPI QR MITC PDF
        txt_hg, ms_hg = _send_ui_query(page, "AU Bank UPI QR MITC ke terms aur charges kya hain?", "hinglish")
        report["latencies_ms"].append(ms_hg)
        assert "Verified" in txt_hg, txt_hg[-400:]
        report["browser_checks"]["hinglish_real_citation"] = {"status": "PASS", "latency_ms": ms_hg}

        # Hindi query on real AU Bank General T&C PDF
        txt_hi, ms_hi = _send_ui_query(page, "AU Bank general terms and conditions account", "hi")
        report["latencies_ms"].append(ms_hi)
        assert "Verified" in txt_hi, txt_hi[-400:]
        report["browser_checks"]["hindi_real_citation"] = {"status": "PASS", "latency_ms": ms_hi}

        # Admin dashboard check showing real active release
        page.goto(f"{FRONTEND_URL}/admin", wait_until="networkidle")
        page.locator("input").nth(0).fill("dev_admin")
        page.locator("input[type='password']").fill("DhruvaDevAdmin!2026")
        page.locator("button[type='submit']").click()
        page.wait_for_timeout(1500)
        assert "rel_au_20261219_173125_6dc9af" in page.locator("body").inner_text()
        report["browser_checks"]["admin_real_release_visible"] = "PASS"

        browser.close()

    lats = report["latencies_ms"]
    report["summary"] = {
        "p50_ms": round(statistics.median(lats), 2) if lats else None,
        "max_ms": round(max(lats), 2) if lats else None,
        "total_real_queries": len(lats),
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
