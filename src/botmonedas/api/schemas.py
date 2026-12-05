"""Esquemas Pydantic de la API del dashboard (M6)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class StatusOut(BaseModel):
    paused: bool
    pause_reason: str
    captcha_required: bool
    live: bool
    live_trading_enabled: bool
    dry_run: bool
    daily_spend_coins: int
    max_daily_spend_coins: int
    ops_last_hour: int
    max_ops_per_hour: int
    pnl_coins: int
    inventory_count: int
    circuit_breaker_state: str


class DecisionOut(BaseModel):
    id: int
    listing_id: str
    asset_id: int
    buy_now_price: int
    expected_resale_price: int | None = None
    estimated_margin_pct: float | None = None
    accepted: bool
    reason: str
    dry_run: bool


class TradeOut(BaseModel):
    id: int
    listing_id: str
    asset_id: int
    name: str
    buy_price: int
    resale_price: int | None = None
    status: str


class PnlOut(BaseModel):
    pnl_coins: int
    daily_spend_coins: int
    inventory_count: int


class PauseIn(BaseModel):
    reason: str = Field(default="manual desde dashboard", max_length=255)


class OkOut(BaseModel):
    ok: bool = True
    detail: str = ""
