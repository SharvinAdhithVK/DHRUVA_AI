"""P08 Widget, Loader, CSP, and Bundle Security Verification Tests."""

from pathlib import Path

_FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"


def test_loader_host_demo_and_csp():
    loader = (_FRONTEND_DIR / "public" / "dhruva-loader.v1.js").read_text(encoding="utf-8")
    assert len(loader.encode("utf-8")) < 5120
    assert "data-allowed-hosts" in loader
    assert 'setAttribute("allow", "microphone")' in loader
    assert 'setAttribute("sandbox"' in loader
    assert "event.origin" in loader

    demo = (_FRONTEND_DIR / "public" / "host-demo.html").read_text(encoding="utf-8")
    assert "DHRUVA AI hackathon prototype" in demo
    assert "dhruva-loader.v1.js" in demo

    nginx = (_FRONTEND_DIR / "nginx.conf").read_text(encoding="utf-8")
    assert "frame-ancestors" in nginx
    assert "frame-ancestors *" not in nginx


def test_widget_source_has_no_xss_or_jarvis_or_secrets():
    src = (_FRONTEND_DIR / "src" / "pages" / "WidgetDiscovery.tsx").read_text(encoding="utf-8")
    assert "dangerouslySetInnerHTML" not in src
    assert "JARVIS" not in src
    assert "DHRUVA AI hackathon prototype" in src

    dist_dir = _FRONTEND_DIR / "dist"
    if dist_dir.is_dir():
        for js_file in (dist_dir / "assets").glob("*.js"):
            content = js_file.read_text(encoding="utf-8", errors="ignore")
            for forbidden in ("sk-", "AKIA", "LLM_API_KEY", "ollama-local"):
                assert forbidden not in content
