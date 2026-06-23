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

# Last-resort prompt if TTS itself fails (the normal "didn't catch that" re-prompt
# is generated dynamically and counts toward the Order-ID attempts; see chat_service).
_FALLBACK_TEXT = "I'm sorry, I didn't quite catch that. Could you please say that again?"
FALLBACK_PATH = TELEPHONY_SOUNDS_DIR / "didnt_catch_en.wav"

# Played by the IVR right after recording, while the backend processes the turn,
# so the caller hears a response immediately instead of dead air. A set of short,
# generic "please wait" phrases (the IVR picks one at random each turn) so the
# caller doesn't hear the same line repeatedly. Generic on purpose — the IVR can't
# know turn-type before processing, so these fit any turn.
_FILLER_TEXTS = [
    "One moment please.",
    "Let me take a look.",
    "Just a second.",
    "Okay, let me check that.",
]
FILLER_PATHS = [
    TELEPHONY_SOUNDS_DIR / f"filler_en_{i + 1}.wav" for i in range(len(_FILLER_TEXTS))
]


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
    for path, text in zip(FILLER_PATHS, _FILLER_TEXTS):
        _generate_if_missing(path, text)


def _generate_if_missing(target: Path, text: str) -> None:
    if target.exists():
        return
    result = synthesize_response(text, "en")
    if result.available and result.audio_path:
        shutil.copyfile(result.audio_path, target)
