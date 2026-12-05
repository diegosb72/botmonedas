"""Proceso M1: solo navegación de keepalive; ninguna operación de mercado."""

from __future__ import annotations

import asyncio
import signal

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from botmonedas.browser.session import PersistentBrowser
from botmonedas.config import KEEPALIVE_INTERVAL_SECONDS, get_settings
from botmonedas.core.logging import configure_logging, get_logger

log = get_logger(__name__)


async def run() -> None:
    """Abre el perfil y recarga la Web App cada diez minutos.

    La recarga no demuestra que la sesión esté autenticada; la verificación
    de la sesión depende de evidencia real todavía no disponible.
    """
    settings = get_settings()
    settings.browser_headless = True
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    async with PersistentBrowser(settings) as browser:
        await browser.page.goto(settings.webapp_url, wait_until="domcontentloaded")

        async def refresh() -> None:
            try:
                response = await browser.page.goto(
                    settings.webapp_url, wait_until="domcontentloaded"
                )
                status = response.status if response else None
                log.info(
                    "Keepalive: navegación terminada; autenticación no verificada",
                    extra={"extra_fields": {"status": status}},
                )
            except Exception:
                log.exception("Keepalive falló; sesión no verificada")

        scheduler = AsyncIOScheduler()
        scheduler.add_job(
            refresh,
            "interval",
            seconds=KEEPALIVE_INTERVAL_SECONDS,
            id="keepalive",
            max_instances=1,
            coalesce=True,
        )
        scheduler.start()
        log.info("Keepalive programado cada 10 minutos; autenticación no verificada")
        try:
            await stop.wait()
        finally:
            scheduler.shutdown(wait=False)


def main() -> None:
    """Arranca únicamente el proceso de sesión M1."""
    configure_logging()
    asyncio.run(run())


if __name__ == "__main__":
    main()
