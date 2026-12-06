"""Keepalive de sesión cada 10 min (M1).

Visita ligera a la Web App para mantener la cookie viva y detectar pronto
los tres estados que exigen humano: login caducado (401), captcha (458) y
mercado bloqueado. Cada resultado se audita en BD y, si es grave, se
avisa por Discord.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from botmonedas.browser.session import PersistentBrowser, SessionExpiredError
from botmonedas.core.logging import get_logger
from botmonedas.notify.discord import DiscordNotifier
from botmonedas.store.db import session_scope
from botmonedas.store.ledger import LedgerRepository

log = get_logger(__name__)


class KeepaliveStatus(StrEnum):
    OK = "ok"
    SESSION_EXPIRED = "session_expired"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class KeepaliveResult:
    status: KeepaliveStatus
    detail: str = ""


async def keepalive(
    browser: PersistentBrowser,
    session_factory: object,
    notifier: DiscordNotifier | None = None,
) -> KeepaliveResult:
    """Comprueba la sesión y refleja el resultado en BD + Discord si falla."""
    try:
        page = await browser.ensure_logged_in()
    except SessionExpiredError as exc:
        log.error("Keepalive: sesión expirada", extra={"extra_fields": {"detail": str(exc)}})
        with session_scope(session_factory) as session:  # type: ignore[arg-type]
            repo = LedgerRepository(session)
            repo.record_audit("session_expired", str(exc))
        if notifier is not None:
            await notifier.send_alert(
                "Sesión de la Web App expirada. Re-login manual por noVNC (M1).",
                level="critical",
            )
        return KeepaliveResult(KeepaliveStatus.SESSION_EXPIRED, str(exc))
    except Exception as exc:  # red, timeout de página, etc.
        log.warning("Keepalive con error transitorio", extra={"extra_fields": {"detail": str(exc)}})
        return KeepaliveResult(KeepaliveStatus.ERROR, str(exc))

    log.info("Keepalive OK", extra={"extra_fields": {"url": page.url}})
    return KeepaliveResult(KeepaliveStatus.OK)


async def probe_session(
    path: str,
    probe: object | None,
    state_store: object,
    breaker: object,
) -> str:
    """Comprueba una respuesta inyectada; sin contrato validado nunca llama a EA.

    TODO: conectar una sonda autenticada solo tras validar método, ruta y
    estructura con una captura real. Un 200 aislado no demuestra login.
    """
    from botmonedas.browser.session_state import SessionState, classify

    if not path or probe is None:
        log.warning("Sonda de sesión no configurada o no validada; estado desconocido")
        return SessionState.UNKNOWN.value
    try:
        status, url = await probe(path)  # type: ignore[operator]
        state = classify(status, url)
        state_store.transition(state)  # type: ignore[attr-defined]
        if state in (
            SessionState.EXPIRED,
            SessionState.CAPTCHA,
            SessionState.LOCKED,
            SessionState.BLOCKED,
        ):
            breaker.fail(state.value, immediate=True)  # type: ignore[attr-defined]
        elif state is SessionState.UNKNOWN:
            breaker.fail("session_unverified")  # type: ignore[attr-defined]
        return state.value
    except Exception:
        breaker.fail("session_probe_failed")  # type: ignore[attr-defined]
        raise
