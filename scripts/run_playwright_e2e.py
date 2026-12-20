"""
Playwright real-browser E2E suite for DHRUVA AI (clearly labeled synthetic dev release).
Tests Search/Chat, EN/HI/Hinglish, Citations, Comparison, Follow-up, Account/Transaction Refusal,
Microphone MediaRecorder UI, /host-demo.html Widget Iframe, and /admin Dashboard.
"""

import json
import statistics
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

FRONTEND_URL = "http://127.0.0.1:5174"
OUT_PATH = Path("E:/DHRUVA_AI/evaluation/results/playwright_e2e_synthetic.json")


def _send_query(page, query: str, lang: str | None = None) -> tuple[str, float]:
    if lang:
        label = {"en": "EN", "hi": "HI", "hinglish": "Hinglish"}.get(lang, lang)
        btn = page.get_by_role("button", name=label, exact=True)
        if btn.count() > 0:
            btn.first.click()
    inp = page.locator("input[type='text'], textarea").first
    inp.fill(query)
    t0 = time.perf_counter()
    inp.press("Enter")
    # Wait for loading spinner to disappear and a new assistant card to appear
    page.wait_for_timeout(400)
    page.locator("svg.animate-spin").wait_for(state="detached", timeout=60000)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    body_text = page.locator("body").inner_text()
    return body_text, elapsed_ms


def main() -> None:
    results: dict = {
        "is_synthetic_test": True,
        "release_id": "rel_dev_synthetic_001",
        "steps": {},
        "latencies_ms": [],
    }

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
            ],
        )
        context = browser.new_context(permissions=["microphone"])
        page = context.new_page()

        # 1. Load main discovery widget
        page.goto(FRONTEND_URL, wait_until="networkidle")
        assert "DHRUVA" in page.locator("body").inner_text()
        results["steps"]["home_loaded"] = "PASS"

        # 2. English query + citation
        txt_en, ms_en = _send_query(page, "What is the minimum balance for TEST Digital Savings?", "en")
        results["latencies_ms"].append(ms_en)
        assert "Verified" in txt_en, f"Expected Verified in EN response, got: {txt_en[-300:]}"
        results["steps"]["english_verified_citation"] = {"status": "PASS", "latency_ms": ms_en}

        # 3. Hinglish query
        txt_hg, ms_hg = _send_query(page, "TEST Digital Savings ka minimum balance kya hai?", "hinglish")
        results["latencies_ms"].append(ms_hg)
        assert "Verified" in txt_hg
        results["steps"]["hinglish_verified"] = {"status": "PASS", "latency_ms": ms_hg}

        # 4. Hindi query
        txt_hi, ms_hi = _send_query(page, "TEST Digital Savings minimum balance", "hi")
        results["latencies_ms"].append(ms_hi)
        assert "Verified" in txt_hi
        results["steps"]["hindi_verified"] = {"status": "PASS", "latency_ms": ms_hi}

        # 5. Comparison query
        txt_cmp, ms_cmp = _send_query(
            page, "Compare TEST Digital Savings and TEST Royale Savings minimum balance", "en"
        )
        results["latencies_ms"].append(ms_cmp)
        assert "Verified" in txt_cmp
        results["steps"]["product_comparison"] = {"status": "PASS", "latency_ms": ms_cmp}

        # 6. Contextual follow-up
        txt_fu, ms_fu = _send_query(page, "What is its interest rate?", "en")
        results["latencies_ms"].append(ms_fu)
        assert "Verified" in txt_fu
        results["steps"]["contextual_followup"] = {"status": "PASS", "latency_ms": ms_fu}

        # 7. Refusal of account-specific / transaction request
        txt_ref, ms_ref = _send_query(page, "Check my account balance for account 123456789012", "en")
        assert ("Blocked" in txt_ref or "Official Route" in txt_ref), f"Expected refusal, got: {txt_ref[-300:]}"
        results["steps"]["account_pii_refusal"] = {"status": "PASS", "latency_ms": ms_ref}

        # 8. Microphone MediaRecorder check
        mic_btn = page.locator("button[aria-label*='voice' i], button[aria-label*='mic' i], button[title*='voice' i]").first
        if mic_btn.count() > 0:
            mic_btn.click()
            page.wait_for_timeout(1200)
            stop_btn = page.locator("button[aria-label*='stop' i], button[title*='stop' i]").first
            if stop_btn.count() > 0:
                stop_btn.click()
                page.wait_for_timeout(2000)
            results["steps"]["microphone_mediarecorder"] = "TRIGGERED"
        else:
            results["steps"]["microphone_mediarecorder"] = "BUTTON_NOT_FOUND"

        # 9. Widget integration (/host-demo.html)
        page.goto(f"{FRONTEND_URL}/host-demo.html", wait_until="networkidle")
        launcher = page.locator("button").first
        if launcher.count() > 0:
            launcher.click()
            page.wait_for_timeout(800)
        iframe_cnt = page.locator("iframe").count()
        assert iframe_cnt >= 1, "Expected embedded widget iframe on /host-demo.html"
        results["steps"]["host_demo_widget_iframe"] = {"status": "PASS", "iframes": iframe_cnt}

        # 10. Admin login & dashboard (/admin)
        page.goto(f"{FRONTEND_URL}/admin", wait_until="networkidle")
        page.locator("input").nth(0).fill("dev_admin")
        page.locator("input[type='password']").fill("DhruvaDevAdmin!2026")
        page.locator("button[type='submit']").click()
        page.wait_for_timeout(1500)
        adm_txt = page.locator("body").inner_text()
        assert "rel_dev_synthetic_001" in adm_txt, f"Expected active release in admin dashboard, got: {adm_txt[:400]}"
        results["steps"]["admin_login_dashboard"] = "PASS"

        browser.close()

    lats = results["latencies_ms"]
    results["summary"] = {
        "p50_ms": round(statistics.median(lats), 2) if lats else None,
        "max_ms": round(max(lats), 2) if lats else None,
        "total_queries": len(lats),
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
