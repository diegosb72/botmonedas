"""Compra inmediata (buy-now) — M4, desactivada salvo doble gate.

Doble seguro (regla n.º 1):
- ``LIVE=false`` (defecto): solo se loguea la intención con precio y margen.
- ``LIVE=true`` sin ``LIVE_TRADING_CHECKLIST_ACK=true``: se rechaza siempre
  (hay que completar docs/CHECKLIST_VERIFICACION_MANUAL.md primero).

Antes de ejecutar se re-verifican topes contra el ledger (la decisión pudo
tomarse hace minutos y el gasto haber cambiado) y se respeta el intervalo
1.5-2.5 s entre compras de la misma búsqueda.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from botmonedas.config import Settings
from botmonedas.core.logging import get_logger
from botmonedas.core.metrics import TRADES_TOTAL
from botmonedas.core.ratelimit import RateLimiter
from botmonedas.market.client import MarketClient
from botmonedas.market.parser import Listing, parse_purchase_confirmation
from botmonedas.store.db import session_scope
from botmonedas.store.ledger import LedgerRepository
from botmonedas.trader.engine import Decision

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    executed: bool
    reason: str
    trade_id: int | None = None


class BuyNowExecutor:
    """Ejecuta (o simula) la compra de un listing con decisión aceptada."""

    def __init__(
        self,
        settings: Settings,
        client: MarketClient,
        session_factory: object,
        limiter: RateLimiter,
    ) -> None:
        self._settings = settings
        self._client = client
        self._session_factory = session_factory
        self._limiter = limiter

    async def execute(self, decision: Decision, listing: Listing) -> ExecutionResult:
        """Compra si procede; en dry-run solo loguea la intención."""
        if self._settings.live:
            raise RuntimeError("Operaciones reales deshabilitadas hasta completar M4/M5")
        if not decision.accepted:
            raise ValueError(f"Nunca se ejecuta una decisión rechazada ({decision.reason})")
        if not self._settings.live:
            # Regla n.º 1: dry-run = intención logueada, cero peticiones de compra.
            log.info(
                "DRY-RUN: intención de compra (no ejecutada)",
                extra={
                    "extra_fields": {
                        "listing": listing.listing_id,
                        "price": listing.buy_now_price,
                        "margin_pct": decision.estimate.profit_pct if decision.estimate else None,
                        "decision_id": decision.decision_record_id,
                    }
                },
            )
            return ExecutionResult(executed=False, reason="dry_run")

        if not self._settings.live_trading_acknowledged:
            log.error(
                "LIVE=true pero sin ack del checklist manual: compra BLOQUEADA",
                extra={"extra_fields": {"listing": listing.listing_id}},
            )
            return ExecutionResult(executed=False, reason="checklist_not_acknowledged")

        # Re-verificación de topes justo antes de gastar (anti-carrera).
        with session_scope(self._session_factory) as session:
            repo = LedgerRepository(session)
            if repo.get_state().paused:
                return ExecutionResult(executed=False, reason="paused")
            if listing.buy_now_price > self._settings.max_per_operation_coins:
                return ExecutionResult(executed=False, reason="over_per_op_cap")
            if repo.daily_spend() + listing.buy_now_price > self._settings.max_daily_spend_coins:
                return ExecutionResult(executed=False, reason="over_daily_cap")
            if repo.ops_last_hour() >= self._settings.max_ops_per_hour:
                return ExecutionResult(executed=False, reason="over_ops_per_hour")

        # Intervalo aleatorio entre compras de la misma búsqueda (regla n.º 2).
        await asyncio.sleep(self._limiter.next_buy_delay())
        self._limiter.acquire_buy()
        payload = await self._client.buy_now(listing.listing_id)
        confirmed_id = parse_purchase_confirmation(payload)  # fail-closed

        expected = decision.estimate.resale_price_coins if decision.estimate else None
        with session_scope(self._session_factory) as session:
            repo = LedgerRepository(session)
            trade = repo.record_purchase(
                listing_id=confirmed_id,
                asset_id=listing.asset_id,
                name=listing.name,
                buy_price=listing.buy_now_price,
                expected_resale_price=expected,
            )
            trade_id = int(trade.id)
        TRADES_TOTAL.labels(kind="buy_now").inc()
        log.info(
            "Compra ejecutada",
            extra={
                "extra_fields": {
                    "listing": confirmed_id,
                    "trade_id": trade_id,
                    "price": listing.buy_now_price,
                }
            },
        )
        return ExecutionResult(executed=True, reason="executed", trade_id=trade_id)
