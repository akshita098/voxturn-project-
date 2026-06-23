from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from .config import (
    WHISPER_COMPUTE_TYPE,
    WHISPER_CPU_THREADS,
    WHISPER_DEVICE,
    WHISPER_MODEL_SIZE,
)


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    language: str | None
    duration: float | None


@lru_cache(maxsize=1)
def _load_model():
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError(
            "faster-whisper is not installed. Run: pip install -r requirements.txt"
        ) from exc

    return WhisperModel(
        WHISPER_MODEL_SIZE,
        device=WHISPER_DEVICE,
        compute_type=WHISPER_COMPUTE_TYPE,
        cpu_threads=WHISPER_CPU_THREADS,
    )


def warm_up() -> None:
    """Pre-load the Whisper model so the first live turn isn't penalized."""
    _load_model()


def transcribe_audio(audio_path: str | Path) -> TranscriptionResult:
    return _run_transcription(str(audio_path), vad_filter=True)


def transcribe_pcm(samples: "np.ndarray") -> TranscriptionResult:
    """Transcribe an in-memory PCM utterance (float32 mono 16 kHz).

    Used by the real-time WebSocket path (Phase 4): silero-vad has already
    endpointed the utterance, so whisper's own VAD is disabled here to avoid
    redundant work and over-trimming. faster-whisper accepts a numpy array
    directly, so no temp file is written.
    """
    audio = np.asarray(samples, dtype=np.float32)
    return _run_transcription(audio, vad_filter=False)


def _run_transcription(audio, vad_filter: bool) -> TranscriptionResult:
    model = _load_model()
    segments, info = model.transcribe(
        audio,
        beam_size=1,
        vad_filter=vad_filter,
        language=None,
        initial_prompt=_customer_support_prompt(),
        condition_on_previous_text=False,
        # Suppress the "ID ID ID…" / repeated-token hallucination Whisper produces
        # on quiet or noisy phone audio, and drop near-silent clips instead of
        # inventing words.
        no_repeat_ngram_size=3,
        no_speech_threshold=0.6,
        compression_ratio_threshold=2.0,
    )
    text = " ".join(segment.text.strip() for segment in segments).strip()
    return TranscriptionResult(
        text=text,
        language=getattr(info, "language", None),
        duration=getattr(info, "duration", None),
    )


@lru_cache(maxsize=1)
def _customer_support_prompt() -> str:
    # Keep the prompt short. Listing every order ID biased Whisper into repeating
    # "ORD"/"ID" tokens ("Order ID ID ID…") on quiet audio; a concise hint plus the
    # fuzzy/trailing-digit matcher (intent_service) recover real IDs reliably.
    return (
        "Customer support call for e-commerce order tracking. "
        "Order IDs are the letters ORD followed by exactly five digits, like ORD50007. "
        "Transcribe digits exactly as spoken; do not add, repeat, or drop any digit."
    )
