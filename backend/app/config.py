from pathlib import Path
import os

from dotenv import load_dotenv

# Load variables from a project-root .env if present. Every setting below still
# falls back to a sensible default when the var is absent, so the app runs with
# no .env at all.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")


def _env_bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


BACKEND_DIR = PROJECT_ROOT / "backend"
DATA_DIR = BACKEND_DIR / "data"
DB_PATH = Path(os.getenv("VOXTURN_DB_PATH", DATA_DIR / "voxturn.db"))
UPLOAD_DIR = DATA_DIR / "uploads"
RESPONSE_AUDIO_DIR = DATA_DIR / "responses"

# Source Excel for the order seeder (override in .env). Default points at the
# sample file location used during development.
EXCEL_DATA_PATH = Path(
    os.getenv("EXCEL_DATA_PATH", str(PROJECT_ROOT / "backend" / "data" / "orders.xlsx"))
)
# When true, the backend seeds the DB from EXCEL_DATA_PATH on startup if empty.
SEED_ON_STARTUP = _env_bool("SEED_ON_STARTUP", False)

# Logging: daily-rotating files, separate dirs for backend and frontend.
LOG_DIR = Path(os.getenv("LOG_DIR", str(PROJECT_ROOT / "logs")))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

# CORS origins for the React frontend (comma-separated).
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost:3000").split(",")
    if origin.strip()
]

# Phase 3 telephony: greeting WAV mounted into the FreeSWITCH container.
TELEPHONY_SOUNDS_DIR = Path(
    os.getenv("TELEPHONY_SOUNDS_DIR", str(PROJECT_ROOT / "telephony" / "sounds"))
)
# Shared dir between the backend (host) and the FreeSWITCH container: the Lua IVR
# writes each recorded turn here and the backend writes the reply WAV back here.
# Avoids needing curl/multipart inside the (busybox) FreeSWITCH image.
TELEPHONY_SHARED_DIR = Path(
    os.getenv("TELEPHONY_SHARED_DIR", str(PROJECT_ROOT / "telephony" / "shared"))
)
TELEPHONY_GREETING_PATH = TELEPHONY_SOUNDS_DIR / "greeting_en.wav"
TELEPHONY_GREETING_TEXT = os.getenv(
    "TELEPHONY_GREETING_TEXT",
    "Thank you for calling Voxturn customer support. I'm your virtual assistant, "
    "and I'm here to help you track your order. After the beep, please tell me your "
    "order I D, or ask your question, and I'll look that up for you right away.",
)

# LLM (Gemma 3 1B Q4 served by llama.cpp's OpenAI-compatible server by default).
LLAMA_BASE_URL = os.getenv("LLAMA_BASE_URL", "http://localhost:8080/v1").rstrip("/")
LLAMA_MODEL = os.getenv("LLAMA_MODEL", "gemma-3-1b-it")
LLM_TEMPERATURE = _env_float("LLM_TEMPERATURE", 0.2)
# Short, spoken replies — keeps CPU generation fast enough for a live phone turn.
LLM_MAX_TOKENS = _env_int("LLM_MAX_TOKENS", 128)
LLM_TIMEOUT = _env_int("LLM_TIMEOUT", 30)
# Whether the agentic loop is enabled. When the LLM is unreachable the chat layer
# automatically falls back to the rule-based pipeline regardless of this flag.
AGENT_ENABLED = _env_bool("AGENT_ENABLED", True)
# Cap tool-call iterations low so a small CPU model can't run away (grounded order
# queries answer in a single pass and don't use the loop at all).
AGENT_MAX_STEPS = _env_int("AGENT_MAX_STEPS", 2)

WHISPER_MODEL_SIZE = os.getenv("WHISPER_MODEL_SIZE", "small")
WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "cpu")
WHISPER_COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "int8")

PIPER_BIN = os.getenv("PIPER_BIN", "piper")
PIPER_EN_MODEL_PATH = os.getenv(
    "PIPER_EN_MODEL_PATH",
    str(PROJECT_ROOT / "models" / "piper" / "en_US-lessac-medium.onnx"),
)
PIPER_EN_CONFIG_PATH = os.getenv(
    "PIPER_EN_CONFIG_PATH",
    str(PROJECT_ROOT / "models" / "piper" / "en_US-lessac-medium.onnx.json"),
)
PIPER_INDIC_MODEL_PATH = os.getenv(
    "PIPER_INDIC_MODEL_PATH",
    str(PROJECT_ROOT / "models" / "piper" / "hi_IN-pratham-medium.onnx"),
)
PIPER_INDIC_CONFIG_PATH = os.getenv(
    "PIPER_INDIC_CONFIG_PATH",
    str(PROJECT_ROOT / "models" / "piper" / "hi_IN-pratham-medium.onnx.json"),
)
PIPER_MODEL_PATH = os.getenv(
    "PIPER_MODEL_PATH",
    PIPER_INDIC_MODEL_PATH,
)
PIPER_CONFIG_PATH = os.getenv(
    "PIPER_CONFIG_PATH",
    PIPER_INDIC_CONFIG_PATH,
)

TTS_MODE = os.getenv("TTS_MODE", "auto")
