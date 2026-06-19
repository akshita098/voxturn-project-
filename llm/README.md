# Voxturn LLM (Gemma 3 1B Q4 via llama.cpp)

The agent uses an OpenAI-compatible llama.cpp server hosting **Gemma 3 1B Q4**.
If the server isn't running, the backend automatically falls back to the
rule-based pipeline, so this is optional but recommended.

## 1. Download the model

```bash
cd llm
./download_gemma.sh        # -> ../models/llm/gemma-3-1b-it-Q4_K_M.gguf  (~0.8 GB)
```

Gemma is gated on Hugging Face. If you get a 401/403, accept the license on the
model page and run `huggingface-cli login`, or override the source:

```bash
GEMMA_REPO=bartowski/google_gemma-3-1b-it-GGUF \
GEMMA_FILE=google_gemma-3-1b-it-Q4_K_M.gguf ./download_gemma.sh
```

## 2. Run the server

**Docker (recommended — no build):**
```bash
cd llm
docker compose up          # serves http://localhost:8080/v1
```

**Native (if you built llama.cpp):**
```bash
cd llm
./run_server_native.sh
```

## 3. Point the backend at it

These are already the defaults in `.env.example`:

```bash
LLAMA_BASE_URL=http://localhost:8080/v1
LLAMA_MODEL=gemma-3-1b-it      # matches --alias passed to the server
```

## Verify

```bash
curl -s http://localhost:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"gemma-3-1b-it","messages":[{"role":"user","content":"Say hi in one word."}]}'
```

A JSON response with a `choices[0].message.content` means the agent will use the LLM.
