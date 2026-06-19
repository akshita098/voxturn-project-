from __future__ import annotations

from pathlib import Path
import shutil

from .config import (
    TELEPHONY_GREETING_PATH,
    TELEPHONY_GREETING_TEXT,
    TELEPHONY_SHARED_DIR,
    TELEPHONY_SOUNDS_DIR,
)
from .tts_service import synthesize_response

# Spoken when STT returns no usable text for a turn.
_FALLBACK_TEXT = "Sorry, I did not catch that. Please say your order ID or question again."
FALLBACK_PATH = TELEPHONY_SOUNDS_DIR / "didnt_catch_en.wav"


def ensure_telephony_prompts() -> None:
    """Pre-generate the greeting and fallback WAVs (idempotent).

    Called on startup so FreeSWITCH can stream the greeting locally and the
    `/telephony/turn` endpoint has a ready fallback for empty transcriptions.
    Also ensures the shared exchange dir exists.
    """
    TELEPHONY_SOUNDS_DIR.mkdir(parents=True, exist_ok=True)
    TELEPHONY_SHARED_DIR.mkdir(parents=True, exist_ok=True)
    _generate_if_missing(TELEPHONY_GREETING_PATH, TELEPHONY_GREETING_TEXT)
    _generate_if_missing(FALLBACK_PATH, _FALLBACK_TEXT)


def _generate_if_missing(target: Path, text: str) -> None:
    if target.exists():
        return
    result = synthesize_response(text, "en")
    if result.available and result.audio_path:
        shutil.copyfile(result.audio_path, target)
