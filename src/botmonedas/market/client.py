"""Cliente del mercado sobre el fetch in-page (CDP).

Solo transporte: respeta el rate limiter, clasifica errores HTTP y
devuelve el payload crudo. NO interpreta campos (eso es el parser) ni
decide (eso es el motor): así cada capa es testeable por separado.

Las rutas vienen de .env y solo deben rellenarse desde la captura real
(docs/CHECKLIST_VERIFICACION_MANUAL.md). Sin ruta configurada, se para.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol, runtime_checkable
from urllib.parse import urlencode

from botmonedas.config import ConfigurationError, Settings
from botmonedas.core.logging import get_logger
from botmonedas.core.ratelimit import RateLimiter
from botmonedas.market.errors import MarketErrorKind
from botmonedas.market.filters import SearchFilter

if False:  # TYPE_CHECKING sin importar Playwright en runtime de tests ligeros
    pass

log = get_logger(__name__)

# Nombres de parámetro de búsqueda: PROVISIONALES, a fijar tras la captura.
# Se centralizan para corregirlos en un solo sitio cuando se valide el tráfico.
SEARCH_PARAM_MAP: dict[str, str] = {
    "min_buy_now": "minPrice",
    "max_buy_now": "maxPrice",
    "min_rating": "minRating",
    "position": "position",
}


@runtime_checkable
class MarketClient(Protocol):
    """Contrato que consumen scanner/trader (implementado por CDP y por fakes)."""

    async def search(self, filt: SearchFilter) -> Any: ...

    async def buy_now(self, listing_id: str) -> Any: ...

    async def place_bid(self, listing_id: str, bid_coins: int) -> Any: ...

    async def relist(self, listing_id: str, price_coins: int) -> Any: ...


def build_search_path(base_path: str, filt: SearchFilter) -> str:
    """Construye la ruta de búsqueda con los parámetros del filtro."""
    params: dict[str, str] = {
        SEARCH_PARAM_MAP["min_buy_now"]: str(filt.min_buy_now_coins),
    }
    if filt.max_buy_now_coins is not None:
        params[SEARCH_PARAM_MAP["max_buy_now"]] = str(filt.max_buy_now_coins)
    if filt.min_rating:
        params[SEARCH_PARAM_MAP["min_rating"]] = str(filt.min_rating)
    if filt.positions:
        params[SEARCH_PARAM_MAP["position"]] = filt.positions[0]
    params.update(filt.extra_params)
    separator = "&" if "?" in base_path else "?"
    return f"{base_path}{separator}{urlencode(params)}"


class CdpMarketClient:
    """MarketClient real: fetch dentro de la Web App vía CDP."""

    def __init__(
        self,
        settings: Settings,
        limiter: RateLimiter,
        page_provider: Callable[[], Any],
    ) -> None:
        self._settings = settings
        self._limiter = limiter
        self._page_provider = page_provider

    # -- helpers ------------------------------------------------------------
    def _require_path(self, configured: str, env_name: str) -> str:
        if not configured.strip():
            raise ConfigurationError(
                f"{env_name} no está definido en .env: captura el endpoint real "
                "con mitmproxy antes de operar (docs/CHECKLIST_VERIFICACION_MANUAL.md)."
            )
        return configured

    async def _request(
        self, path: str, method: str = "GET", body: dict[str, Any] | None = None
    ) -> Any:
        raise ConfigurationError("Mercado deshabilitado en M0; falta validación de tráfico real")

    # -- operaciones ---------------------------------------------------------
    async def search(self, filt: SearchFilter) -> Any:
        """Búsqueda de subastas (respeta el rate limiter global)."""
        self._limiter.acquire_search()
        path = build_search_path(
            self._require_path(self._settings.ut_search_path, "UT_SEARCH_PATH"), filt
        )
        return await self._request(path)

    async def buy_now(self, listing_id: str) -> Any:
        """Compra inmediata (BIN). El gate dry-run vive en trader.bin."""
        self._limiter.acquire_buy()
        path = self._require_path(self._settings.ut_buy_path, "UT_BUY_PATH")
        # Cuerpo PROVISIONAL (validar en captura): {"id": listing_id}
        return await self._request(path, method="POST", body={"id": listing_id})

    async def place_bid(self, listing_id: str, bid_coins: int) -> Any:
        """Puja por una subasta. El gate dry-run vive en trader.bid."""
        path = self._require_path(self._settings.ut_bid_path, "UT_BID_PATH")
        return await self._request(path, method="POST", body={"id": listing_id, "bid": bid_coins})

    async def relist(self, listing_id: str, price_coins: int) -> Any:
        """Lista un jugador comprado para reventa. Gate en trader.relist."""
        path = self._require_path(self._settings.ut_relist_path, "UT_RELIST_PATH")
        return await self._request(
            path, method="POST", body={"id": listing_id, "price": price_coins}
        )


__all__ = [
    "SEARCH_PARAM_MAP",
    "CdpMarketClient",
    "MarketClient",
    "build_search_path",
    "MarketErrorKind",
]
