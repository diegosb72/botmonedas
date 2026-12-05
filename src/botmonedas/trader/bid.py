"""Pujas (bid) — mismas puertas de seguridad que la compra inmediata."""

from __future__ import annotations

from dataclasses import dataclass

from botmonedas.config import Settings
from botmonedas.core.logging import get_logger
from botmonedas.market.client import MarketClient
from botmonedas.market.parser import Listing
from botmonedas.market.pricing import max_bid_for
from botmonedas.trader.engine import Decision

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class BidResult:
    placed: bool
    reason: str
    bid_coins: int = 0


class BidExecutor:
    """Coloca pujas solo con decisión aceptada y doble gate live activo."""

    def __init__(self, settings: Settings, client: MarketClient) -> None:
        self._settings = settings
        self._client = client

    async def place_bid(self, decision: Decision, listing: Listing) -> BidResult:
        """Calcula la puja máxima segura y la coloca (o simula en dry-run)."""
        if self._settings.live:
            raise RuntimeError("Operaciones reales deshabilitadas hasta completar M4/M5")
        if not decision.accepted or decision.estimate is None:
            raise ValueError("Se requiere una decisión aceptada con estimación de margen")
        bid = max_bid_for(listing.buy_now_price, decision.estimate.resale_price_coins)
        if bid <= 0:
            return BidResult(placed=False, reason="bid_not_viable", bid_coins=bid)
        if not self._settings.live_trading_enabled:
            log.info(
                "DRY-RUN: intención de puja (no ejecutada)",
                extra={"extra_fields": {"listing": listing.listing_id, "bid": bid}},
            )
            return BidResult(placed=False, reason="dry_run", bid_coins=bid)
        await self._client.place_bid(listing.listing_id, bid)
        log.info(
            "Puja colocada",
            extra={"extra_fields": {"listing": listing.listing_id, "bid": bid}},
        )
        return BidResult(placed=True, reason="executed", bid_coins=bid)
