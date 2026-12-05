"""Cálculo de márgenes tras la comisión de venta del 5 % (regla n.º 5).

Toda decisión de compra pasa por aquí: nunca se compara el precio de
compra contra el precio bruto de reventa, sino contra lo que realmente
quedaría tras la comisión de EA.
"""

from __future__ import annotations

from dataclasses import dataclass

from botmonedas.config import COMMISSION_RATE, RELIST_UNDERCUT_COINS


def net_after_commission(price_coins: int) -> int:
    """Lo que se cobra al vender a ``price_coins``: precio * (1 - 5 %), entero."""
    if price_coins < 0:
        raise ValueError("el precio no puede ser negativo")
    return int(price_coins * (1.0 - COMMISSION_RATE))


def gross_for_net(target_net_coins: int) -> int:
    """Precio bruto mínimo para obtener un neto objetivo tras comisión."""
    if target_net_coins < 0:
        raise ValueError("el neto objetivo no puede ser negativo")
    # ceil(target / 0.95) sin floats en el resultado final.
    return -(-target_net_coins * 100 // 95)


@dataclass(frozen=True, slots=True)
class MarginEstimate:
    """Resultado completo de estimar un flip compra->reventa."""

    buy_price_coins: int
    resale_price_coins: int
    commission_coins: int
    net_resale_coins: int
    profit_coins: int
    profit_pct: float  # profit / buy_price (fracción, 0.10 = 10 %)

    @property
    def is_profitable(self) -> bool:
        return self.profit_coins > 0


def estimate_margin(buy_price_coins: int, resale_price_coins: int) -> MarginEstimate:
    """Estima el beneficio de comprar a ``buy_price_coins`` y revender a ``resale_price_coins``."""
    if buy_price_coins <= 0:
        raise ValueError("el precio de compra debe ser > 0")
    if resale_price_coins < 0:
        raise ValueError("el precio de reventa no puede ser negativo")
    net = net_after_commission(resale_price_coins)
    profit = net - buy_price_coins
    return MarginEstimate(
        buy_price_coins=buy_price_coins,
        resale_price_coins=resale_price_coins,
        commission_coins=resale_price_coins - net,
        net_resale_coins=net,
        profit_coins=profit,
        profit_pct=profit / buy_price_coins,
    )


def meets_threshold(
    estimate: MarginEstimate, min_profit_pct: float, min_profit_coins: int = 0
) -> bool:
    """True solo si el margen supera AMBOS umbrales (porcentaje y absoluto)."""
    return estimate.profit_pct >= min_profit_pct and estimate.profit_coins >= min_profit_coins


def max_buy_price_for_target(resale_price_coins: int, min_profit_pct: float) -> int:
    """Precio máximo de compra para un objetivo de reventa y margen mínimo.

    Despeja ``(neto - compra) / compra >= pct`` => ``compra <= neto / (1+pct)``.
    """
    net = net_after_commission(resale_price_coins)
    return int(net / (1.0 + min_profit_pct))


def max_bid_for(buy_now_price_coins: int, resale_price_coins: int) -> int:
    """Puja máxima sensata: un paso por debajo del BIN, nunca por encima."""
    if buy_now_price_coins <= 0:
        raise ValueError("buy_now_price debe ser > 0")
    # Nunca pujar por encima de lo que dejaría margen vendiendo al precio esperado.
    ceiling = net_after_commission(resale_price_coins)
    return max(0, min(buy_now_price_coins - 1, ceiling))


def relist_price(
    lowest_competitor_price_coins: int | None,
    fallback_price_coins: int,
    min_profit_coins: int = 0,
    buy_price_coins: int = 0,
) -> int:
    """Precio de relistado (M5): undercut al competidor o fallback.

    Garantiza que el precio neto cubra ``buy_price + min_profit``; si el
    undercut no lo consigue, se usa el mínimo que sí lo consigue (mejor
    vender más tarde que vender en pérdidas asumiendo el precio).
    """
    floor_net = buy_price_coins + min_profit_coins
    floor_gross = gross_for_net(floor_net) if floor_net > 0 else 0
    if lowest_competitor_price_coins is None or lowest_competitor_price_coins <= 0:
        candidate = fallback_price_coins
    else:
        candidate = max(1, lowest_competitor_price_coins - RELIST_UNDERCUT_COINS)
    return max(candidate, floor_gross, 1)
