from __future__ import annotations

from enum import Enum
import asyncio

from .vad_service import Endpointer


class LiveState(str, Enum):
    """Per-connection state for the real-time voice WebSocket (Phase 4)."""

    LISTENING = "LISTENING"  # waiting for / capturing caller speech
    TRANSCRIBING = "TRANSCRIBING"  # utterance endpointed, running STT
    THINKING = "THINKING"  # STT done, generating the reply
    SPEAKING = "SPEAKING"  # streaming TTS audio back (barge-in watched here)
    INTERRUPTED = "INTERRUPTED"  # barge-in detected; cancelling the current turn


class LiveSession:
    """Holds the mutable state for one live voice connection.

    Owns the VAD endpointer (reused across turns), the current FSM state, and the
    in-flight turn task so barge-in / disconnect can cancel it. Orchestration
    lives in ws_router; this is just the state container.
    """

    def __init__(self, session_id: str, caller_phone: str | None = None) -> None:
        self.session_id = session_id
        self.caller_phone = caller_phone
        self.state = LiveState.LISTENING
        self.endpointer = Endpointer()
        # The asyncio task running the STT -> LLM -> TTS pipeline for the
        # current turn. Cancelled on barge-in or disconnect.
        self.turn_task: asyncio.Task | None = None

    @property
    def is_speaking(self) -> bool:
        return self.state == LiveState.SPEAKING

    def reset_endpointer(self) -> None:
        self.endpointer.reset()
