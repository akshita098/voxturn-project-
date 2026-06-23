from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import asyncio
import contextlib
import uuid

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from .chat_service import handle_chat_stream
from .config import WS_EXECUTOR_WORKERS
from .live_session import LiveSession, LiveState
from .logger import get_logger
from .stt_service import transcribe_pcm
from .tts_service import TTSUnavailable, piper_sample_rate, synthesize_pcm_stream
from .vad_service import SPEECH_END, SPEECH_START

log = get_logger("backend")

router = APIRouter()

# CPU-bound STT + VAD inference runs here so the event loop is never blocked.
# A single worker serializes whisper across connections and bounds CPU use.
_executor = ThreadPoolExecutor(max_workers=max(1, WS_EXECUTOR_WORKERS))


async def _send_json(ws: WebSocket, payload: dict) -> None:
    with contextlib.suppress(Exception):
        await ws.send_json(payload)


async def _set_state(ws: WebSocket, session: LiveSession, state: LiveState) -> None:
    session.state = state
    await _send_json(ws, {"type": "state", "state": state.value})


@router.websocket("/ws/voice")
async def voice_ws(ws: WebSocket) -> None:
    """Real-time voice: PCM16 in -> VAD endpointing -> STT -> streaming reply -> TTS PCM out.

    Wire protocol:
      client -> server: binary PCM16 LE mono 16 kHz frames; JSON control
                        ({"type":"start"|"stop"|"barge_in", ...}).
      server -> client: JSON control (state, final_transcript, token, tts_begin,
                        cancel, turn_end, error) + binary PCM16 TTS frames.
    """
    await ws.accept()
    session_id = ws.query_params.get("session_id") or f"live-{uuid.uuid4().hex}"
    session = LiveSession(session_id)
    log.info("ws/voice connected: session=%s", session_id)
    await _send_json(ws, {"type": "state", "state": session.state.value})

    try:
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                break
            data = message.get("bytes")
            if data is not None:
                await _on_audio(ws, session, data)
                continue
            text = message.get("text")
            if text is not None:
                await _on_control(ws, session, text)
    except WebSocketDisconnect:
        pass
    finally:
        await _cancel_turn(session)
        log.info("ws/voice disconnected: session=%s", session_id)


async def _on_control(ws: WebSocket, session: LiveSession, text: str) -> None:
    import json

    try:
        msg = json.loads(text)
    except (ValueError, TypeError):
        return
    mtype = msg.get("type")
    if mtype == "start":
        # Let the client pin a session id (multi-turn memory key).
        if msg.get("session_id"):
            session.session_id = str(msg["session_id"])
    elif mtype == "barge_in":
        if session.state in (LiveState.THINKING, LiveState.SPEAKING):
            await _barge_in(ws, session)
    elif mtype == "stop":
        await _cancel_turn(session)
        await _to_listening(ws, session)


async def _on_audio(ws: WebSocket, session: LiveSession, data: bytes) -> None:
    # Ignore mic audio while transcribing (STT owns the executor) or mid-cancel.
    if session.state in (LiveState.TRANSCRIBING, LiveState.INTERRUPTED):
        return

    loop = asyncio.get_running_loop()
    events = await loop.run_in_executor(_executor, session.endpointer.process, data)

    for event, payload in events:
        if event == SPEECH_START:
            # Speech onset while the agent is thinking/speaking = barge-in.
            if session.state in (LiveState.THINKING, LiveState.SPEAKING):
                await _barge_in(ws, session)
        elif event == SPEECH_END:
            # End of an utterance while listening -> run a turn on it.
            if session.state == LiveState.LISTENING and session.turn_task is None:
                session.turn_task = asyncio.create_task(_run_turn(ws, session, payload))


async def _barge_in(ws: WebSocket, session: LiveSession) -> None:
    """Caller interrupted: cancel the in-flight turn and flush client playback.

    The endpointer is NOT reset — it is already mid-utterance from the speech that
    triggered the barge-in, so that utterance is captured as the next turn.
    """
    session.state = LiveState.INTERRUPTED
    log.info("barge-in: session=%s", session.session_id)
    await _cancel_turn(session)
    await _send_json(ws, {"type": "cancel"})
    session.state = LiveState.LISTENING


async def _cancel_turn(session: LiveSession) -> None:
    task = session.turn_task
    session.turn_task = None
    if task and not task.done():
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task


async def _to_listening(ws: WebSocket, session: LiveSession) -> None:
    session.reset_endpointer()
    await _set_state(ws, session, LiveState.LISTENING)


async def _run_turn(ws: WebSocket, session: LiveSession, utterance) -> None:
    """STT -> streaming reply -> per-sentence TTS for one captured utterance.

    Runs as its own task so the receive loop keeps reading audio (needed for
    barge-in). On cancellation, the inner async generators close, which kills the
    Piper subprocess and the LLM SSE stream.
    """
    current = asyncio.current_task()
    loop = asyncio.get_running_loop()
    try:
        await _set_state(ws, session, LiveState.TRANSCRIBING)
        try:
            transcription = await loop.run_in_executor(_executor, transcribe_pcm, utterance)
        except Exception:  # noqa: BLE001 — surface as an error event, keep the call alive
            log.exception("ws STT failed")
            await _send_json(ws, {"type": "error", "detail": "stt_failed"})
            await _to_listening(ws, session)
            return

        text = (transcription.text or "").strip()
        if not text:
            await _to_listening(ws, session)
            return

        await _send_json(
            ws, {"type": "final_transcript", "text": text, "language": transcription.language}
        )
        await _set_state(ws, session, LiveState.THINKING)

        tts_language = transcription.language or "en"
        speaking_started = False

        async for event in handle_chat_stream(text, session.session_id, session.caller_phone):
            etype = event.get("type")
            if etype == "meta":
                tts_language = event.get("language") or tts_language
            elif etype == "chunk":
                chunk = event["text"]
                await _send_json(ws, {"type": "token", "text": chunk})
                if not speaking_started:
                    await _set_state(ws, session, LiveState.SPEAKING)
                    await _send_json(
                        ws,
                        {"type": "tts_begin", "sample_rate": piper_sample_rate(tts_language)},
                    )
                    speaking_started = True
                try:
                    async for pcm in synthesize_pcm_stream(chunk, tts_language):
                        await ws.send_bytes(pcm)
                except TTSUnavailable as exc:
                    log.warning("ws TTS unavailable: %s", exc)

        await _send_json(ws, {"type": "turn_end"})
        await _to_listening(ws, session)
    finally:
        # Clear our handle on normal completion; on barge-in _cancel_turn already did.
        if session.turn_task is current:
            session.turn_task = None
