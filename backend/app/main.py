from __future__ import annotations

from pathlib import Path
from typing import Any
import shutil
import time
import uuid

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .analytics_service import conversation_logs, dashboard_summary
from .chat_service import handle_chat
from .config import CORS_ORIGINS, SEED_ON_STARTUP, TELEPHONY_SHARED_DIR, UPLOAD_DIR
from .database import initialize_database
from .import_orders import import_orders
from .logger import get_logger
from .order_service import get_order_by_order_id, get_orders_by_phone
from .seeder import seed_if_empty
from .telephony_service import FALLBACK_PATH, ensure_telephony_prompts
from .voice_service import handle_voice_chat, process_voice_turn, response_audio_path
from .ws_router import router as ws_router

log = get_logger("backend")
frontend_log = get_logger("frontend")

app = FastAPI(title="Voxturn Customer Support")

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Transcript", "X-Intent", "X-Language"],
)

# Phase 4: real-time streaming voice over WebSocket (/ws/voice).
app.include_router(ws_router)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    session_id: str | None = None


class ImportRequest(BaseModel):
    excel_path: str


class ClientLog(BaseModel):
    level: str = "info"
    message: str
    context: dict[str, Any] | None = None


@app.on_event("startup")
def startup() -> None:
    initialize_database()
    if SEED_ON_STARTUP:
        seed_if_empty()
    ensure_telephony_prompts()
    _prewarm_models()
    log.info("Voxturn backend started.")


def _prewarm_models() -> None:
    """Load the STT and VAD models at startup so the first live turn (/ws/voice)
    isn't penalized by lazy model loading. Best-effort: never block startup."""
    try:
        from .stt_service import warm_up as warm_stt
        from .vad_service import warm_up as warm_vad

        warm_stt()
        warm_vad()
        log.info("Pre-warmed STT + VAD models.")
    except Exception as exc:  # noqa: BLE001 — startup must not fail on warmup
        log.warning("Model pre-warm skipped: %s", exc)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/")
def root() -> dict[str, Any]:
    return {
        "message": "Voxturn Customer Support is running",
        "endpoints": {
            "health": "GET /health",
            "chat": "POST /chat",
            "voice_chat": "POST /voice-chat",
            "telephony_turn": "POST /telephony/turn",
            "audio": "GET /audio/{filename}",
            "import": "POST /import",
            "order_by_id": "GET /orders/{order_id}",
            "orders_by_phone": "GET /orders?phone=9876543210",
            "dashboard": "GET /api/dashboard",
            "logs": "GET /api/conversations",
            "client_log": "POST /api/log",
            "docs": "GET /docs",
        },
    }


@app.post("/import")
def import_excel(request: ImportRequest) -> dict[str, Any]:
    path = Path(request.excel_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Excel file not found: {path}")
    count = import_orders(path)
    return {"imported_rows": count}


@app.post("/chat")
def chat(request: ChatRequest) -> dict[str, Any]:
    return handle_chat(request.message, session_id=request.session_id)


@app.post("/voice-chat")
async def voice_chat(file: UploadFile = File(...)) -> dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Audio file is required")
    try:
        return await handle_voice_chat(file)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/telephony/turn")
async def telephony_turn(
    file: UploadFile = File(...),
    caller: str | None = Query(default=None),
    session_id: str | None = Query(default=None),
) -> FileResponse:
    """One telephony turn: caller audio in -> spoken reply WAV out.

    Used by the FreeSWITCH Lua IVR (Phase 3). `caller` is the SIP caller-id number
    and `session_id` is the call UUID (multi-turn memory). Returns the reply WAV
    bytes directly so the dialplan can save and play it in one curl.
    """
    if not file.filename:
        raise HTTPException(status_code=400, detail="Audio file is required")
    try:
        result = process_voice_turn(
            await _save_telephony_upload(file), session_id=session_id, caller_phone=caller
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    tts_path = result.get("tts_path")
    if not tts_path or not Path(tts_path).exists():
        return FileResponse(FALLBACK_PATH, media_type="audio/x-wav", filename="reply.wav")

    transcript = result["transcription"]["text"]
    chat = result.get("chat") or {}
    headers = {
        "X-Transcript": _ascii_header(transcript),
        "X-Intent": str(chat.get("intent", "")),
        "X-Language": str(chat.get("language", "")),
    }
    return FileResponse(
        tts_path, media_type="audio/x-wav", filename="reply.wav", headers=headers
    )


async def _save_telephony_upload(file: UploadFile) -> Path:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    suffix = Path(file.filename or "turn.wav").suffix or ".wav"
    saved_path = UPLOAD_DIR / f"tel_{uuid.uuid4().hex}{suffix}"
    with saved_path.open("wb") as output:
        shutil.copyfileobj(file.file, output)
    return saved_path


def _ascii_header(value: str) -> str:
    # HTTP headers must be latin-1 safe; Hindi transcripts are not.
    return value.encode("ascii", "replace").decode("ascii")


@app.get("/telephony/turn-file")
def telephony_turn_file(
    infile: str,
    replyfile: str,
    caller: str | None = Query(default=None),
    session_id: str | None = Query(default=None),
) -> dict[str, Any]:
    """File-based telephony turn for the FreeSWITCH Lua IVR (Phase 3).

    The IVR records the caller turn to the shared dir and calls this over plain
    HTTP GET. We read `infile` from the shared dir, run the pipeline, and write the
    reply WAV to `replyfile` in the same dir for the IVR to play. Names are reduced
    to basenames to prevent path traversal.
    """
    in_path = TELEPHONY_SHARED_DIR / Path(infile).name
    reply_path = TELEPHONY_SHARED_DIR / Path(replyfile).name
    log.info("telephony turn: in=%s caller=%s session=%s", in_path.name, caller, session_id)

    if not in_path.exists():
        raise HTTPException(status_code=404, detail=f"Input audio not found: {in_path.name}")

    started = time.monotonic()
    try:
        result = process_voice_turn(in_path, session_id=session_id, caller_phone=caller)
    except RuntimeError as exc:
        # Never leave the caller with silence: write the fallback prompt and return.
        shutil.copyfile(FALLBACK_PATH, reply_path)
        log.warning("telephony turn failed (%s) -> fallback reply written", exc)
        return {"reply_file": reply_path.name, "transcript": "", "fallback": True, "error": str(exc)}

    tts_path = result.get("tts_path")
    source = tts_path if (tts_path and Path(tts_path).exists()) else FALLBACK_PATH
    shutil.copyfile(source, reply_path)

    chat = result.get("chat") or {}
    elapsed = round(time.monotonic() - started, 1)
    transcript = result["transcription"]["text"]
    log.info(
        "telephony turn done in %ss: transcript=%r intent=%s mode=%s fallback=%s reply=%s",
        elapsed, transcript, chat.get("intent"), chat.get("mode"),
        source == FALLBACK_PATH, reply_path.name,
    )
    return {
        "reply_file": reply_path.name,
        "transcript": transcript,
        "intent": chat.get("intent"),
        "language": chat.get("language"),
        "mode": chat.get("mode"),
        "elapsed_sec": elapsed,
        "fallback": source == FALLBACK_PATH,
    }


@app.get("/audio/{filename}")
def audio(filename: str) -> FileResponse:
    path = response_audio_path(filename)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Audio file not found")
    return FileResponse(path, media_type="audio/wav", filename=filename)


@app.get("/orders/{order_id}")
def order_by_id(order_id: str) -> dict[str, Any]:
    order = get_order_by_order_id(order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order


@app.get("/orders")
def orders_by_phone(phone: str) -> dict[str, Any]:
    return {"orders": get_orders_by_phone(phone)}


# ── Analytics / dashboard (read APIs consumed by the React frontend) ──────────
@app.get("/api/dashboard")
def dashboard() -> dict[str, Any]:
    return dashboard_summary()


@app.get("/api/conversations")
def conversations(limit: int = Query(default=50, ge=1, le=500)) -> dict[str, Any]:
    return {"conversations": conversation_logs(limit)}


# ── Frontend logging: React posts client logs, written to the frontend log file ─
@app.post("/api/log")
def client_log(entry: ClientLog) -> dict[str, str]:
    level = entry.level.lower()
    msg = f"{entry.message} | context={entry.context}" if entry.context else entry.message
    logfn = getattr(frontend_log, level, frontend_log.info)
    logfn(msg)
    return {"status": "logged"}
