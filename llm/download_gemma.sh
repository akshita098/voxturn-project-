#!/usr/bin/env bash
# Download the Gemma 3 1B (Q4) GGUF used by the Voxturn agent into models/llm/.
#
# Defaults to the official ggml-org GGUF. Override with env vars, e.g.:
#   GEMMA_REPO=bartowski/google_gemma-3-1b-it-GGUF GEMMA_FILE=google_gemma-3-1b-it-Q4_K_M.gguf ./download_gemma.sh
#
# Note: Gemma is a gated model on Hugging Face. If the download 401/403s, accept
# the license on the model page and run `huggingface-cli login` first.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODEL_DIR="${MODEL_DIR:-$ROOT/models/llm}"
REPO="${GEMMA_REPO:-ggml-org/gemma-3-1b-it-GGUF}"
FILE="${GEMMA_FILE:-gemma-3-1b-it-Q4_K_M.gguf}"
DEST="$MODEL_DIR/$FILE"

mkdir -p "$MODEL_DIR"

if [ -f "$DEST" ]; then
  echo "Model already present: $DEST"
  exit 0
fi

echo "Downloading $REPO/$FILE -> $DEST"
URL="https://huggingface.co/$REPO/resolve/main/$FILE"
if command -v hf >/dev/null 2>&1; then
  # `hf` handles gated repos (after `hf auth login`) and resumes partial downloads.
  hf download "$REPO" "$FILE" --local-dir "$MODEL_DIR"
else
  # Public GGUFs download directly; -C - resumes a partial file.
  curl -L --fail -C - -o "$DEST" "$URL"
fi

echo "Done: $DEST"
