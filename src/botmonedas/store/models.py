"""Modelos SQLAlchemy.

Toda decisión se escribe en ``decisions`` ANTES de ejecutarse (regla n.º 6)
y el gasto se deriva del ``ledger`` (doble entrada simple compra/reventa),
que es la fuente de verdad para topes diarios y P&L del dashboard.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """Base declarativa única (metadata compartida con Alembic)."""


class BotState(Base):
    """Estado singleton del bot (id=1): pausa y captcha visibles en dashboard."""

    __tablename__ = "bot_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paused: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    pause_reason: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    captcha_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class ListingSnapshot(Base):
    """Volcado de cada listing visto por el scanner (M2, solo lectura)."""

    __tablename__ = "listing_snapshots"
    __table_args__ = (Index("ix_snapshots_listing_seen", "listing_id", "seen_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    listing_id: Mapped[str] = mapped_column(String(64), nullable=False)
    asset_id: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    position: Mapped[str] = mapped_column(String(16), nullable=False)
    buy_now_price: Mapped[int] = mapped_column(Integer, nullable=False)
    current_bid: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    bid_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class DecisionRecord(Base):
    """Decisión del motor (aceptada/rechazada + motivo), previa a ejecutar."""

    __tablename__ = "decisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    listing_id: Mapped[str] = mapped_column(String(64), nullable=False)
    asset_id: Mapped[int] = mapped_column(Integer, nullable=False)
    buy_now_price: Mapped[int] = mapped_column(Integer, nullable=False)
    expected_resale_price: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimated_net_resale: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimated_margin_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    accepted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason: Mapped[str] = mapped_column(String(64), nullable=False)
    dry_run: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class TradeStatus:
    """Estados de un trade (constantes simples, sin enum de BD)."""

    PURCHASED = "purchased"
    LISTED = "listed"
    SOLD = "sold"
    EXPIRED = "expired"
    FAILED = "failed"


class Trade(Base):
    """Compra (y posterior reventa) de un jugador."""

    __tablename__ = "trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    listing_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    asset_id: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    buy_price: Mapped[int] = mapped_column(Integer, nullable=False)
    expected_resale_price: Mapped[int | None] = mapped_column(Integer, nullable=True)
    resale_price: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default=TradeStatus.PURCHASED)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    sold_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    ledger_entries: Mapped[list[LedgerEntry]] = relationship(
        back_populates="trade", cascade="all, delete-orphan"
    )


class LedgerKind:
    PURCHASE = "purchase"
    RESALE_NET = "resale_net"  # importe neto ya descontada la comisión del 5 %


class LedgerEntry(Base):
    """Apunte contable: compras negativas implícitas por kind, reventas netas."""

    __tablename__ = "ledger_entries"
    __table_args__ = (Index("ix_ledger_created_kind", "created_at", "kind"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trade_id: Mapped[int | None] = mapped_column(ForeignKey("trades.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    amount_coins: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    trade: Mapped[Trade | None] = relationship(back_populates="ledger_entries")


class AuditEvent(Base):
    """Eventos operativos (captcha, sesión caída, breaker...) para el runbook."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
