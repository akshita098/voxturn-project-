from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .config import WHISPER_COMPUTE_TYPE, WHISPER_DEVICE, WHISPER_MODEL_SIZE
from .database import get_connection, initialize_database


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
    )


def transcribe_audio(audio_path: str | Path) -> TranscriptionResult:
    model = _load_model()
    segments, info = model.transcribe(
        str(audio_path),
        beam_size=1,
        vad_filter=True,
        language=None,
        initial_prompt=_customer_support_prompt(),
        condition_on_previous_text=False,
    )
    text = " ".join(segment.text.strip() for segment in segments).strip()
    return TranscriptionResult(
        text=text,
        language=getattr(info, "language", None),
        duration=getattr(info, "duration", None),
    )


@lru_cache(maxsize=1)
def _customer_support_prompt() -> str:
    initialize_database()
    with get_connection() as conn:
        order_ids = [
            row["Order_ID"]
            for row in conn.execute("SELECT Order_ID FROM customer_orders ORDER BY Order_ID")
        ]

    order_text = ", ".join(order_ids[:50])
    return (
        "Customer support call for ecommerce order tracking. "
        "ग्राहक ऑर्डर ट्रैकिंग कॉल। ऑर्डर आईडी जैसे ORD50000। "
        "Important terms: order status, tracking number, delivery, shipped, delivered, cancelled, complaint. "
        "Valid order IDs include: "
        f"{order_text}. "
        "Transcribe order IDs exactly like ORD50000."
    )
