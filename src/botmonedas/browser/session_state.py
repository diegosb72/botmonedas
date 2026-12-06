"""Estado de sesión: no inferir autenticación solo por 200 o por URL."""

from enum import StrEnum


class SessionState(StrEnum):
    UNKNOWN = "unknown"
    AUTHENTICATED = "authenticated"
    EXPIRED = "expired"
    CAPTCHA = "captcha"
    LOCKED = "locked"
    BLOCKED = "blocked"


def classify(status_code: int, url: str) -> SessionState:
    """Clasifica solo códigos conocidos; TODO: validar ruta y respuesta real."""
    # No hay evidencia de ruta, 200 autenticado ni código de cuenta bloqueada.
    del url
    return {401: SessionState.EXPIRED, 458: SessionState.CAPTCHA, 494: SessionState.LOCKED}.get(
        status_code, SessionState.UNKNOWN
    )


class SessionStateStore:
    """Estado persistente; un estado grave requiere reset manual para salir."""

    def __init__(self, client: object, key: str = "botmonedas:session-state") -> None:
        self.client = client
        self.key = key

    def get(self) -> SessionState:
        value = self.client.get(self.key)  # type: ignore[attr-defined]
        if value is None:
            return SessionState.UNKNOWN
        return SessionState(value.decode() if isinstance(value, bytes) else value)

    def transition(self, state: SessionState) -> None:
        script = """
local current = redis.call('GET', KEYS[1])
if current == 'expired' or current == 'captcha' or current == 'locked' or current == 'blocked' then
  return 0
end
redis.call('SET', KEYS[1], ARGV[1])
return 1
"""
        result = self.client.eval(script, 1, self.key, state.value)  # type: ignore[attr-defined]
        if not result:
            raise ValueError("Estado bloqueado: requiere reset manual")

    def reset(self) -> None:
        self.client.set(self.key, SessionState.UNKNOWN.value)  # type: ignore[attr-defined]
