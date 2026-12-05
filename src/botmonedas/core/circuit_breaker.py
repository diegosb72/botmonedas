"""Circuit breaker del mercado (regla n.º 3).

Estados: CLOSED (operando) -> OPEN (parada total) -> HALF_OPEN (una sonda
tras el cooldown) -> CLOSED si la sonda funciona.

Disparadores:
- ``failure_threshold`` (3) fallos de búsqueda seguidos de cualquier tipo.
- Inmediato ante 458 (captcha) o 494 (mercado bloqueado): no son errores
  transitorios, insistir solo empeora la situación de la cuenta.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from enum import StrEnum

from botmonedas.config import CIRCUIT_BREAKER_COOLDOWN_SECONDS, CIRCUIT_BREAKER_FAILURE_THRESHOLD
from botmonedas.core.logging import get_logger

log = get_logger(__name__)


class BreakerState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitOpenError(RuntimeError):
    """El breaker está abierto: no se debe emitir ninguna petición."""

    def __init__(self, retry_after_seconds: float, reason: str) -> None:
        super().__init__(
            f"Circuit breaker abierto ({reason}); reintentar en {retry_after_seconds:.0f}s"
        )
        self.retry_after_seconds = retry_after_seconds
        self.reason = reason


# Tipos de error que abren el breaker al instante (sin esperar al umbral).
IMMEDIATE_TRIP_KINDS: frozenset[str] = frozenset({"captcha", "market_blocked"})


class CircuitBreaker:
    """Breaker en memoria del proceso worker (el estado persistente de
    pausa/captcha vive en Postgres vía ``store.BotState``)."""

    def __init__(
        self,
        failure_threshold: int = CIRCUIT_BREAKER_FAILURE_THRESHOLD,
        cooldown_seconds: int = CIRCUIT_BREAKER_COOLDOWN_SECONDS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._threshold = failure_threshold
        self._cooldown = cooldown_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._state = BreakerState.CLOSED
        self._consecutive_failures = 0
        self._opened_at: float | None = None
        self._reason = ""

    @property
    def state(self) -> BreakerState:
        with self._lock:
            return self._state

    @property
    def consecutive_failures(self) -> int:
        with self._lock:
            return self._consecutive_failures

    @property
    def reason(self) -> str:
        with self._lock:
            return self._reason

    def allow_request(self) -> None:
        """Lanza CircuitOpenError si el breaker no permite peticiones."""
        with self._lock:
            if self._state is BreakerState.OPEN and self._opened_at is not None:
                elapsed = self._clock() - self._opened_at
                if elapsed >= self._cooldown:
                    self._state = BreakerState.HALF_OPEN
                    log.warning(
                        "Circuit breaker a half-open (sonda permitida)",
                        extra={"extra_fields": {"reason": self._reason}},
                    )
                    return
                raise CircuitOpenError(self._cooldown - elapsed, self._reason)
            # CLOSED y HALF_OPEN (sonda) permiten pasar.

    def record_success(self) -> None:
        """Un éxito resetea el contador y cierra el breaker."""
        with self._lock:
            if self._state is not BreakerState.CLOSED:
                log.info("Circuit breaker cerrado tras sonda satisfactoria")
            self._state = BreakerState.CLOSED
            self._consecutive_failures = 0
            self._opened_at = None
            self._reason = ""

    def record_failure(self, kind: str, detail: str = "") -> BreakerState:
        """Registra un fallo; devuelve el estado resultante."""
        with self._lock:
            self._consecutive_failures += 1
            reason = f"{kind}: {detail}" if detail else kind
            if kind in IMMEDIATE_TRIP_KINDS or self._consecutive_failures >= self._threshold:
                self._state = BreakerState.OPEN
                self._opened_at = self._clock()
                self._reason = reason
                log.error(
                    "Circuit breaker ABIERTO: parada total del mercado",
                    extra={
                        "extra_fields": {
                            "reason": reason,
                            "failures": self._consecutive_failures,
                            "cooldown_s": self._cooldown,
                        }
                    },
                )
            return self._state

    def trip(self, reason: str) -> None:
        """Apertura manual (p. ej. desde el dashboard o un parseo inválido)."""
        with self._lock:
            self._state = BreakerState.OPEN
            self._opened_at = self._clock()
            self._reason = reason

    def reset(self) -> None:
        """Reseteo por acción del operador (botón 'resume' del dashboard)."""
        with self._lock:
            self._state = BreakerState.CLOSED
            self._consecutive_failures = 0
            self._opened_at = None
            self._reason = ""
