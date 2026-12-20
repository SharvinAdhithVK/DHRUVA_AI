"""P09 Voice Input hardening tests: size cap, malformed audio, temp cleanup, credential block, HI/Hinglish."""

from pathlib import Path

from app.core.config import settings


def test_voice_limits_cleanup_and_policy(client, monkeypatch):
    sess = client.post("/api/v1/session").json()["session_token"]
    headers = {"X-Dhruva-Session": sess}
    tmp_dir = Path(settings.AUDIO_TMP_DIR)

    # 1. Too large (> MAX_AUDIO_BYTES) -> 413
    oversized = b"0" * (settings.MAX_AUDIO_BYTES + 10)
    r_big = client.post(
        "/api/v1/voice/transcribe",
        headers=headers,
        files={"file": ("big.webm", oversized, "audio/webm")},
    )
    assert r_big.status_code == 413

    # 2. Malformed audio -> 400 and temp file cleaned up
    r_bad = client.post(
        "/api/v1/voice/transcribe",
        headers=headers,
        files={"file": ("corrupt.webm", b"CORRUPT_AUDIO_BYTES", "audio/webm")},
    )
    assert r_bad.status_code == 400
    assert list(tmp_dir.glob("*.webm")) == []

    # 3. Synthetic credential spoken in transcript -> blocked (400)
    from app.api import voice as voice_mod

    monkeypatch.setattr(settings, "MODEL_PROVIDER", "local_openai_compat")
    monkeypatch.setattr(voice_mod, "_probe_duration_seconds", lambda _p: 5.0)
    monkeypatch.setattr(
        voice_mod.asr_service,
        "transcribe_file",
        lambda _p, language=None: {"text": "My OTP: 482910", "language": "en"},
    )
    r_cred = client.post(
        "/api/v1/voice/transcribe",
        headers=headers,
        files={"file": ("cred.webm", b"VALID_BYTES", "audio/webm")},
    )
    assert r_cred.status_code == 400
    assert list(tmp_dir.glob("*.webm")) == []

    # 4. Hindi/Hinglish exact product/number preserved & editable
    monkeypatch.setattr(
        voice_mod.asr_service,
        "transcribe_file",
        lambda _p, language=None: {
            "text": "TEST Platinum Card annual fee 500 INR kitna hai",
            "language": "hi",
        },
    )
    r_hi = client.post(
        "/api/v1/voice/transcribe",
        headers=headers,
        files={"file": ("hi.webm", b"VALID_BYTES", "audio/webm")},
        data={"language": "hi"},
    )
    assert r_hi.status_code == 200
    body = r_hi.json()
    assert body["editable"] is True
    assert "500 INR" in body["transcript"]
    assert body["language"] == "hi"
    assert list(tmp_dir.glob("*.webm")) == []
