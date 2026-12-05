"""Pruebas de seguridad de sesión sin utilizar credenciales ni contactar EA."""

import pytest

from botmonedas.browser.session import PersistentBrowser, SessionExpiredError
from botmonedas.config import Settings


@pytest.mark.asyncio
async def test_session_does_not_assume_login_from_url() -> None:
    browser = PersistentBrowser(Settings(_env_file=None))
    with pytest.raises(SessionExpiredError, match="no verificable"):
        await browser.ensure_logged_in()


def test_market_worker_remains_disabled() -> None:
    from botmonedas.worker import main

    with pytest.raises(SystemExit, match="deshabilitado"):
        main([])
