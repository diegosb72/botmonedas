"""Motor de decisión (M3, dry-run por defecto).

Orden de comprobaciones (todas fail-closed, regla n.º 5):
1. Precio de reventa esperado presente y > 0 (sin estimación no hay decisión).
2. Bot no pausado y sin captcha pendiente.
3. Tope por operación y tope diario de gasto (contra el ledger).
4. Tope de operaciones/hora (M4: 5/h).
5. Margen tras comisión >= umbral.

La decisión (aceptada/rechazada + motivo + margen) se escribe en Postgres
ANTES de que cualquier ejecutor pueda actuar (regla n.º 6): este módulo
solo decide y registra; ejecutar es trabajo de bin.py/bid.py.
"""

from __future__ import annotations

from dataclasses import dataclass

from botmonedas.config import Settings
from botmonedas.core.logging import get_logger
from botmonedas.market.parser import Listing
from botmonedas.market.pricing import MarginEstimate, estimate_margin, meets_threshold
from botmonedas.store.db import session_scope
from botmonedas.store.ledger import LedgerRepository

log = get_logger(__name__)


class DecisionReason:
    """Motivos estables de decisión (se guardan en BD y se muestran en el informe)."""

    ACCEPTED_DRY_RUN = "accepted_dry_run"
    ACCEPTED_LIVE = "accepted_live"
    MISSING_EXPECTED_PRICE = "missing_expected_price"
    PAUSED = "paused"
    CAPTCHA_REQUIRED = "captcha_required"
    OVER_PER_OP_CAP = "over_per_op_cap"
    OVER_DAILY_CAP = "over_daily_cap"
    OVER_OPS_PER_HOUR = "over_ops_per_hour"
    INSUFFICIENT_MARGIN = "insufficient_margin"
    INVALID_PRICE = "invalid_price"


@dataclass(frozen=True, slots=True)
class Decision:
    """Salida del motor: aceptada o no, con motivo y margen estimado."""

    listing_id: str
    asset_id: int
    buy_now_price: int
    accepted: bool
    reason: str
    estimate: MarginEstimate | None
    decision_record_id: int
    dry_run: bool


class DecisionEngine:
    """Decide flips y persiste cada decisión antes de devolverla."""

    def __init__(self, settings: Settings, session_factory: object) -> None:
        self._settings = settings
        self._session_factory = session_factory

    def decide(self, listing: Listing, expected_resale_price: int | None) -> Decision:
        """Evalúa un listing, escribe la decisión en BD y la devuelve."""
        settings = self._settings
        dry_run = not settings.live_trading_enabled
        estimate: MarginEstimate | None = None
        reason: str

        with session_scope(self._session_factory) as session:  # type: ignore[arg-type]
            repo = LedgerRepository(session)
            state = repo.get_state()

            if listing.buy_now_price <= 0:
                reason = DecisionReason.INVALID_PRICE
            elif expected_resale_price is None or expected_resale_price <= 0:
                # Fail-closed: sin precio esperado no se inventa un margen.
                reason = DecisionReason.MISSING_EXPECTED_PRICE
            elif state.paused:
                reason = DecisionReason.PAUSED
            elif state.captcha_required:
                reason = DecisionReason.CAPTCHA_REQUIRED
            elif listing.buy_now_price > settings.max_per_operation_coins:
                reason = DecisionReason.OVER_PER_OP_CAP
            elif repo.daily_spend() + listing.buy_now_price > settings.max_daily_spend_coins:
                reason = DecisionReason.OVER_DAILY_CAP
            elif repo.ops_last_hour() >= settings.max_ops_per_hour:
                reason = DecisionReason.OVER_OPS_PER_HOUR
            else:
                estimate = estimate_margin(listing.buy_now_price, expected_resale_price)
                if meets_threshold(estimate, settings.min_margin_pct):
                    reason = (
                        DecisionReason.ACCEPTED_LIVE
                        if settings.live_trading_enabled
                        else DecisionReason.ACCEPTED_DRY_RUN
                    )
                else:
                    reason = DecisionReason.INSUFFICIENT_MARGIN

            accepted = reason in (
                DecisionReason.ACCEPTED_DRY_RUN,
                DecisionReason.ACCEPTED_LIVE,
            )
            # Si aceptamos necesitamos la estimación; si rechazamos por
            # margen también la registramos para poder auditar el cálculo.
            if (
                estimate is None
                and expected_resale_price
                and expected_resale_price > 0
                and listing.buy_now_price > 0
            ):
                estimate = estimate_margin(listing.buy_now_price, expected_resale_price)

            record_id = repo.record_decision(
                listing_id=listing.listing_id,
                asset_id=listing.asset_id,
                buy_now_price=listing.buy_now_price,
                expected_resale_price=expected_resale_price,
                estimated_net_resale=estimate.net_resale_coins if estimate else None,
                estimated_margin_pct=estimate.profit_pct if estimate else None,
                accepted=accepted,
                reason=reason,
                dry_run=dry_run,
            )

        decision = Decision(
            listing_id=listing.listing_id,
            asset_id=listing.asset_id,
            buy_now_price=listing.buy_now_price,
            accepted=accepted,
            reason=reason,
            estimate=estimate,
            decision_record_id=record_id,
            dry_run=dry_run,
        )
        log.info(
            "Decisión registrada",
            extra={
                "extra_fields": {
                    "listing": listing.listing_id,
                    "accepted": accepted,
                    "reason": reason,
                    "dry_run": dry_run,
                    "margin_pct": estimate.profit_pct if estimate else None,
                }
            },
        )
        return decision
