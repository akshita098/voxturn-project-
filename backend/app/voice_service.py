from __future__ import annotations

from pathlib import Path
from typing import Any
import shutil
import uuid

from fastapi import UploadFile

from .chat_service import handle_chat, handle_no_speech
from .config import RESPONSE_AUDIO_DIR, UPLOAD_DIR
from .stt_service import transcribe_audio
from .tts_service import synthesize_response


def process_voice_turn(
    saved_path: str | Path,
    session_id: str | None = None,
    caller_phone: str | None = None,
) -> dict[str, Any]:
    """Run the STT -> chat -> TTS pipeline for one audio turn.

    Shared by the web `/voice-chat` endpoint and the telephony `/telephony/turn`
    endpoint. `session_id`/`caller_phone` enable multi-turn memory and caller-ID
    lookups for phone calls. `tts_path` is the local WAV path of the spoken reply.
    """
    transcription = transcribe_audio(saved_path)

    if not transcription.text:
        # Caller was silent. Speak a gentle re-prompt (counts toward the Order-ID
        # attempts) instead of dead air or a canned "didn't catch that".
        chat_result = handle_no_speech(
            session_id, caller_phone, transcription.language or "en"
        )
        tts_language = chat_result.get("language") or "en"
        tts_result = synthesize_response(chat_result["response"], tts_language)
        return {
            "input_audio": str(saved_path),
            "transcription": {
                "text": "",
                "language": transcription.language,
                "duration": transcription.duration,
            },
            "chat": chat_result,
            "tts_path": tts_result.audio_path,
            "tts": {
                "available": tts_result.available,
                "provider": tts_result.provider,
                "error": tts_result.error,
            },
        }

    chat_result = handle_chat(
        transcription.text, session_id=session_id, caller_phone=caller_phone
    )
    tts_language = chat_result.get("language") or transcription.language or "en"
    tts_result = synthesize_response(chat_result["response"], tts_language)

    return {
        "input_audio": str(saved_path),
        "transcription": {
            "text": transcription.text,
            "language": transcription.language,
            "duration": transcription.duration,
        },
        "chat": chat_result,
        "tts_path": tts_result.audio_path,
        "tts": {
            "available": tts_result.available,
            "provider": tts_result.provider,
            "error": tts_result.error,
        },
    }


async def handle_voice_chat(file: UploadFile) -> dict[str, Any]:
    saved_path = await _save_upload(file)
    result = process_voice_turn(saved_path)

    tts_path = result.pop("tts_path")
    audio_url = f"/audio/{Path(tts_path).name}" if tts_path else None
    result["tts"]["audio_url"] = audio_url

    return result


async def _save_upload(file: UploadFile) -> Path:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    suffix = Path(file.filename or "audio.wav").suffix or ".wav"
    saved_path = UPLOAD_DIR / f"input_{uuid.uuid4().hex}{suffix}"

    with saved_path.open("wb") as output:
        shutil.copyfileobj(file.file, output)

    return saved_path


def response_audio_path(filename: str) -> Path:
    return RESPONSE_AUDIO_DIR / filename
