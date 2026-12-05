"""Logging estructurado (JSON) con stdlib: logs agregables con journald/Docker."""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any


class JsonFormatter(logging.Formatter):
    """Formatea cada registro como una línea JSON (timestamp, nivel, mensaje, extra)."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, dict):
            payload.update(extra)
        if record.exc_info and record.exc_info[0] is not None:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    """Configura el logger raíz una sola vez por proceso."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)


def get_logger(name: str) -> logging.Logger:
    """Devuelve un logger con el formateo JSON aplicado por configure_logging."""
    return logging.getLogger(name)


def log_extra(logger: logging.Logger, level: int, msg: str, **fields: Any) -> None:
    """Emite un log con campos estructurados adjuntos."""
    logger.log(level, msg, extra={"extra_fields": fields})
