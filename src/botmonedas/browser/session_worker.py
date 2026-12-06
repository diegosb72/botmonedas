"""M1: orquestador sin peticiones de mercado ni sonda sin validar."""

from __future__ import annotations

import asyncio
import signal

import redis
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from botmonedas.browser.keepalive import probe_session
from botmonedas.browser.session import PersistentBrowser
from botmonedas.browser.session_state import SessionState, SessionStateStore
from botmonedas.config import KEEPALIVE_INTERVAL_SECONDS, SafetySettings, get_settings
from botmonedas.core.breaker import PersistentBreaker
from botmonedas.core.logging import configure_logging, get_logger

log = get_logger(__name__)


async def run() -> None:
    """Abre el perfil; no afirma autenticación hasta validar la sonda real."""
    settings = get_settings()
    safety = SafetySettings()
    settings.browser_headless = True
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    client = redis.Redis.from_url(settings.redis_url)
    client.ping()
    state = SessionStateStore(client)
    breaker = PersistentBreaker(client, safety.breaker_failure_threshold)
    if breaker.is_open() or state.get() not in (SessionState.UNKNOWN, SessionState.AUTHENTICATED):
        raise RuntimeError("Sesión o breaker bloqueado; intervención manual requerida")
    async with PersistentBrowser(settings) as browser:
        await browser.page.goto(settings.webapp_url, wait_until="domcontentloaded")

        async def check() -> None:
            # TODO: inyectar probe real solo después de validar tráfico y respuesta.
            try:
                await probe_session(safety.ut_session_probe_path, None, state, breaker)
                if breaker.is_open():
                    stop.set()
            except Exception:
                log.exception("Sonda falló")
                if breaker.is_open():
                    stop.set()

        scheduler = AsyncIOScheduler()
        scheduler.add_job(
            check, "interval", seconds=KEEPALIVE_INTERVAL_SECONDS, max_instances=1, coalesce=True
        )
        scheduler.start()
        try:
            await check()
            await stop.wait()
        finally:
            scheduler.shutdown(wait=False)


def main() -> None:
    """Arranca el proceso de sesión M1."""
    configure_logging()
    asyncio.run(run())


if __name__ == "__main__":
    main()
