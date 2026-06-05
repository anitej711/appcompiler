"""Structured logging setup.

Provides a single `configure_logging()` entrypoint (called once at startup)
and a `get_logger()` helper. Supports two formats:

  - "console": human-readable, for local dev.
  - "json":    one JSON object per line, for prod/log aggregation.

Pipeline code attaches contextual fields (request_id, stage) via the `extra`
argument; the formatters surface them when present. Scaffolding only.
"""

from __future__ import annotations

import json
import logging
import sys
from typing import Any

from .config import get_settings

# Context fields the pipeline may attach via logger.info(..., extra={...}).
_CONTEXT_FIELDS = ("request_id", "stage", "latency_ms", "spec_hash")


class ConsoleFormatter(logging.Formatter):
    """Human-readable formatter that appends known context fields inline."""

    def format(self, record: logging.LogRecord) -> str:
        base = super().format(record)
        ctx = " ".join(
            f"{field}={getattr(record, field)}"
            for field in _CONTEXT_FIELDS
            if getattr(record, field, None) is not None
        )
        return f"{base} [{ctx}]" if ctx else base


class JsonFormatter(logging.Formatter):
    """Emit one JSON object per log record for structured aggregation."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for field in _CONTEXT_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging() -> None:
    """Configure the root logger from settings. Idempotent."""
    settings = get_settings()

    handler = logging.StreamHandler(sys.stdout)
    if settings.log_format == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            ConsoleFormatter(
                fmt="%(asctime)s %(levelname)-7s %(name)s | %(message)s",
                datefmt="%H:%M:%S",
            )
        )

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(settings.log_level)


def get_logger(name: str) -> logging.Logger:
    """Return a namespaced logger (e.g. get_logger(__name__))."""
    return logging.getLogger(name)
