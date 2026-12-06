"""Breaker Redis persistente, sin reapertura automática."""

from __future__ import annotations

import argparse

import redis

_FAILURE_LUA = """
local count = redis.call('HINCRBY', KEYS[1], 'failures', 1)
if count >= tonumber(ARGV[1]) or ARGV[2] == '1' then
  redis.call('HSET', KEYS[1], 'open', '1', 'reason', ARGV[3])
end
return count
"""
_SUCCESS_LUA = """
if redis.call('HGET', KEYS[1], 'open') == '1' then return 0 end
redis.call('HSET', KEYS[1], 'failures', 0)
return 1
"""


class PersistentBreaker:
    """La apertura permanece hasta reset explícito, incluso al reiniciar."""

    def __init__(self, client: object, threshold: int = 3, key: str = "botmonedas:breaker") -> None:
        if threshold < 1:
            raise ValueError("threshold debe ser positivo")
        self.client = client
        self.threshold = threshold
        self.key = key

    def is_open(self) -> bool:
        value = self.client.hget(self.key, "open")  # type: ignore[attr-defined]
        return value in (b"1", "1")

    def fail(self, reason: str, *, immediate: bool = False) -> None:
        self.client.eval(  # type: ignore[attr-defined]
            _FAILURE_LUA, 1, self.key, self.threshold, int(immediate), reason
        )

    def success(self) -> None:
        self.client.eval(_SUCCESS_LUA, 1, self.key)  # type: ignore[attr-defined]

    def reset(self) -> None:
        self.client.delete(self.key)  # type: ignore[attr-defined]


def main() -> None:
    """Reset manual del breaker una vez corregida la incidencia."""
    from botmonedas.config import get_settings

    parser = argparse.ArgumentParser(description="Reset manual del breaker persistente")
    parser.add_argument("action", choices=["reset", "reset-session"])
    args = parser.parse_args()
    client = redis.Redis.from_url(get_settings().redis_url)
    if args.action == "reset-session":
        from botmonedas.browser.session_state import SessionStateStore

        SessionStateStore(client).reset()
        print("Estado de sesión a UNKNOWN; no implica autenticación.")
    else:
        PersistentBreaker(client).reset()
        print("Breaker reseteado; verifica la sesión antes de operar.")


if __name__ == "__main__":
    main()
