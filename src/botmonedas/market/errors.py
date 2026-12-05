"""Taxonomía de errores del mercado (regla n.º 3).

Mapeo código HTTP -> acción:

- 458: captcha. Parada inmediata, aviso por Discord, intervención manual.
- 401: sesión expirada. Parada, aviso; requiere re-login por noVNC (M1).
- 494: mercado bloqueado. Parada inmediata (breaker abierto).
- 429/512/521: throttling/error de servidor. Backoff de 4-8 min.
- Parseo inválido: fail-closed, cuenta como fallo del breaker (regla n.º 4).
"""

from __future__ import annotations

import random
from enum import StrEnum

from botmonedas.config import RATE_LIMIT_BACKOFF_MAX_SECONDS, RATE_LIMIT_BACKOFF_MIN_SECONDS


class MarketErrorKind(StrEnum):
    CAPTCHA = "captcha"
    SESSION_EXPIRED = "session_expired"
    MARKET_BLOCKED = "market_blocked"
    RATE_LIMITED = "rate_limited"
    SERVER_ERROR = "server_error"
    PARSE_ERROR = "parse_error"
    TRANSPORT = "transport"
    UNKNOWN = "unknown"


# Códigos que exigen backoff aleatorio de 4-8 minutos antes de reintentar.
BACKOFF_STATUS_CODES: frozenset[int] = frozenset({429, 512, 521})

_STATUS_KIND: dict[int, MarketErrorKind] = {
    458: MarketErrorKind.CAPTCHA,
    401: MarketErrorKind.SESSION_EXPIRED,
    494: MarketErrorKind.MARKET_BLOCKED,
    429: MarketErrorKind.RATE_LIMITED,
    512: MarketErrorKind.SERVER_ERROR,
    521: MarketErrorKind.SERVER_ERROR,
}


def classify_status(status_code: int) -> MarketErrorKind:
    """Clasifica un código HTTP del mercado en un :class:`MarketErrorKind`."""
    return _STATUS_KIND.get(status_code, MarketErrorKind.UNKNOWN)


def backoff_seconds() -> float:
    """Espera aleatoria entre 4 y 8 minutos para 429/512/521."""
    return random.uniform(RATE_LIMIT_BACKOFF_MIN_SECONDS, RATE_LIMIT_BACKOFF_MAX_SECONDS)


class MarketApiError(RuntimeError):
    """Respuesta de error del mercado (status no-2xx) ya clasificada."""

    def __init__(
        self,
        status_code: int,
        message: str = "",
        retry_after_seconds: float | None = None,
    ) -> None:
        self.status_code = status_code
        self.kind = classify_status(status_code)
        self.retry_after_seconds = retry_after_seconds
        if retry_after_seconds is None and status_code in BACKOFF_STATUS_CODES:
            self.retry_after_seconds = backoff_seconds()
        super().__init__(
            f"HTTP {status_code} ({self.kind.value}){(': ' + message) if message else ''}"
        )


class ParseError(ValueError):
    """La respuesta no cumple el contrato esperado: parar, no asumir (regla n.º 4)."""


class MarketTransportError(RuntimeError):
    """Fallo de transporte al ejecutar el fetch dentro de la página (CDP/red)."""


class CaptchaRequiredError(MarketApiError):
    """Atajo semántico para HTTP 458."""

    def __init__(self, message: str = "captcha") -> None:
        super().__init__(458, message)


class SessionExpiredError(MarketApiError):
    """Atajo semántico para HTTP 401."""

    def __init__(self, message: str = "sesión expirada") -> None:
        super().__init__(401, message)
