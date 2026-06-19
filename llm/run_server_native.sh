#!/usr/bin/env bash
# Run a native llama.cpp server (if you have llama-server installed instead of
# using Docker). Build llama.cpp from https://github.com/ggml-org/llama.cpp first.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODEL_PATH="${MODEL_PATH:-$ROOT/models/llm/gemma-3-1b-it-Q4_K_M.gguf}"

if [ ! -f "$MODEL_PATH" ]; then
  echo "Model not found: $MODEL_PATH — run ./download_gemma.sh first." >&2
  exit 1
fi

exec llama-server \
  -m "$MODEL_PATH" \
  --alias gemma-3-1b-it \
  --host 0.0.0.0 --port 8080 \
  -c 4096 --jinja
