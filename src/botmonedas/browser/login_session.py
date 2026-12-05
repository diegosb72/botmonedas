"""Navegador para login manual; el operador confirma visualmente la sesión."""

from __future__ import annotations

import asyncio
import signal

from botmonedas.browser.session import PersistentBrowser
from botmonedas.config import get_settings
from botmonedas.core.logging import configure_logging, get_logger

log = get_logger(__name__)


async def run_manual_login() -> None:
    """Mantiene el navegador abierto hasta que se detiene el contenedor."""
    settings = get_settings()
    settings.browser_headless = False
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    async with PersistentBrowser(settings) as browser:
        await browser.goto_webapp()
        log.info("Navegador abierto; inicia sesión manualmente y detén el servicio al terminar")
        await stop.wait()


def main() -> None:
    """Arranca el navegador para la sesión manual."""
    configure_logging()
    asyncio.run(run_manual_login())


if __name__ == "__main__":
    main()
