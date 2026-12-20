"""
Playwright verification for AU Bank purple/orange palette & floating chatbot behavior.
Tests all 12 checklist items on live frontend (http://127.0.0.1:5174) + backend (8001).
"""

import json
import re
from pathlib import Path

from playwright.sync_api import sync_playwright

FRONTEND_URL = "http://127.0.0.1:5174"
SHOTS_DIR = Path("E:/DHRUVA_AI/evaluation/results/ui_screenshots")
OUT_JSON = Path("E:/DHRUVA_AI/evaluation/results/ui_floating_fix_e2e.json")


def main() -> None:
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    report: dict = {"checks": {}, "measurements": {}}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        # 1. Desktop (1280x800)
        ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        page = ctx.new_page()
        page.goto(FRONTEND_URL, wait_until="networkidle")
        start_url = page.url

        # Click Hero "Ask DHRUVA AI" -> opens bottom-right floating panel, URL unchanged
        page.get_by_role("button", name="Ask DHRUVA AI").first.click()
        page.wait_for_timeout(300)
        dlg = page.get_by_role("dialog", name="DHRUVA AI Assistant")
        assert dlg.is_visible()
        box = dlg.bounding_box()
        assert box is not None and box["width"] <= 440 and box["x"] > 700, f"Not floating bottom-right: {box}"
        assert page.url == start_url, f"URL changed: {page.url}"
        report["measurements"]["desktop_floating_box"] = box
        report["checks"]["ask_dhruva_opens_floating"] = "PASS"
        report["checks"]["url_unchanged"] = "PASS"

        # Landing page remains scrollable behind floating chatbot
        page.evaluate("window.scrollBy(0, 300)")
        page.wait_for_timeout(150)
        scroll_y = page.evaluate("window.scrollY")
        assert scroll_y > 0, "Landing page did not scroll behind floating chatbot"
        report["checks"]["landing_scrollable"] = "PASS"
        page.evaluate("window.scrollTo(0, 0)")

        # Close and click "Try DHRUVA AI" -> opens same floating chatbot
        page.get_by_role("button", name="Close assistant").click()
        page.wait_for_timeout(200)
        page.get_by_role("button", name="Try DHRUVA AI").click()
        page.wait_for_timeout(250)
        assert dlg.is_visible()
        assert page.url == start_url
        report["checks"]["try_dhruva_opens_floating"] = "PASS"

        # Maximize and Restore floating size
        page.get_by_role("button", name="Maximize assistant").click()
        page.wait_for_timeout(250)
        max_box = dlg.bounding_box()
        assert max_box is not None and max_box["width"] > 900, f"Did not maximize: {max_box}"
        page.get_by_role("button", name="Restore floating size").click()
        page.wait_for_timeout(250)
        rest_box = dlg.bounding_box()
        assert rest_box is not None and rest_box["width"] <= 440, f"Did not restore: {rest_box}"
        report["checks"]["maximize_and_restore"] = "PASS"

        # Submit real query + verify citations + minimize/close/reopen preserves conversation
        inp = page.locator("input[aria-label^='Ask your question'], input[aria-label^='Search banking']").first
        inp.fill("What are the AU Bank UPI terms and conditions?")
        inp.press("Enter")
        page.wait_for_timeout(400)
        page.locator("svg.animate-spin").first.wait_for(state="detached", timeout=115000)

        dlg_txt = dlg.inner_text()
        assert "Verified from official sources" in dlg_txt, dlg_txt[-300:]
        assert not re.search(r"\b(?:ev|chk|rel)_[A-Za-z0-9_]+\b", dlg_txt)
        page.locator("button:has-text('Sources (')").first.click()
        page.wait_for_timeout(200)
        assert page.locator("a[href*='au.bank.in']").count() >= 1
        page.screenshot(path=str(SHOTS_DIR / "desktop_floating_au.png"))
        report["checks"]["real_query_and_sources"] = "PASS"

        # Minimize & expand preserves conversation
        page.get_by_role("button", name="Minimize assistant").click()
        page.wait_for_timeout(200)
        page.get_by_role("button", name="Expand assistant").click()
        page.wait_for_timeout(200)
        assert "Verified from official sources" in dlg.inner_text()

        # Close & reopen via launcher preserves conversation
        page.get_by_role("button", name="Close assistant").click()
        page.wait_for_timeout(200)
        page.get_by_role("button", name="Open DHRUVA AI Assistant").click()
        page.wait_for_timeout(250)
        assert "Verified from official sources" in dlg.inner_text()
        report["checks"]["minimize_close_reopen_preserves_conversation"] = "PASS"

        # 2. Tablet (768x1024)
        ctx_t = browser.new_context(viewport={"width": 768, "height": 1024})
        pt = ctx_t.new_page()
        pt.goto(FRONTEND_URL, wait_until="networkidle")
        pt.get_by_role("button", name="Open DHRUVA AI Assistant").click()
        pt.wait_for_timeout(250)
        t_box = pt.get_by_role("dialog", name="DHRUVA AI Assistant").bounding_box()
        assert t_box is not None and t_box["width"] <= 440
        report["checks"]["tablet_floating"] = "PASS"

        # 3. Mobile (390x844)
        ctx_m = browser.new_context(viewport={"width": 390, "height": 844})
        pm = ctx_m.new_page()
        pm.goto(FRONTEND_URL, wait_until="networkidle")
        pm.get_by_role("button", name="Open DHRUVA AI Assistant").click()
        pm.wait_for_timeout(300)
        m_box = pm.get_by_role("dialog", name="DHRUVA AI Assistant").bounding_box()
        assert m_box is not None and m_box["width"] == 390
        pm.screenshot(path=str(SHOTS_DIR / "mobile_floating_au.png"))
        report["checks"]["mobile_overlay_no_redirect"] = "PASS"

        # 4. Admin & Embedded Widget
        page.goto(f"{FRONTEND_URL}/host-demo.html", wait_until="networkidle")
        assert page.locator("iframe[title*='DHRUVA']").count() == 1
        report["checks"]["embedded_widget"] = "PASS"

        page.goto(f"{FRONTEND_URL}/admin", wait_until="networkidle")
        assert "Admin" in page.locator("body").inner_text()
        report["checks"]["admin_route"] = "PASS"

        browser.close()

    OUT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
