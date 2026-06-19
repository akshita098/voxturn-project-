# Voxturn Phase 2 - Voice MVP

Phase 1 implements:

```text
Excel DB -> intent detection -> order lookup -> LLM-style response
```

Phase 2 adds:

```text
Audio file -> faster-whisper STT -> Phase 1 chat logic -> Piper TTS response WAV
```

## Architecture

```text
Backend (FastAPI, /backend)      Frontend (React + Vite, /frontend)
  ├─ agentic chat (Gemma 3 1B via llama.cpp, tool-calling loop)
  │    └─ falls back to rule-based pipeline when the LLM is down
  ├─ tools: order lookup (real) + ticketing/email/refund/transfer (stubs)
  ├─ STT (faster-whisper) · TTS (Piper) · telephony (FreeSWITCH)
  └─ SQLite DB · daily-rotating logs (logs/backend, logs/frontend)
```

All configuration is read from a root `.env` (see `.env.example`); every variable
has a code default in [config.py](backend/app/config.py), so it runs with no `.env`.

## Setup

```bash
cd /home/ubuntu/Documents/Voxturn
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # optional — edit paths/keys as needed
```

## Seed order data (Excel → SQLite)

The seeder reads `EXCEL_DATA_PATH` from `.env` (or pass a path explicitly):

```bash
python -m backend.app.seeder                       # uses EXCEL_DATA_PATH
python -m backend.app.seeder /path/to/orders.xlsx  # explicit override
```

Set `SEED_ON_STARTUP=true` to auto-seed an empty DB when the backend boots.
This creates `backend/data/voxturn.db`.

## LLM (agentic mode)

Conversations run through an agentic tool-calling loop backed by **Gemma 3 1B Q4**
served by llama.cpp's OpenAI-compatible server:

```bash
./llama-server -m gemma-3-1b-it-Q4_K_M.gguf -c 4096 --port 8080
# config defaults: LLAMA_BASE_URL=http://localhost:8080/v1  LLAMA_MODEL=gemma-3-1b-it
```

If the LLM is unreachable the backend automatically falls back to the deterministic
rule-based pipeline, so chat/voice still work without it.

## Frontend (React)

```bash
cd frontend && npm install && npm run dev     # http://localhost:5173
```

See [frontend/README.md](frontend/README.md). Chat + Dashboard views; client logs are
forwarded to the backend and written to `logs/frontend/`.

## Run API

```bash
uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
```

## Test

```bash
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"Mera order ORD50000 ka status batao"}'
```

## Test Voice MVP

```bash
curl -X POST http://localhost:8000/voice-chat \
  -F "file=@audio_samples/What is the delivery.wav"
```

The response includes:

```text
transcription.text
chat.intent
chat.order
chat.response
tts.audio_url
```

Download or play the generated response audio:

```bash
curl http://localhost:8000/audio/<response-file-name>.wav --output response.wav
```

## TTS Provider Routing

TTS is **Piper-only** — fast (<1 s), real-time, CPU, open-source:

```text
English (en)    -> Piper  (US English voice: models/piper/en_US-lessac-medium.onnx)
everything else -> Piper  (Hindi uses hi_IN-pratham-medium)
```

- **English (US)** → Piper `en_US-lessac-medium` — US English accent, real-time on CPU.
- **Hindi** → Piper `hi_IN-pratham-medium`.

No GPU needed at runtime; inference is pure CPU.

Optional environment variables:

```bash
export TTS_MODE=auto                                          # auto | piper
export PIPER_EN_MODEL_PATH=/path/to/en_US-lessac-medium.onnx       # swap the English voice
export PIPER_EN_CONFIG_PATH=/path/to/en_US-lessac-medium.onnx.json
```

## Phase 3 — Phone MVP (FreeSWITCH)

Turn-based voice IVR over SIP. A caller dials in, FreeSWITCH records each
utterance and POSTs it to the backend `/telephony/turn` endpoint, then plays the
spoken reply. It reuses the Phase 2 pipeline (STT → chat → Piper TTS).

```text
Softphone --SIP--> FreeSWITCH (Docker) --HTTP--> backend /telephony/turn --> reply WAV
```

**1. Start the backend** (generates the greeting WAV into `telephony/sounds/`):

```bash
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
```

**2. Start FreeSWITCH:**

```bash
cd telephony
docker compose up
```

> The FreeSWITCH image is busybox-based (no curl). The IVR exchanges audio with
> the backend via the mounted `telephony/shared/` dir + a plain-HTTP GET, so no
> image build is needed.

**3. Register a softphone** (Linphone/Zoiper) to this host:

```text
user: 1000   password: voxturn1234   domain: <your-host-ip>   port: 5070
```

FreeSWITCH's internal SIP profile runs on **port 5070** (not the default 5060),
so a softphone running on the same machine doesn't collide with it. Register the
account against `<your-host-ip>:5070`. Find your host IP with `hostname -I`.

> The custom `telephony/conf/vars.xml` sets a fixed password (`voxturn1234`), binds
> to the LAN IP (no STUN), and uses port 5070. The `internal-ipv6`, `external`, and
> SignalWire cert errors in the FreeSWITCH log are harmless for a LAN softphone test.

**4. Dial `6000`** — hear the greeting, speak (e.g. "order 50001 ka status batao"),
hear the reply, continue the conversation, then hang up.

> The IVR is on extension **6000**. FreeSWITCH's vanilla `default.xml` reserves
> 5000/6000-range numbers for demo apps, so `telephony/conf/default.xml` replaces
> that whole dialplan context with just our IVR to avoid the conflict.

Quick endpoint smoke-test without telephony:

```bash
curl -s -F file=@"audio_samples/What is the delivery.wav" \
  http://127.0.0.1:8000/telephony/turn -o /tmp/reply.wav -D -
```

The Lua IVR, dialplan, and Docker setup live under [telephony/](telephony/).

## Optional Llama

If you run `llama.cpp` server, set:

```bash
export LLAMA_BASE_URL=http://localhost:8080/v1
export LLAMA_MODEL=local-llama
```

Without Llama, the MVP still works using rule-based intent detection and templated responses.
