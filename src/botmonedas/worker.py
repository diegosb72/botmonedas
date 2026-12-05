"""Worker: orquestador APScheduler (scan, keepalive, relist, informe).

Un solo proceso async dueño del navegador. Jobs:
- ``scan`` cada ``SCAN_INTERVAL_MINUTES``: scanner solo lectura -> motor
  dry-run (M2+M3). En live ejecuta además las compras aceptadas (M4).
- ``keepalive`` cada 10 min (M1).
- ``relist`` cada 30 min: inventario comprado (M5, dry-run si procede).
- ``daily_report`` 21:00 Europe/Madrid por Discord (M3/M7).
- ``heartbeat`` cada minuto para el healthcheck de Docker.

``--once`` ejecuta un único escaneo y termina (smoke test manual).
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from botmonedas.browser.keepalive import keepalive
from botmonedas.browser.session import PersistentBrowser
from botmonedas.config import (
    KEEPALIVE_INTERVAL_SECONDS,
    WORKER_HEARTBEAT_PATH,
    Settings,
)
from botmonedas.core.circuit_breaker import CircuitBreaker
from botmonedas.core.logging import configure_logging, get_logger
from botmonedas.core.metrics import DAILY_SPEND_COINS, PNL_COINS
from botmonedas.core.ratelimit import RateLimiter, build_redis_rate_limiter
from botmonedas.market.client import CdpMarketClient
from botmonedas.market.filters import SearchFilter
from botmonedas.market.scanner import MarketScanner
from botmonedas.notify.discord import DiscordNotifier
from botmonedas.store.db import make_session_factory, session_scope
from botmonedas.store.ledger import LedgerRepository
from botmonedas.trader.bin import BuyNowExecutor
from botmonedas.trader.engine import DecisionEngine
from botmonedas.trader.relist import RelistExecutor
from botmonedas.trader.report import build_daily_report

log = get_logger(__name__)

RELIST_INTERVAL_MINUTES: int = 30  # revisión de inventario sin martillear el mercado
HEARTBEAT_INTERVAL_SECONDS: int = 60


def _touch_heartbeat() -> None:
    Path(WORKER_HEARTBEAT_PATH).touch()


def _default_filter(settings: Settings) -> SearchFilter:
    return SearchFilter(
        min_buy_now_coins=settings.scan_min_price_coins,
        max_buy_now_coins=settings.scan_max_price_coins,
        min_rating=settings.scan_min_rating,
    )


async def run_once(settings: Settings) -> int:
    """Un escaneo aislado (con motor dry-run) para validar M2/M3 a mano."""
    factory = make_session_factory(settings.database_url)
    limiter = build_redis_rate_limiter(settings.redis_url)
    breaker = CircuitBreaker(cooldown_seconds=settings.circuit_breaker_cooldown_seconds)
    notifier = DiscordNotifier(settings.discord_webhook_url.get_secret_value())
    engine = DecisionEngine(settings, factory)

    async with PersistentBrowser(settings) as browser:
        client = CdpMarketClient(settings, limiter, lambda: browser.page)
        scanner = MarketScanner(client, factory, breaker, notifier, engine)
        result = await scanner.scan_once(
            _default_filter(settings), settings.expected_resale_price_coins
        )
    log.info(
        "Escaneo --once terminado",
        extra={
            "extra_fields": {
                "ok": result.ok,
                "found": result.found,
                "decisions": result.decisions_made,
                "detail": result.detail,
            }
        },
    )
    return 0 if result.ok else 1


async def run_worker(settings: Settings) -> None:
    """Loop principal del worker (bloquea hasta señal de parada)."""
    from apscheduler.schedulers.asyncio import AsyncIOScheduler

    factory = make_session_factory(settings.database_url)
    try:
        limiter: RateLimiter = build_redis_rate_limiter(settings.redis_url)
    except Exception as exc:
        # Fail-closed: sin Redis no hay límites persistentes -> no operar.
        log.critical(
            "Redis no disponible; el worker no arranca (fail-closed)",
            extra={"extra_fields": {"detail": str(exc)}},
        )
        raise
    breaker = CircuitBreaker(cooldown_seconds=settings.circuit_breaker_cooldown_seconds)
    notifier = DiscordNotifier(settings.discord_webhook_url.get_secret_value())
    engine = DecisionEngine(settings, factory)

    async with PersistentBrowser(settings) as browser:
        client = CdpMarketClient(settings, limiter, lambda: browser.page)
        scanner = MarketScanner(client, factory, breaker, notifier, engine)
        BuyNowExecutor(settings, client, factory, limiter)
        relist_executor = RelistExecutor(settings, client, factory)

        async def scan_job() -> None:
            result = await scanner.scan_once(
                _default_filter(settings), settings.expected_resale_price_coins
            )
            # M4: el scanner ya pasó las decisiones ACEPTADAS al ejecutor
            # (en dry-run bin.py solo loguea la intención). Aquí solo se
            # audita el resultado de la pasada.
            if result.ok:
                log.info(
                    "Pasada de escaneo completada",
                    extra={"extra_fields": {"decisions": result.decisions_made}},
                )

        async def keepalive_job() -> None:
            await keepalive(browser, factory, notifier)

        async def relist_job() -> None:
            results = await relist_executor.relist_inventory()
            for item in results:
                log.info(
                    "Relist revisado",
                    extra={
                        "extra_fields": {
                            "trade_id": item.trade_id,
                            "reason": item.reason,
                            "price": item.price_coins,
                        }
                    },
                )

        async def report_job() -> None:
            report = build_daily_report(factory)
            await notifier.send(report, level="info")
            with session_scope(factory) as session:
                repo = LedgerRepository(session)
                DAILY_SPEND_COINS.set(repo.daily_spend())
                PNL_COINS.set(repo.pnl_coins())

        scheduler = AsyncIOScheduler(timezone=settings.timezone)
        scheduler.add_job(
            scan_job,
            "interval",
            minutes=settings.scan_interval_minutes,
            id="scan",
            max_instances=1,
            coalesce=True,
        )
        scheduler.add_job(
            keepalive_job,
            "interval",
            seconds=KEEPALIVE_INTERVAL_SECONDS,
            id="keepalive",
            max_instances=1,
            coalesce=True,
        )
        scheduler.add_job(
            relist_job,
            "interval",
            minutes=RELIST_INTERVAL_MINUTES,
            id="relist",
            max_instances=1,
            coalesce=True,
        )
        scheduler.add_job(
            report_job, "cron", hour=21, minute=0, id="daily_report", max_instances=1, coalesce=True
        )
        scheduler.add_job(
            lambda: _touch_heartbeat(),
            "interval",
            seconds=HEARTBEAT_INTERVAL_SECONDS,
            id="heartbeat",
        )
        _touch_heartbeat()
        scheduler.start()
        log.info(
            "Worker arrancado",
            extra={
                "extra_fields": {
                    "live": settings.live,
                    "live_trading_enabled": settings.live_trading_enabled,
                    "scan_interval_min": settings.scan_interval_minutes,
                }
            },
        )
        try:
            while True:
                await asyncio.sleep(3600)
        finally:
            scheduler.shutdown(wait=False)


def main(argv: list[str] | None = None) -> None:
    """Punto de entrada CLI del worker."""
    configure_logging()
    parser = argparse.ArgumentParser(prog="botmonedas-worker")
    parser.add_argument(
        "--once", action="store_true", help="Ejecuta un único escaneo (dry-run) y termina"
    )
    parser.parse_args(argv)
    raise SystemExit(
        "Worker de mercado deshabilitado en M0; requiere aprobación de los siguientes hitos"
    )


if __name__ == "__main__":
    main()
