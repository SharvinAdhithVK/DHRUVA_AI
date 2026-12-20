"""
Playwright E2E + responsive screenshot verification for P13-V-UI01 redesign.
Tests desktop (1280x800), tablet (768x1024), mobile (390x844), standalone landing page,
floating launcher, welcome screen, minimize/expand/mute/reset, human-readable answers
(verifying zero ev_/chk_/rel_ IDs leaked in UI), embedded /host-demo.html widget, and /admin.
"""

import json
import re
from pathlib import Path

from playwright.sync_api import sync_playwright

FRONTEND_URL = "http://127.0.0.1:5174"
SHOTS_DIR = Path("E:/DHRUVA_AI/evaluation/results/ui_screenshots")
OUT_JSON = Path("E:/DHRUVA_AI/evaluation/results/ui_redesign_e2e.json")


def main() -> None:
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    report: dict = {"viewports": {}, "checks": {}}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        # 1. Desktop (1280x800)
        ctx_d = browser.new_context(viewport={"width": 1280, "height": 800})
        page = ctx_d.new_page()
        page.goto(FRONTEND_URL, wait_until="networkidle")
        assert "Banking information" in page.locator("body").inner_text()
        launcher = page.get_by_role("button", name="Open DHRUVA AI Assistant")
        assert launcher.is_visible()
        page.screenshot(path=str(SHOTS_DIR / "desktop_landing.png"))
        report["viewports"]["desktop_1280x800"] = "PASS"

        # Open launcher -> welcome screen
        launcher.click()
        page.wait_for_timeout(300)
        assert "Hello! I'm DHRUVA AI" in page.locator("body").inner_text()
        page.screenshot(path=str(SHOTS_DIR / "desktop_assistant_welcome.png"))
        report["checks"]["welcome_screen"] = "PASS"

        # Minimize & expand & mute
        page.get_by_role("button", name="Minimize assistant").click()
        page.wait_for_timeout(200)
        page.get_by_role("button", name="Expand assistant").click()
        page.wait_for_timeout(200)
        page.get_by_role("button", name="Mute voice responses").click()
        report["checks"]["minimize_expand_mute"] = "PASS"

        # Submit real AU Bank query & verify human-readable output (no ev_/chk_/rel_ IDs)
        inp = page.locator("input[aria-label^='Ask DHRUVA AI']")
        inp.fill("What are the AU Bank UPI terms and conditions?")
        inp.press("Enter")
        page.wait_for_timeout(500)
        page.locator("svg.animate-spin").first.wait_for(state="detached", timeout=115000)

        dialog_txt = page.get_by_role("dialog", name="DHRUVA AI Assistant").inner_text()
        assert "Verified from official sources" in dialog_txt, dialog_txt[-300:]
        assert not re.search(r"\b(?:ev|chk|rel)_[A-Za-z0-9_]+\b", dialog_txt), (
            f"Leaked internal ID in customer UI: {dialog_txt}"
        )
        report["checks"]["no_internal_ids_in_ui"] = "PASS"

        # Expand Sources(N) and open View excerpt
        src_btn = page.locator("button:has-text('Sources (')").first
        src_btn.click()
        page.wait_for_timeout(200)
        assert page.locator("a[href*='au.bank.in']").count() >= 1
        view_ex = page.locator("button:has-text('View excerpt')").first
        if view_ex.count() > 0:
            view_ex.click()
            page.wait_for_timeout(200)
            assert page.get_by_role("dialog", name="Official source details").is_visible()
            page.get_by_role("button", name="Close source details").click()
        page.screenshot(path=str(SHOTS_DIR / "desktop_real_answer.png"))
        report["checks"]["sources_and_excerpt_drawer"] = "PASS"

        # Account PII refusal
        inp.fill("Check my account balance for account 123456789012")
        inp.press("Enter")
        page.wait_for_timeout(1200)
        assert "Protected by privacy policy" in page.get_by_role("dialog", name="DHRUVA AI Assistant").inner_text()
        report["checks"]["privacy_refusal"] = "PASS"

        # Reset conversation -> back to welcome
        page.get_by_role("button", name="New conversation").click()
        page.wait_for_timeout(400)
        assert "Hello! I'm DHRUVA AI" in page.get_by_role("dialog", name="DHRUVA AI Assistant").inner_text()
        report["checks"]["session_reset"] = "PASS"

        # Embedded widget on /host-demo.html
        page.goto(f"{FRONTEND_URL}/host-demo.html", wait_until="networkidle")
        frame = page.frame_locator("#dhruva-ai-widget-frame")
        frame.locator("text=DHRUVA AI Assistant").wait_for(timeout=10000)
        assert frame.locator("text=Banking information, simplified.").count() == 0
        page.screenshot(path=str(SHOTS_DIR / "embedded_widget.png"))
        report["checks"]["embedded_widget_isolated"] = "PASS"

        # /admin RBAC preserved
        page.goto(f"{FRONTEND_URL}/admin", wait_until="networkidle")
        page.locator("input").nth(0).fill("dev_admin")
        page.locator("input[type='password']").fill("DhruvaDevAdmin!2026")
        page.locator("button[type='submit']").click()
        page.wait_for_timeout(1500)
        assert "rel_au_20261219_181553_57db4f" in page.locator("body").inner_text()
        report["checks"]["admin_rbac_preserved"] = "PASS"
        ctx_d.close()

        # 2. Tablet (768x1024)
        ctx_t = browser.new_context(viewport={"width": 768, "height": 1024})
        pt = ctx_t.new_page()
        pt.goto(FRONTEND_URL, wait_until="networkidle")
        assert pt.get_by_role("button", name="Open DHRUVA AI Assistant").is_visible()
        pt.screenshot(path=str(SHOTS_DIR / "tablet_landing.png"))
        report["viewports"]["tablet_768x1024"] = "PASS"
        ctx_t.close()

        # 3. Mobile (390x844)
        ctx_m = browser.new_context(viewport={"width": 390, "height": 844})
        pm = ctx_m.new_page()
        pm.goto(FRONTEND_URL, wait_until="networkidle")
        assert pm.get_by_role("button", name="Open DHRUVA AI Assistant").is_visible()
        pm.screenshot(path=str(SHOTS_DIR / "mobile_landing.png"))
        pm.get_by_role("button", name="Open DHRUVA AI Assistant").click()
        pm.wait_for_timeout(300)
        assert "Hello! I'm DHRUVA AI" in pm.locator("body").inner_text()
        pm.screenshot(path=str(SHOTS_DIR / "mobile_assistant.png"))
        report["viewports"]["mobile_390x844"] = "PASS"
        ctx_m.close()

        browser.close()

    OUT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
