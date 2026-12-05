"""Informe diario (M3): texto listo para Discord y para el log."""

from __future__ import annotations

from botmonedas.store.db import session_scope
from botmonedas.store.ledger import LedgerRepository


def build_daily_report(session_factory: object) -> str:
    """Resume decisiones, gasto, operaciones/hora y P&L del día (UTC)."""
    with session_scope(session_factory) as session:  # type: ignore[arg-type]
        repo = LedgerRepository(session)
        by_reason = repo.decisions_by_reason_today()
        spend = repo.daily_spend()
        pnl = repo.pnl_coins()
        ops = repo.ops_last_hour()
        inventory = repo.inventory()

    lines = [
        "**Informe diario botmonedas**",
        f"Gasto hoy: {spend:,} monedas · Ops última hora: {ops} · P&L acumulado: {pnl:,} monedas",
        f"Inventario sin vender: {len(inventory)} jugador(es)",
    ]
    if by_reason:
        lines.append("Decisiones hoy por motivo:")
        for reason, count in sorted(by_reason.items()):
            lines.append(f"· `{reason}`: {count}")
    else:
        lines.append("Sin decisiones registradas hoy.")
    return "\n".join(lines)
