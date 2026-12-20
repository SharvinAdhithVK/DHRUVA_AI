"""
CPU-optimized multilingual Whisper ASR service adapted from MiniALM's audio_engine.py.
Strips desktop sounddevice/librosa dependencies; preserves ffmpeg resolution and lazy loading.
"""

import logging
import os
import shutil
import threading
import warnings
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)

warnings.filterwarnings("ignore", category=UserWarning, module="whisper")
warnings.filterwarnings("ignore", category=FutureWarning)


def resolve_ffmpeg() -> str:
    """Resolve ffmpeg binary from FFMPEG_PATH or system PATH."""
    env_path = settings.FFMPEG_PATH.strip()
    if env_path:
        if os.path.isfile(env_path):
            return env_path
        if os.path.isdir(env_path):
            for name in ("ffmpeg.exe", "ffmpeg"):
                candidate = os.path.join(env_path, name)
                if os.path.isfile(candidate):
                    return candidate
        raise FileNotFoundError(
            f"FFMPEG_PATH='{env_path}' does not contain an ffmpeg executable."
        )

    which_path = shutil.which("ffmpeg")
    if which_path:
        return which_path

    raise FileNotFoundError(
        "ffmpeg executable not found. Install ffmpeg or set FFMPEG_PATH."
    )


class ASRService:
    """Lazy-loaded Whisper speech recognition service."""

    def __init__(self) -> None:
        self._model: Any = None
        self._model_name: str | None = None
        self._lock = threading.Lock()

    def _get_model(self):
        target = settings.WHISPER_MODEL or "base"
        with self._lock:
            if self._model is None or self._model_name != target:
                import whisper

                logger.info("Loading Whisper '%s' model on %s...", target, settings.WHISPER_DEVICE)
                self._model = whisper.load_model(target, device=settings.WHISPER_DEVICE)
                self._model_name = target
            return self._model

    def transcribe_file(self, audio_path: str, language: str | None = None) -> dict[str, Any]:
        """
        Transcribe an audio file using Whisper with CPU fp16=False.
        Returns {"text": str, "language": str, "segments": list}.
        """
        ffmpeg_bin = resolve_ffmpeg()
        ffmpeg_dir = os.path.dirname(ffmpeg_bin)
        if ffmpeg_dir and ffmpeg_dir not in os.environ.get("PATH", ""):
            os.environ["PATH"] = ffmpeg_dir + os.pathsep + os.environ.get("PATH", "")

        model = self._get_model()
        norm_lang = (language or "").strip().lower()
        kwargs: dict[str, Any] = {
            "fp16": False,
            "task": "transcribe",
            "initial_prompt": (
                "AU Small Finance Bank, AU Bank, savings account, fixed deposit, FD, RD, "
                "credit card, debit card, schedule of charges, KYC, UPI, NEFT, RTGS."
            ),
        }
        # Whisper supports ISO-639-1 codes ('en', 'hi'); 'hinglish' / 'auto' must use auto-detect
        # so natural Hindi-English code-switching is preserved without failing or forcing translation.
        if norm_lang in ("en", "hi"):
            kwargs["language"] = norm_lang

        with self._lock:
            result = model.transcribe(audio_path, **kwargs)
        text = (result.get("text") or "").strip()
        detected_lang = (
            "hinglish"
            if norm_lang == "hinglish"
            else (result.get("language") or (norm_lang if norm_lang in ("en", "hi") else "en"))
        )
        segments = [
            {
                "start": float(seg.get("start", 0.0)),
                "end": float(seg.get("end", 0.0)),
                "text": (seg.get("text") or "").strip(),
            }
            for seg in result.get("segments", [])
        ]
        return {"text": text, "language": detected_lang, "segments": segments}


asr_service = ASRService()
