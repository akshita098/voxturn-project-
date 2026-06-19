from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable
import shutil
import subprocess
import uuid

from .config import (
    PIPER_BIN,
    PIPER_EN_CONFIG_PATH,
    PIPER_EN_MODEL_PATH,
    PIPER_CONFIG_PATH,
    PIPER_INDIC_CONFIG_PATH,
    PIPER_INDIC_MODEL_PATH,
    PIPER_MODEL_PATH,
    RESPONSE_AUDIO_DIR,
)


@dataclass(frozen=True)
class TTSResult:
    available: bool
    audio_path: str | None
    error: str | None
    provider: str = "unknown"


def synthesize_response(text: str, language: str = "en") -> TTSResult:
    if not text.strip():
        return TTSResult(False, None, "No response text available for TTS.")

    language = _normalize_language(language)
    providers = _providers_for_language(language)
    errors: list[str] = []

    for provider_name, provider_func in providers:
        result = provider_func(text)
        if result.available:
            return result
        if result.error:
            errors.append(f"{provider_name}: {result.error}")

    return TTSResult(False, None, " | ".join(errors) or "No TTS provider available.")


def _providers_for_language(language: str) -> list[tuple[str, Callable[[str], TTSResult]]]:
    # All languages use Piper (CPU, real-time). English uses the US English
    # voice en_US-lessac-medium (PIPER_EN_*); Hindi uses hi_IN-pratham.
    return [("piper", lambda text: _synthesize_with_piper(text, language))]


def _synthesize_with_piper(text: str, language: str = "en") -> TTSResult:

    piper_bin = shutil.which(PIPER_BIN)
    if not piper_bin:
        return TTSResult(
            False,
            None,
            "Piper binary not found. Install Piper and set PIPER_BIN if needed.",
            "piper",
        )

    model_path_text, config_path_text = _piper_paths_for_language(language)

    if not model_path_text:
        return TTSResult(
            False,
            None,
            "Piper model path is not set. Provide a Piper .onnx voice model path.",
            "piper",
        )

    model_path = Path(model_path_text)
    if not model_path.exists():
        return TTSResult(False, None, f"Piper model not found: {model_path}", "piper")

    RESPONSE_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    output_path = RESPONSE_AUDIO_DIR / f"response_{uuid.uuid4().hex}.wav"

    command = [piper_bin, "--model", str(model_path), "--output_file", str(output_path)]
    if config_path_text:
        command.extend(["--config", config_path_text])

    try:
        subprocess.run(
            command,
            input=text,
            text=True,
            capture_output=True,
            check=True,
            timeout=30,
        )
    except subprocess.CalledProcessError as exc:
        return TTSResult(False, None, exc.stderr.strip() or "Piper TTS failed.", "piper")
    except subprocess.TimeoutExpired:
        return TTSResult(False, None, "Piper TTS timed out.", "piper")

    return TTSResult(True, str(output_path), None, "piper")


def _piper_paths_for_language(language: str) -> tuple[str, str]:
    if language == "en":
        return PIPER_EN_MODEL_PATH, PIPER_EN_CONFIG_PATH
    if language in {"hi", "gu", "mr"}:
        return PIPER_INDIC_MODEL_PATH, PIPER_INDIC_CONFIG_PATH
    return PIPER_MODEL_PATH, PIPER_CONFIG_PATH


def _normalize_language(language: str) -> str:
    language = (language or "en").lower()
    if language.startswith("en"):
        return "en"
    if language.startswith("hi"):
        return "hi"
    if language.startswith("gu"):
        return "gu"
    if language.startswith("mr"):
        return "mr"
    return language
