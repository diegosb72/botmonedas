"""Métricas Prometheus (M7). Expuestas en ``GET /metrics`` del dashboard."""

from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

_REGISTRY = CollectorRegistry()


def _counter(name: str, documentation: str, labelnames: tuple[str, ...] = ()) -> Counter:
    try:
        return Counter(name, documentation, labelnames=labelnames, registry=_REGISTRY)
    except ValueError:  # ya registrada (recarga en tests)
        from prometheus_client import REGISTRY

        existing = REGISTRY._names_to_collectors.get(name)
        if existing is None:
            raise
        return existing  # type: ignore[return-value]


def _histogram(name: str, documentation: str) -> Histogram:
    try:
        return Histogram(name, documentation, registry=_REGISTRY)
    except ValueError:
        from prometheus_client import REGISTRY

        existing = REGISTRY._names_to_collectors.get(name)
        if existing is None:
            raise
        return existing  # type: ignore[return-value]


def _gauge(name: str, documentation: str) -> Gauge:
    try:
        return Gauge(name, documentation, registry=_REGISTRY)
    except ValueError:
        from prometheus_client import REGISTRY

        existing = REGISTRY._names_to_collectors.get(name)
        if existing is None:
            raise
        return existing  # type: ignore[return-value]


SEARCHES_TOTAL: Counter = _counter(
    "botmonedas_searches_total", "Búsquedas en el mercado", ("result",)
)
DECISIONS_TOTAL: Counter = _counter(
    "botmonedas_decisions_total", "Decisiones del motor", ("outcome",)
)
TRADES_TOTAL: Counter = _counter("botmonedas_trades_total", "Operaciones ejecutadas", ("kind",))
MARGIN_OBSERVED: Histogram = _histogram(
    "botmonedas_margin_pct", "Margen estimado (fracción) en cada decisión"
)
BREAKER_STATE: Gauge = _gauge(
    "botmonedas_circuit_breaker_open", "1 si el circuit breaker está abierto"
)
DAILY_SPEND_COINS: Gauge = _gauge("botmonedas_daily_spend_coins", "Gasto acumulado hoy (monedas)")
PNL_COINS: Gauge = _gauge("botmonedas_pnl_coins", "P&L acumulado (monedas)")


def render_metrics() -> bytes:
    """Serializa todas las métricas en formato Prometheus."""
    return generate_latest(_REGISTRY)
