from __future__ import annotations

import logging
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

from .config import LOG_DIR, LOG_LEVEL

# A new log file is started each day. The active file is named e.g.
# backend.log / frontend.log; on rotation the previous day is suffixed with its
# date (backend.log.2026-06-11) so each day has its own file.
_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
_configured: dict[str, logging.Logger] = {}


def _build_logger(channel: str) -> logging.Logger:
    """Create (once) a logger writing daily-rotating files for a channel.

    `channel` is "backend" or "frontend"; each gets its own subdirectory and
    file so the two streams never mix.
    """
    logger = logging.getLogger(f"voxturn.{channel}")
    logger.setLevel(LOG_LEVEL)
    logger.propagate = False

    channel_dir = Path(LOG_DIR) / channel
    channel_dir.mkdir(parents=True, exist_ok=True)

    handler = TimedRotatingFileHandler(
        channel_dir / f"{channel}.log",
        when="midnight",
        interval=1,
        backupCount=30,
        encoding="utf-8",
        utc=False,
    )
    handler.suffix = "%Y-%m-%d"
    handler.setFormatter(logging.Formatter(_FORMAT))
    logger.addHandler(handler)

    # Mirror to console for local dev.
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter(_FORMAT))
    logger.addHandler(console)
    return logger


def get_logger(channel: str = "backend") -> logging.Logger:
    """Return the shared logger for a channel ("backend" or "frontend")."""
    if channel not in _configured:
        _configured[channel] = _build_logger(channel)
    return _configured[channel]


backend_logger = get_logger("backend")
frontend_logger = get_logger("frontend")
