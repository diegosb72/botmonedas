"""Rate limiter token-bucket persistente en Redis (regla n.º 2).

Diseño:
- Ventanas fijas alineadas a UTC: ``rl:searches:YYYY-MM-DDTHH`` (900/h) y
  ``rl:searches:YYYY-MM-DD`` (4500/24 h), con TTL para que se limpien solas.
- Intervalo mínimo entre búsquedas (2 s) guardando el timestamp de la
  última en ``rl:last_search_at``: sobrevive a reinicios porque vive en Redis.
- Compras: intervalo aleatorio 1.5-2.5 s entre intentos de la misma
  búsqueda (``next_buy_delay``); el worker duerme ese tiempo antes de
  reintentar una compra, nunca después de haberla ejecutado a ciegas.

El almacenamiento se abstrae tras :class:`BucketStore` para poder testear
con un fake en memoria sin levantar Redis.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

from botmonedas.config import (
    MAX_BUY_INTERVAL_SECONDS,
    MIN_BUY_INTERVAL_SECONDS,
    MIN_SEARCH_INTERVAL_SECONDS,
    SEARCHES_PER_24H_LIMIT,
    SEARCHES_PER_HOUR_LIMIT,
)
from botmonedas.core.logging import get_logger

log = get_logger(__name__)

_HOURLY_TTL_SECONDS = 3600 + 300  # +5 min de gracia sobre la ventana
_DAILY_TTL_SECONDS = 86_400 + 600


class RateLimited(RuntimeError):
    """Se ha alcanzado un límite; ``retry_after_seconds`` indica la espera."""

    def __init__(self, message: str, retry_after_seconds: float) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class BucketStore(Protocol):
    """Contrato mínimo de almacenamiento para el limiter."""

    def get(self, key: str) -> str | None: ...

    def set(self, key: str, value: str, ttl_seconds: int | None = None) -> None: ...

    def incr(self, key: str) -> int: ...

    def expire(self, key: str, ttl_seconds: int) -> bool: ...

    def ttl(self, key: str) -> int: ...


class InMemoryBucketStore:
    """Store volátil para tests y modo ``--once`` sin Redis."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._values: dict[str, str] = {}
        self._expires: dict[str, float] = {}
        self._clock = clock

    def _purge(self, key: str) -> None:
        expiry = self._expires.get(key)
        if expiry is not None and expiry <= self._clock():
            self._values.pop(key, None)
            self._expires.pop(key, None)

    def get(self, key: str) -> str | None:
        self._purge(key)
        return self._values.get(key)

    def set(self, key: str, value: str, ttl_seconds: int | None = None) -> None:
        self._values[key] = value
        if ttl_seconds is not None:
            self._expires[key] = self._clock() + ttl_seconds
        else:
            self._expires.pop(key, None)

    def incr(self, key: str) -> int:
        self._purge(key)
        new_value = int(self._values.get(key, "0")) + 1
        self._values[key] = str(new_value)
        return new_value

    def expire(self, key: str, ttl_seconds: int) -> bool:
        if key not in self._values:
            return False
        self._expires[key] = self._clock() + ttl_seconds
        return True

    def ttl(self, key: str) -> int:
        self._purge(key)
        if key not in self._values:
            return -2
        expiry = self._expires.get(key)
        if expiry is None:
            return -1
        return max(0, int(expiry - self._clock()))


class RedisBucketStore:
    """Store sobre ``redis.Redis`` (síncrono; operaciones cortas y atómicas)."""

    def __init__(self, client: object) -> None:
        self._client = client

    def get(self, key: str) -> str | None:
        value = self._client.get(key)  # type: ignore[attr-defined]
        if value is None:
            return None
        return value.decode("utf-8") if isinstance(value, bytes) else str(value)

    def set(self, key: str, value: str, ttl_seconds: int | None = None) -> None:
        if ttl_seconds is None:
            self._client.set(key, value)  # type: ignore[attr-defined]
        else:
            self._client.set(key, value, ex=ttl_seconds)  # type: ignore[attr-defined]

    def incr(self, key: str) -> int:
        return int(self._client.incr(key))  # type: ignore[attr-defined]

    def expire(self, key: str, ttl_seconds: int) -> bool:
        return bool(self._client.expire(key, ttl_seconds))  # type: ignore[attr-defined]

    def ttl(self, key: str) -> int:
        return int(self._client.ttl(key))  # type: ignore[attr-defined]


class RateLimiter:
    """Limiter global de búsquedas y compras (regla n.º 2)."""

    def __init__(
        self,
        store: BucketStore,
        clock: Callable[[], float] = time.time,
        random_uniform: Callable[[float, float], float] = random.uniform,
        per_hour_limit: int = SEARCHES_PER_HOUR_LIMIT,
        per_24h_limit: int = SEARCHES_PER_24H_LIMIT,
        min_search_interval_seconds: float = MIN_SEARCH_INTERVAL_SECONDS,
        min_buy_interval_seconds: float = MIN_BUY_INTERVAL_SECONDS,
        max_buy_interval_seconds: float = MAX_BUY_INTERVAL_SECONDS,
    ) -> None:
        self._store = store
        self._clock = clock
        self._random_uniform = random_uniform
        self._per_hour = per_hour_limit
        self._per_24h = per_24h_limit
        self._min_search_interval = min_search_interval_seconds
        self._min_buy_interval = min_buy_interval_seconds
        self._max_buy_interval = max_buy_interval_seconds

    # -- claves ------------------------------------------------------------
    @staticmethod
    def _hour_key(now: float) -> str:
        dt = datetime.fromtimestamp(now, tz=UTC)
        return f"rl:searches:{dt:%Y-%m-%dT%H}"

    @staticmethod
    def _day_key(now: float) -> str:
        dt = datetime.fromtimestamp(now, tz=UTC)
        return f"rl:searches:{dt:%Y-%m-%d}"

    # -- búsquedas ----------------------------------------------------------
    def acquire_search(self) -> None:
        """Comprueba límites y registra la búsqueda, o lanza RateLimited."""
        now = self._clock()

        last_raw = self._store.get("rl:last_search_at")
        if last_raw is not None:
            elapsed = now - float(last_raw)
            if elapsed < self._min_search_interval:
                retry = self._min_search_interval - elapsed
                raise RateLimited(
                    f"Intervalo mínimo entre búsquedas ({elapsed:.2f}s < "
                    f"{self._min_search_interval}s)",
                    retry_after_seconds=retry,
                )

        hour_key = self._hour_key(now)
        day_key = self._day_key(now)
        hour_count = int(self._store.get(hour_key) or "0")
        day_count = int(self._store.get(day_key) or "0")
        if hour_count >= self._per_hour:
            retry = float(max(self._store.ttl(hour_key), 1))
            raise RateLimited(
                f"Límite horario alcanzado ({hour_count}/{self._per_hour})",
                retry_after_seconds=retry,
            )
        if day_count >= self._per_24h:
            retry = float(max(self._store.ttl(day_key), 1))
            raise RateLimited(
                f"Límite 24h alcanzado ({day_count}/{self._per_24h})",
                retry_after_seconds=retry,
            )

        if self._store.incr(hour_key) == 1:
            self._store.expire(hour_key, _HOURLY_TTL_SECONDS)
        if self._store.incr(day_key) == 1:
            self._store.expire(day_key, _DAILY_TTL_SECONDS)
        self._store.set("rl:last_search_at", str(now))

    # -- compras ------------------------------------------------------------
    def next_buy_delay(self) -> float:
        """Espera aleatoria 1.5-2.5 s a aplicar ANTES de la siguiente compra."""
        return self._random_uniform(self._min_buy_interval, self._max_buy_interval)

    def acquire_buy(self) -> None:
        """Registra un intento de compra respetando el intervalo mínimo."""
        now = self._clock()
        last_raw = self._store.get("rl:last_buy_at")
        if last_raw is not None:
            elapsed = now - float(last_raw)
            if elapsed < self._min_buy_interval:
                raise RateLimited(
                    f"Intervalo mínimo entre compras ({elapsed:.2f}s < {self._min_buy_interval}s)",
                    retry_after_seconds=self._min_buy_interval - elapsed,
                )
        self._store.set("rl:last_buy_at", str(now))

    def usage(self) -> dict[str, int]:
        """Contadores actuales (para dashboard y logs de diagnóstico)."""
        now = self._clock()
        return {
            "searches_this_hour": int(self._store.get(self._hour_key(now)) or "0"),
            "searches_last_24h": int(self._store.get(self._day_key(now)) or "0"),
        }


def build_redis_rate_limiter(redis_url: str) -> RateLimiter:
    """RateLimiter respaldado por Redis; falla cerrado si Redis no responde.

    Si Redis está caído preferimos NO operar (fail-closed) antes que operar
    sin límites: el llamante debe capturar la excepción y parar el job.
    """
    import redis as redis_lib

    client = redis_lib.Redis.from_url(redis_url, decode_responses=True)
    client.ping()
    log.info("RateLimiter conectado a Redis", extra={"extra_fields": {"redis": redis_url}})
    return RateLimiter(RedisBucketStore(client))


# Toda la comprobación y la reserva ocurren en Redis, con su reloj, en una
# sola transacción Lua. Las claves sin caducar jamás son expulsadas por Redis.
_SLIDING_LUA = """
local now = redis.call('TIME')
local ms = now[1] * 1000 + math.floor(now[2] / 1000)
local hour, day, tx, last, seq = KEYS[1], KEYS[2], KEYS[3], KEYS[4], KEYS[5]
local hourly, daily = tonumber(ARGV[1]), tonumber(ARGV[2])
local txlimit, gap = tonumber(ARGV[3]), tonumber(ARGV[4])
local is_tx = ARGV[5] == '1'
local hourspan, dayspan = 3600000, 86400000
redis.call('ZREMRANGEBYSCORE', hour, '-inf', ms-hourspan)
redis.call('ZREMRANGEBYSCORE', day, '-inf', ms-dayspan)
redis.call('ZREMRANGEBYSCORE', tx, '-inf', ms-dayspan)
local wait = 0
local previous = tonumber(redis.call('GET', last) or '0')
wait = math.max(wait, previous + gap - ms)
local function check(key, limit, span)
  if redis.call('ZCARD', key) >= limit then
    local offset = redis.call('ZCARD', key) - limit
    local oldest = redis.call('ZRANGE', key, offset, offset, 'WITHSCORES')
    wait = math.max(wait, tonumber(oldest[2]) + span - ms)
  end
end
check(hour, hourly, hourspan)
check(day, daily, dayspan)
if is_tx then check(tx, txlimit, dayspan) end
if wait > 0 then return {0, wait} end
local id = tostring(ms) .. ':' .. tostring(redis.call('INCR', seq))
redis.call('ZADD', hour, ms, id)
redis.call('ZADD', day, ms, id)
if is_tx then redis.call('ZADD', tx, ms, id) end
redis.call('SET', last, ms, 'PX', math.max(gap, 1))
redis.call('PEXPIRE', hour, hourspan)
redis.call('PEXPIRE', day, dayspan)
if is_tx then redis.call('PEXPIRE', tx, dayspan) end
redis.call('PEXPIRE', seq, dayspan)
return {1, 0}
"""


class BudgetExhausted(RuntimeError):
    """Presupuesto agotado; espera mínima antes de volver a intentar."""

    def __init__(self, retry_after_seconds: float) -> None:
        self.retry_after_seconds = retry_after_seconds
        super().__init__(f"Presupuesto agotado; esperar {retry_after_seconds:.3f} s")


class SlidingWindowLimiter:
    """Reservas atómicas en Redis; aislado del cliente de mercado M0."""

    def __init__(
        self,
        client: object,
        *,
        hourly: int = 700,
        daily: int = 2500,
        transactions_daily: int = 100,
        gap_seconds: float = 2.0,
        jitter_min_seconds: float = 0.0,
        jitter_max_seconds: float = 0.5,
        prefix: str = "botmonedas:budget",
    ) -> None:
        if min(hourly, daily, transactions_daily) <= 0 or gap_seconds < 2:
            raise ValueError("límites inválidos o gap inferior al mínimo de seguridad")
        if not 0 <= jitter_min_seconds <= jitter_max_seconds:
            raise ValueError("jitter inválido")
        self._client = client
        self._hourly = hourly
        self._daily = daily
        self._tx = transactions_daily
        self._gap = gap_seconds
        self._jitter_min = jitter_min_seconds
        self._jitter_max = jitter_max_seconds
        self._keys = [f"{prefix}:{suffix}" for suffix in ("hour", "day", "tx", "last", "seq")]

    def acquire(self, *, transaction: bool = False) -> float:
        """Reserva permiso o falla cerrado; devuelve jitter a aplicar por el llamante."""
        result = self._client.eval(  # type: ignore[attr-defined]
            _SLIDING_LUA,
            len(self._keys),
            *self._keys,
            self._hourly,
            self._daily,
            self._tx,
            int(self._gap * 1000),
            int(transaction),
        )
        if int(result[0]) != 1:
            raise BudgetExhausted(int(result[1]) / 1000)
        return random.uniform(self._jitter_min, self._jitter_max)
