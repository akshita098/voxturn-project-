from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import List, Tuple

import numpy as np

from .config import (
    VAD_MIN_SPEECH_MS,
    VAD_PREROLL_MS,
    VAD_SILENCE_HANGOVER_MS,
    VAD_THRESHOLD,
    WS_MAX_UTTERANCE_SEC,
    WS_SAMPLE_RATE,
)

# silero-vad operates on fixed 512-sample windows at 16 kHz (32 ms each).
_WINDOW_SAMPLES = 512
_WINDOW_BYTES = _WINDOW_SAMPLES * 2  # PCM16 = 2 bytes/sample
_WINDOW_MS = _WINDOW_SAMPLES * 1000.0 / WS_SAMPLE_RATE

# Event types emitted by Endpointer.process().
SPEECH_START = "speech_start"
SPEECH_END = "speech_end"  # carries the captured utterance (float32 mono 16k)


@lru_cache(maxsize=1)
def _load_vad():
    """Load the silero-vad ONNX model once (mirrors stt_service._load_model)."""
    try:
        from silero_vad import load_silero_vad
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "silero-vad is not installed. Run: pip install -r requirements.txt"
        ) from exc
    return load_silero_vad(onnx=True)


def warm_up() -> None:
    """Pre-load the VAD model so the first live turn isn't penalized."""
    _load_vad()


def _ms_to_windows(ms: float) -> int:
    return max(1, int(round(ms / _WINDOW_MS)))


@dataclass
class _Config:
    threshold: float
    min_speech_windows: int
    hangover_windows: int
    preroll_windows: int
    max_samples: int


def _default_config() -> _Config:
    return _Config(
        threshold=VAD_THRESHOLD,
        min_speech_windows=_ms_to_windows(VAD_MIN_SPEECH_MS),
        hangover_windows=_ms_to_windows(VAD_SILENCE_HANGOVER_MS),
        preroll_windows=_ms_to_windows(VAD_PREROLL_MS),
        max_samples=int(WS_MAX_UTTERANCE_SEC * WS_SAMPLE_RATE),
    )


class Endpointer:
    """Streaming end-of-utterance detector over silero-vad windows.

    Feed it raw PCM16 (mono, 16 kHz) as it arrives; it emits SPEECH_START when a
    sustained speech onset is confirmed and SPEECH_END (with the captured
    utterance, including a short pre-roll) once trailing silence exceeds the
    hangover. Stateful and single-threaded — drive it from one place per
    connection. The same instance is reused across turns via reset().
    """

    def __init__(self) -> None:
        import torch  # local import: heavy, only needed when a live call runs

        self._torch = torch
        self._model = _load_vad()
        self._cfg = _default_config()
        self.reset()

    def reset(self) -> None:
        """Reset for a new utterance (clears buffers and silero's internal state)."""
        self._model.reset_states()
        self._tail = bytearray()  # leftover bytes that don't fill a 512 window
        self._preroll: list[np.ndarray] = []  # recent windows kept before onset
        self._utterance: list[np.ndarray] = []  # windows captured during speech
        self._in_speech = False
        self._speech_run = 0  # consecutive speech windows (onset debounce)
        self._silence_run = 0  # consecutive silence windows (hangover)

    @property
    def in_speech(self) -> bool:
        return self._in_speech

    def process(self, pcm16: bytes) -> List[Tuple[str, np.ndarray | None]]:
        """Process a chunk of PCM16 bytes and return a list of (event, payload)."""
        events: List[Tuple[str, np.ndarray | None]] = []
        self._tail.extend(pcm16)

        while len(self._tail) >= _WINDOW_BYTES:
            window_bytes = bytes(self._tail[:_WINDOW_BYTES])
            del self._tail[:_WINDOW_BYTES]
            window = (
                np.frombuffer(window_bytes, dtype="<i2").astype(np.float32) / 32768.0
            )
            self._handle_window(window, events)

        return events

    def _speech_prob(self, window: np.ndarray) -> float:
        tensor = self._torch.from_numpy(window)
        with self._torch.no_grad():
            return float(self._model(tensor, WS_SAMPLE_RATE).item())

    def _handle_window(
        self, window: np.ndarray, events: List[Tuple[str, np.ndarray | None]]
    ) -> None:
        is_speech = self._speech_prob(window) >= self._cfg.threshold

        if not self._in_speech:
            # Keep a rolling pre-roll so the first phoneme isn't clipped.
            self._preroll.append(window)
            keep = max(self._cfg.preroll_windows, self._cfg.min_speech_windows) + 1
            if len(self._preroll) > keep:
                self._preroll.pop(0)

            self._speech_run = self._speech_run + 1 if is_speech else 0
            if self._speech_run >= self._cfg.min_speech_windows:
                # Onset confirmed: seed the utterance with the pre-roll buffer.
                self._in_speech = True
                self._silence_run = 0
                self._utterance = list(self._preroll)
                self._preroll = []
                events.append((SPEECH_START, None))
            return

        # In speech: accumulate and watch for the trailing-silence hangover.
        self._utterance.append(window)
        self._silence_run = 0 if is_speech else self._silence_run + 1

        total_samples = len(self._utterance) * _WINDOW_SAMPLES
        ended = self._silence_run >= self._cfg.hangover_windows
        capped = total_samples >= self._cfg.max_samples

        if ended or capped:
            utterance = np.concatenate(self._utterance).astype(np.float32)
            self.reset()
            events.append((SPEECH_END, utterance))
