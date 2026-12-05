"""Repositorio/ledger: decisiones, trades, gasto diario, P&L y estado.

Es la ÚNICA puerta a la BD del resto de capas, para que las reglas de
negocio (escribir la decisión antes de ejecutar, topes, etc.) vivan en un
solo sitio testeable.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from botmonedas.market.parser import Listing
from botmonedas.market.pricing import net_after_commission
from botmonedas.store.models import (
    AuditEvent,
    BotState,
    DecisionRecord,
    LedgerEntry,
    LedgerKind,
    ListingSnapshot,
    Trade,
    TradeStatus,
)


def _day_bounds(day: datetime) -> tuple[datetime, datetime]:
    """[inicio, fin) UTC del día de ``day`` (el gasto diario se mide en UTC)."""
    start = day.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)


class LedgerRepository:
    """Acceso a Postgres/SQLite a través de una sesión SQLAlchemy."""

    def __init__(self, session: Session) -> None:
        self._session = session

    # -- estado del bot ------------------------------------------------------
    def get_state(self) -> BotState:
        """Fila singleton de estado (se crea con defaults si no existe)."""
        state = self._session.get(BotState, 1)
        if state is None:
            state = BotState(id=1)
            self._session.add(state)
            self._session.flush()
        return state

    def set_paused(self, paused: bool, reason: str = "") -> BotState:
        state = self.get_state()
        state.paused = paused
        state.pause_reason = reason if paused else ""
        self._session.flush()
        return state

    def set_captcha_required(self, required: bool) -> BotState:
        state = self.get_state()
        state.captcha_required = required
        self._session.flush()
        return state

    # -- auditoría -----------------------------------------------------------
    def record_audit(
        self, event_type: str, message: str, payload: dict[str, object] | None = None
    ) -> int:
        event = AuditEvent(event_type=event_type, message=message, payload=payload)
        self._session.add(event)
        self._session.flush()
        return int(event.id)

    # -- snapshots del scanner ----------------------------------------------
    def record_listing_snapshot(self, listing: Listing) -> int:
        snapshot = ListingSnapshot(
            listing_id=listing.listing_id,
            asset_id=listing.asset_id,
            name=listing.name,
            rating=listing.rating,
            position=listing.position,
            buy_now_price=listing.buy_now_price,
            current_bid=listing.current_bid,
            bid_count=listing.bid_count,
        )
        self._session.add(snapshot)
        self._session.flush()
        return int(snapshot.id)

    # -- decisiones (regla n.º 6: antes de ejecutar) -------------------------
    def record_decision(
        self,
        *,
        listing_id: str,
        asset_id: int,
        buy_now_price: int,
        expected_resale_price: int | None,
        estimated_net_resale: int | None,
        estimated_margin_pct: float | None,
        accepted: bool,
        reason: str,
        dry_run: bool,
    ) -> int:
        record = DecisionRecord(
            listing_id=listing_id,
            asset_id=asset_id,
            buy_now_price=buy_now_price,
            expected_resale_price=expected_resale_price,
            estimated_net_resale=estimated_net_resale,
            estimated_margin_pct=estimated_margin_pct,
            accepted=accepted,
            reason=reason,
            dry_run=dry_run,
        )
        self._session.add(record)
        self._session.flush()
        return int(record.id)

    def list_decisions(self, limit: int = 50) -> list[DecisionRecord]:
        stmt = select(DecisionRecord).order_by(DecisionRecord.id.desc()).limit(limit)
        return list(self._session.scalars(stmt).all())

    # -- trades y ledger -----------------------------------------------------
    def record_purchase(
        self,
        *,
        listing_id: str,
        asset_id: int,
        name: str,
        buy_price: int,
        expected_resale_price: int | None,
    ) -> Trade:
        """Registra compra + apunte en ledger en la misma transacción."""
        trade = Trade(
            listing_id=listing_id,
            asset_id=asset_id,
            name=name,
            buy_price=buy_price,
            expected_resale_price=expected_resale_price,
            status=TradeStatus.PURCHASED,
        )
        self._session.add(trade)
        self._session.flush()
        entry = LedgerEntry(
            trade_id=trade.id,
            kind=LedgerKind.PURCHASE,
            amount_coins=-buy_price,
            description=f"Compra listing {listing_id}",
        )
        self._session.add(entry)
        self._session.flush()
        return trade

    def record_resale(self, trade_id: int, resale_price: int) -> Trade:
        """Marca vendido y apunta el neto tras comisión en el ledger."""
        trade = self._session.get(Trade, trade_id)
        if trade is None:
            raise ValueError(f"trade {trade_id} no existe")
        trade.resale_price = resale_price
        trade.status = TradeStatus.SOLD
        trade.sold_at = datetime.now(UTC)
        entry = LedgerEntry(
            trade_id=trade.id,
            kind=LedgerKind.RESALE_NET,
            amount_coins=net_after_commission(resale_price),
            description=f"Reventa listing {trade.listing_id} (neto tras 5%)",
        )
        self._session.add(entry)
        self._session.flush()
        return trade

    def mark_listed(self, trade_id: int, resale_price: int) -> Trade:
        trade = self._session.get(Trade, trade_id)
        if trade is None:
            raise ValueError(f"trade {trade_id} no existe")
        trade.resale_price = resale_price
        trade.status = TradeStatus.LISTED
        self._session.flush()
        return trade

    def list_trades(self, limit: int = 50) -> list[Trade]:
        stmt = select(Trade).order_by(Trade.id.desc()).limit(limit)
        return list(self._session.scalars(stmt).all())

    def inventory(self) -> list[Trade]:
        """Trades comprados aún no vendidos (PURCHASED o LISTED)."""
        stmt = (
            select(Trade)
            .where(Trade.status.in_([TradeStatus.PURCHASED, TradeStatus.LISTED]))
            .order_by(Trade.id.asc())
        )
        return list(self._session.scalars(stmt).all())

    # -- agregados para topes y dashboard ------------------------------------
    def daily_spend(self, day: datetime | None = None) -> int:
        """Gasto en compras del día (UTC), en monedas (positivo)."""
        start, end = _day_bounds(day or datetime.now(UTC))
        stmt = select(func.coalesce(func.sum(func.abs(LedgerEntry.amount_coins)), 0)).where(
            LedgerEntry.kind == LedgerKind.PURCHASE,
            LedgerEntry.created_at >= start,
            LedgerEntry.created_at < end,
        )
        return int(self._session.scalar(stmt) or 0)

    def ops_last_hour(self, now: datetime | None = None) -> int:
        """N.º de compras en los últimos 60 minutos (tope M4: 5/h)."""
        current = now or datetime.now(UTC)
        start = current - timedelta(hours=1)
        stmt = select(func.count(LedgerEntry.id)).where(
            LedgerEntry.kind == LedgerKind.PURCHASE,
            LedgerEntry.created_at >= start,
        )
        return int(self._session.scalar(stmt) or 0)

    def pnl_coins(self) -> int:
        """P&L realizado: suma del ledger (compras negativas + reventas netas)."""
        stmt = select(func.coalesce(func.sum(LedgerEntry.amount_coins), 0))
        return int(self._session.scalar(stmt) or 0)

    def decisions_by_reason_today(self, day: datetime | None = None) -> dict[str, int]:
        start, end = _day_bounds(day or datetime.now(UTC))
        stmt = (
            select(DecisionRecord.reason, func.count(DecisionRecord.id))
            .where(DecisionRecord.created_at >= start, DecisionRecord.created_at < end)
            .group_by(DecisionRecord.reason)
        )
        return {str(reason): int(count) for reason, count in self._session.execute(stmt).all()}
