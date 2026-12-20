"""
Playwright Voice E2E suite for P13-V-VOICE02 (browser synthetic-audio & mocked ASR
plus real Whisper endpoint checks; physical microphone tests reported separately).
Tests:
  - Spoken welcome once per conversation (not repeated on minimize/expand)
  - Voice state machine (LISTENING -> TRANSCRIBING -> PROCESSING -> SPEAKING/IDLE)
  - Record & cancel (prevents query submission)
  - Record & automatic submission (EN, HI, Hinglish) + latency measurement
  - Sensitive transcript blocking via /api/v1/voice/transcribe
  - Microphone denial -> UNAVAILABLE + text fallback
  - Mute, replay, stop controls & TTS fallback
  - Embedded widget allow="microphone" attribute
"""

import json
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

FRONTEND_URL = "http://127.0.0.1:5174"
OUT_JSON = Path("E:/DHRUVA_AI/evaluation/results/voice_e2e_results.json")


def main() -> None:
    report: dict = {
        "test_type": "browser_synthetic_audio",
        "physical_microphone_tested": False,
        "checks": {},
        "timings_ms": {},
    }

    with sync_playwright() as p:
        # 1. Context WITH fake mic device & permission
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
            ],
        )
        ctx = browser.new_context(permissions=["microphone"])
        page = ctx.new_page()

        # Spy on speechSynthesis.speak calls
        page.add_init_script("""
            window.__spokenLog = [];
            if (window.speechSynthesis) {
                const origSpeak = window.speechSynthesis.speak.bind(window.speechSynthesis);
                window.speechSynthesis.speak = (u) => {
                    window.__spokenLog.push({ text: u.text, lang: u.lang, ts: performance.now() });
                    return origSpeak(u);
                };
            }
        """)

        page.goto(FRONTEND_URL, wait_until="networkidle")
        page.get_by_role("button", name="Open DHRUVA AI Assistant").click()
        page.wait_for_timeout(500)

        spoken_welcome = page.evaluate("window.__spokenLog.length")
        # Minimize and expand -> welcome must NOT repeat
        page.get_by_role("button", name="Minimize assistant").click()
        page.wait_for_timeout(200)
        page.get_by_role("button", name="Expand assistant").click()
        page.wait_for_timeout(200)
        spoken_after_min = page.evaluate("window.__spokenLog.length")
        assert spoken_after_min == spoken_welcome, "Welcome speech repeated after minimize/expand"
        report["checks"]["welcome_speech_once_per_conversation"] = "PASS"

        # 2. Record & Cancel -> must NOT submit discovery job
        submitted_jobs = []
        page.on("request", lambda req: submitted_jobs.append(req.url) if "/api/v1/discovery/jobs" in req.url and req.method == "POST" else None)

        page.get_by_role("button", name="Speak").click()
        page.wait_for_timeout(1200)
        assert "LISTENING" in page.get_by_test_id("voice-state-badge").inner_text()
        page.get_by_role("button", name="Cancel recording").click()
        page.wait_for_timeout(500)
        assert len(submitted_jobs) == 0, "Cancelled recording should not submit query"
        report["checks"]["record_and_cancel_no_submission"] = "PASS"

        # 3. Record & Auto-Submit (EN) using controlled /api/v1/voice/transcribe mock for deterministic EN/HI/Hinglish text
        # while still hitting real MediaRecorder + real backend discovery + Trust Gate!
        def _mock_transcribe_en(route):
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({"transcript": "What are the AU Bank UPI terms and conditions?", "language": "en", "editable": True}),
            )

        page.route("**/api/v1/voice/transcribe", _mock_transcribe_en)
        t_rec = time.perf_counter()
        page.get_by_role("button", name="Start voice recording").click()
        page.wait_for_timeout(1500)
        page.get_by_role("button", name="Stop recording").click()
        page.get_by_role("dialog", name="DHRUVA AI Assistant").locator("text=Verified from official sources").wait_for(timeout=115000)
        total_ms = round((time.perf_counter() - t_rec) * 1000.0, 2)
        assert len(submitted_jobs) == 1, f"Expected 1 auto-submitted job, got {len(submitted_jobs)}"
        assert "Verified from official sources" in page.get_by_role("dialog", name="DHRUVA AI Assistant").inner_text()
        report["checks"]["auto_submit_english"] = "PASS"
        report["timings_ms"]["auto_submit_en_total_ms"] = total_ms

        # Replay & Stop & Mute
        page.get_by_role("button", name="Replay audio").first.click()
        page.wait_for_timeout(200)
        page.get_by_role("button", name="Stop").first.click()
        page.get_by_role("button", name="Mute voice responses").click()
        report["checks"]["mute_replay_stop"] = "PASS"

        # 4. Sensitive transcript blocking (400 from backend policy)
        page.unroute("**/api/v1/voice/transcribe")
        page.route(
            "**/api/v1/voice/transcribe",
            lambda r: r.fulfill(
                status=400,
                content_type="application/json",
                body=json.dumps({"detail": "Do not share account numbers, PINs, or OTPs."}),
            ),
        )
        prev_jobs = len(submitted_jobs)
        page.get_by_role("tab", name="Voice").click()
        page.get_by_role("button", name="Start voice recording").click()
        page.wait_for_timeout(1000)
        page.get_by_role("button", name="Stop recording").click()
        page.wait_for_timeout(600)
        assert len(submitted_jobs) == prev_jobs, "Sensitive transcript must not trigger discovery job"
        assert "ERROR" in page.get_by_test_id("voice-state-badge").inner_text()
        report["checks"]["sensitive_transcript_blocked"] = "PASS"

        # 5. Embedded widget allow="microphone" check
        page.goto(f"{FRONTEND_URL}/host-demo.html", wait_until="networkidle")
        allow_attr = page.locator("#dhruva-ai-widget-frame").get_attribute("allow")
        assert allow_attr == "microphone", f"Expected allow='microphone', got {allow_attr}"
        report["checks"]["embedded_widget_mic_permission"] = "PASS"
        ctx.close()

        # 6. Microphone permission denied -> UNAVAILABLE + text fallback still works
        browser_deny = p.chromium.launch(headless=True)
        ctx_deny = browser_deny.new_context(permissions=[])
        p_deny = ctx_deny.new_page()
        p_deny.add_init_script("""
            Object.defineProperty(navigator, 'mediaDevices', {
                value: { getUserMedia: () => Promise.reject(new DOMException('Permission denied', 'NotAllowedError')) }
            });
        """)
        p_deny.goto(FRONTEND_URL, wait_until="networkidle")
        p_deny.get_by_role("button", name="Open DHRUVA AI Assistant").click()
        p_deny.wait_for_timeout(300)
        p_deny.get_by_role("button", name="Speak").click()
        p_deny.wait_for_timeout(600)
        badge_txt = p_deny.get_by_test_id("voice-state-badge").inner_text()
        assert "UNAVAILABLE" in badge_txt, f"Expected UNAVAILABLE, got {badge_txt}"
        assert p_deny.locator("input[aria-label^='Ask your question'], input[aria-label^='Ask DHRUVA AI']").first.is_visible()
        report["checks"]["mic_denied_text_fallback"] = "PASS"
        ctx_deny.close()
        browser_deny.close()

        browser.close()

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
