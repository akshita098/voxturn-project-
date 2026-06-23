from __future__ import annotations

from typing import Iterable, Iterator

from .config import TTS_CHUNK_CHARS

# Sentence/clause boundaries we flush on, including the Devanagari danda used by
# Hindi/Marathi. Flushing per clause lets TTS start speaking before the whole
# reply is generated.
_BOUNDARY_CHARS = ".!?;:।\n"


class SentenceChunker:
    """Accumulate streamed LLM tokens and yield speakable chunks.

    A chunk is flushed when a sentence/clause boundary is seen, or when the
    buffer grows past TTS_CHUNK_CHARS without one (so a long clause still starts
    playing). Call flush() at the end of the stream to emit the remainder.
    """

    def __init__(self, max_chars: int | None = None) -> None:
        self._buf = ""
        self._max_chars = max_chars or TTS_CHUNK_CHARS

    def add(self, token: str) -> Iterator[str]:
        if not token:
            return
        self._buf += token
        while True:
            chunk = self._take_chunk()
            if chunk is None:
                break
            if chunk.strip():
                yield chunk.strip()

    def flush(self) -> Iterator[str]:
        remainder = self._buf.strip()
        self._buf = ""
        if remainder:
            yield remainder

    def _take_chunk(self) -> str | None:
        # Prefer a real sentence/clause boundary.
        for i, ch in enumerate(self._buf):
            if ch in _BOUNDARY_CHARS:
                chunk = self._buf[: i + 1]
                self._buf = self._buf[i + 1 :]
                return chunk
        # No boundary yet: only force-flush once we exceed the soft length cap,
        # and break at the last whitespace so we don't split mid-word.
        if len(self._buf) >= self._max_chars:
            cut = self._buf.rfind(" ", 0, self._max_chars)
            if cut <= 0:
                cut = self._max_chars
            chunk = self._buf[:cut]
            self._buf = self._buf[cut:]
            return chunk
        return None


def chunk_text(text: str) -> Iterator[str]:
    """Split a complete (non-streamed) reply into the same speakable chunks.

    Used for the rule-based fallback path, which produces the whole reply at once
    but still benefits from per-sentence TTS.
    """
    chunker = SentenceChunker()
    yield from chunker.add(text)
    yield from chunker.flush()


def chunks_from_tokens(tokens: Iterable[str]) -> Iterator[str]:
    chunker = SentenceChunker()
    for token in tokens:
        yield from chunker.add(token)
    yield from chunker.flush()
