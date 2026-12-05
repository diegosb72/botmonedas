"""Reventa automática (M5): relista inventario comprado con margen protegido."""

from __future__ import annotations

from dataclasses import dataclass

from botmonedas.config import Settings
from botmonedas.core.logging import get_logger
from botmonedas.core.metrics import TRADES_TOTAL
from botmonedas.market.client import MarketClient
from botmonedas.market.pricing import relist_price
from botmonedas.store.db import session_scope
from botmonedas.store.ledger import LedgerRepository
from botmonedas.store.models import Trade

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class RelistResult:
    relisted: bool
    reason: str
    price_coins: int = 0
    trade_id: int | None = None


class RelistExecutor:
    """Relista trades en estado PURCHASED aplicando undercut con suelo de beneficio."""

    def __init__(
        self,
        settings: Settings,
        client: MarketClient,
        session_factory: object,
    ) -> None:
        self._settings = settings
        self._client = client
        self._session_factory = session_factory

    def compute_price(self, trade: Trade, lowest_competitor_price: int | None) -> int:
        """Precio de listado: undercut 100 monedas con suelo buy+beneficio."""
        fallback = trade.expected_resale_price or trade.buy_price
        min_profit = int(trade.buy_price * self._settings.min_margin_pct)
        return relist_price(
            lowest_competitor_price,
            fallback_price_coins=fallback,
            min_profit_coins=min_profit,
            buy_price_coins=trade.buy_price,
        )

    async def relist_trade(
        self, trade: Trade, lowest_competitor_price: int | None = None
    ) -> RelistResult:
        """Relista un trade (o simula en dry-run). Requiere doble gate live."""
        if self._settings.live:
            raise RuntimeError("Operaciones reales deshabilitadas hasta completar M4/M5")
        price = self.compute_price(trade, lowest_competitor_price)
        if not self._settings.live_trading_enabled:
            log.info(
                "DRY-RUN: intención de relistado (no ejecutada)",
                extra={
                    "extra_fields": {
                        "trade_id": trade.id,
                        "listing": trade.listing_id,
                        "price": price,
                    }
                },
            )
            return RelistResult(
                relisted=False, reason="dry_run", price_coins=price, trade_id=trade.id
            )
        await self._client.relist(trade.listing_id, price)
        with session_scope(self._session_factory) as session:  # type: ignore[arg-type]
            LedgerRepository(session).mark_listed(int(trade.id), price)
        TRADES_TOTAL.labels(kind="relist").inc()
        log.info("Trade relistado", extra={"extra_fields": {"trade_id": trade.id, "price": price}})
        return RelistResult(relisted=True, reason="executed", price_coins=price, trade_id=trade.id)

    async def relist_inventory(
        self, lowest_competitor_price: int | None = None
    ) -> list[RelistResult]:
        """Relista todo el inventario PURCHASED (job periódico de M5)."""
        with session_scope(self._session_factory) as session:  # type: ignore[arg-type]
            repo = LedgerRepository(session)
            if repo.get_state().paused:
                return []
            trades = [t for t in repo.inventory() if t.status == "purchased"]
        results: list[RelistResult] = []
        for trade in trades:
            results.append(await self.relist_trade(trade, lowest_competitor_price))
        return results
