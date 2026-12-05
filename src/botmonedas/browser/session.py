"""Sesión de navegador con perfil persistente (Playwright + Chromium).

El perfil (cookies de EA) vive en un volumen Docker: sobrevive a
reinicios y es lo que hace posible el login manual por noVNC (M1) seguido
de ejecución headless. Tratar ese volumen como un secreto: quien lo tenga,
tiene la sesión de la cuenta.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from botmonedas.config import PAGE_LOAD_TIMEOUT_SECONDS, Settings
from botmonedas.core.logging import get_logger

if TYPE_CHECKING:
    from playwright.async_api import BrowserContext, Page, Playwright

log = get_logger(__name__)

# Marcadores de URL que indican sesión no iniciada (validar en la captura M1;
# se centralizan aquí para ajustar en un solo sitio).
LOGIN_URL_MARKERS: tuple[str, ...] = ("login", "signin", "accounts.ea.com")
CAPTCHA_URL_MARKERS: tuple[str, ...] = ("captcha", "verify", "challenge")


class SessionExpiredError(RuntimeError):
    """La página redirige a login: hay que re-login por noVNC."""


def url_looks_like_login(url: str) -> bool:
    lowered = url.lower()
    return any(marker in lowered for marker in LOGIN_URL_MARKERS)


def url_looks_like_captcha(url: str) -> bool:
    lowered = url.lower()
    return any(marker in lowered for marker in CAPTCHA_URL_MARKERS)


class PersistentBrowser:
    """Contexto persistente de Chromium (async API de Playwright).

    Debe usarse dentro del event loop del worker (un solo hilo): los
    objetos de Playwright no se comparten entre hilos.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._playwright: Playwright | None = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None

    async def __aenter__(self) -> PersistentBrowser:
        await self.start()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    async def start(self) -> PersistentBrowser:
        """Lanza Chromium con el perfil persistente configurado."""
        from playwright.async_api import async_playwright

        profile_dir = Path(self._settings.browser_profile_dir)
        profile_dir.mkdir(parents=True, exist_ok=True)
        self._playwright = await async_playwright().start()
        self._context = await self._playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=self._settings.browser_headless,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--lang=es-ES"],
            viewport={"width": 1280, "height": 800},
        )
        self._context.set_default_timeout(int(PAGE_LOAD_TIMEOUT_SECONDS * 1000))
        existing = self._context.pages
        self._page = existing[0] if existing else await self._context.new_page()
        log.info(
            "Navegador iniciado",
            extra={
                "extra_fields": {
                    "profile": str(profile_dir),
                    "headless": self._settings.browser_headless,
                }
            },
        )
        return self

    async def close(self) -> None:
        """Cierra contexto y driver (el perfil queda guardado en disco)."""
        if self._context is not None:
            await self._context.close()
            self._context = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None
        self._page = None

    @property
    def page(self) -> Page:
        """Página de trabajo; falla cerrado si el navegador no arrancó."""
        if self._page is None:
            raise RuntimeError("El navegador no está iniciado (llama a start())")
        return self._page

    @property
    def context(self) -> BrowserContext:
        if self._context is None:
            raise RuntimeError("El navegador no está iniciado (llama a start())")
        return self._context

    async def goto_webapp(self) -> Page:
        """Navega a la Web App oficial si la página no está ya ahí."""
        page = self.page
        if "ea.com" not in page.url or "ultimate-team" not in page.url:
            await page.goto(self._settings.webapp_url, wait_until="domcontentloaded")
        return page

    async def ensure_logged_in(self) -> Page:
        """Comprueba que la sesión sigue viva; si no, SessionExpiredError."""
        raise SessionExpiredError(
            "Autenticación no verificable: se requiere evidencia real de la Web App"
        )


async def new_cdp_session(page: Page) -> Any:
    """Nueva sesión CDP sobre la página (para interceptar tráfico si hiciera falta)."""
    return await page.context.new_cdp_session(page)
