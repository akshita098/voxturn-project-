from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import AsyncIterator, Callable
import asyncio
import json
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


# ── Phase 4: streaming raw-PCM TTS for the real-time WebSocket path ────────────
class TTSUnavailable(RuntimeError):
    """Raised when Piper can't synthesize (binary/model missing or process error)."""


@lru_cache(maxsize=8)
def piper_sample_rate(language: str = "en") -> int:
    """Read the Piper voice's native output sample rate from its config JSON.

    Streamed raw PCM is emitted at this rate; the client is told via tts_begin so
    it can play back without server-side resampling. Both bundled voices are
    22050 Hz; we fall back to that if the config can't be read.
    """
    _, config_path = _piper_paths_for_language(_normalize_language(language))
    try:
        data = json.loads(Path(config_path).read_text())
        return int(data.get("audio", {}).get("sample_rate", 22050))
    except (OSError, ValueError, json.JSONDecodeError):
        return 22050


async def synthesize_pcm_stream(
    text: str, language: str = "en", block_bytes: int = 4096
) -> AsyncIterator[bytes]:
    """Synthesize `text` and stream raw PCM16 (mono, native rate) as it is produced.

    Used per sentence/clause by the live WS pipeline so audio starts playing
    before the whole reply is synthesized. Reuses the same voice routing as
    synthesize_response. Cancellation (barge-in) kills the Piper subprocess via
    the finally block. Raises TTSUnavailable on setup/process errors.
    """
    text = text.strip()
    if not text:
        return

    language = _normalize_language(language)
    piper_bin = shutil.which(PIPER_BIN)
    if not piper_bin:
        raise TTSUnavailable("Piper binary not found. Install Piper or set PIPER_BIN.")

    model_path_text, config_path_text = _piper_paths_for_language(language)
    if not model_path_text or not Path(model_path_text).exists():
        raise TTSUnavailable(f"Piper model not found: {model_path_text}")

    command = [piper_bin, "--model", str(model_path_text), "--output-raw"]
    if config_path_text:
        command.extend(["--config", config_path_text])

    proc = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        proc.stdin.write(text.encode("utf-8"))
        await proc.stdin.drain()
        proc.stdin.close()

        while True:
            block = await proc.stdout.read(block_bytes)
            if not block:
                break
            yield block

        await proc.wait()
        if proc.returncode not in (0, None):
            err = (await proc.stderr.read()).decode("utf-8", "replace").strip()
            raise TTSUnavailable(err or f"Piper exited with code {proc.returncode}")
    finally:
        # Barge-in / disconnect cancels this generator — make sure Piper dies.
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()
