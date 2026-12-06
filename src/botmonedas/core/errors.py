"""Errores tipados; AccountBlocked requiere evidencia, sin código supuesto."""


class SessionExpired(RuntimeError):
    """Sesión caducada (401)."""


class Captcha(RuntimeError):
    """Intervención manual requerida (458)."""


class MarketLocked(RuntimeError):
    """Mercado bloqueado (494)."""


class RateLimited(RuntimeError):
    """Respuesta 429/512/521; requiere backoff."""


class AccountBlocked(RuntimeError):
    """Cuenta bloqueada; TODO: identificar evidencia real, sin asumir código."""
