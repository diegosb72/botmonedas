"""Scanner de mercado (M2, solo lectura) + alimentación del motor (M3).

Orquesta: rate limiter -> cliente CDP -> parser fail-closed -> snapshots
en Postgres -> (opcional) decisión dry-run del motor. Gestiona el circuit
breaker y los errores tipados; nunca compra (comprar es trader/*).
"""

from __future__ import annotations

from dataclasses import dataclass

from botmonedas.core.circuit_breaker import CircuitBreaker, CircuitOpenError
from botmonedas.core.logging import get_logger
from botmonedas.core.metrics import DECISIONS_TOTAL, SEARCHES_TOTAL
from botmonedas.core.ratelimit import RateLimited
from botmonedas.market.client import MarketClient
from botmonedas.market.errors import MarketApiError, MarketErrorKind, ParseError
from botmonedas.market.filters import SearchFilter, apply_filter
from botmonedas.market.parser import Listing, parse_search_response
from botmonedas.notify.discord import DiscordNotifier
from botmonedas.store.db import session_scope
from botmonedas.store.ledger import LedgerRepository

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ScanResult:
    """Resultado de un escaneo (también cuando falla, para el scheduler)."""

    ok: bool
    found: int = 0
    after_filter: int = 0
    snapshots_saved: int = 0
    decisions_made: int = 0
    error_kind: MarketErrorKind | None = None
    detail: str = ""


class MarketScanner:
    """Escanea el mercado y vuelca resultados; alimenta al motor si se le da."""

    def __init__(
        self,
        client: MarketClient,
        session_factory: object,
        breaker: CircuitBreaker,
        notifier: DiscordNotifier | None = None,
        engine: object | None = None,
        buy_executor: object | None = None,
    ) -> None:
        self._client = client
        self._session_factory = session_factory
        self._breaker = breaker
        self._notifier = notifier
        self._engine = engine  # trader.engine.DecisionEngine (duck-typed a propósito)
        # trader.bin.BuyNowExecutor: recibe solo decisiones ACEPTADAS; en
        # dry-run se limita a loguear la intención (regla n.º 1).
        self._buy_executor = buy_executor

    async def scan_once(
        self,
        filt: SearchFilter,
        expected_resale_price: int | None = None,
    ) -> ScanResult:
        """Una pasada de escaneo completa; no lanza (devuelve ScanResult.error)."""
        # Parada por pausa manual o captcha pendiente de resolución humana.
        with session_scope(self._session_factory) as session:  # type: ignore[arg-type]
            repo = LedgerRepository(session)
            state = repo.get_state()
            if state.paused:
                return ScanResult(ok=False, detail=f"pausado: {state.pause_reason}")
            if state.captcha_required:
                return ScanResult(ok=False, detail="captcha pendiente de resolución manual")

        try:
            self._breaker.allow_request()
        except CircuitOpenError as exc:
            log.warning(
                "Scanner omitido: circuit breaker abierto",
                extra={"extra_fields": {"detail": str(exc)}},
            )
            return ScanResult(ok=False, detail=str(exc))

        filt.validate()
        try:
            payload = await self._client.search(filt)
        except RateLimited as exc:
            # No es fallo del mercado: es nuestro propio limiter. No tocar breaker.
            log.info(
                "Scanner omitido por rate limit propio",
                extra={"extra_fields": {"retry_after": exc.retry_after_seconds}},
            )
            return ScanResult(ok=False, detail=f"rate_limited: {exc}")
        except MarketApiError as exc:
            return await self._handle_api_error(exc)
        except Exception as exc:  # transporte CDP, red...
            self._breaker.record_failure(MarketErrorKind.TRANSPORT.value, str(exc))
            SEARCHES_TOTAL.labels(result="transport").inc()
            return ScanResult(ok=False, error_kind=MarketErrorKind.TRANSPORT, detail=str(exc))

        try:
            listings = parse_search_response(payload)
        except ParseError as exc:
            # Formato cambiado: fail-closed (regla n.º 4). Cuenta para el breaker.
            self._breaker.record_failure(MarketErrorKind.PARSE_ERROR.value, str(exc))
            SEARCHES_TOTAL.labels(result="parse_error").inc()
            with session_scope(self._session_factory) as session:  # type: ignore[arg-type]
                LedgerRepository(session).record_audit("parse_error", str(exc))
            if self._notifier is not None:
                await self._notifier.send_alert(
                    f"Parseo de búsqueda inválido (fail-closed): {exc}",
                    level="critical",
                )
            return ScanResult(ok=False, error_kind=MarketErrorKind.PARSE_ERROR, detail=str(exc))

        self._breaker.record_success()
        SEARCHES_TOTAL.labels(result="ok").inc()
        filtered = apply_filter(listings, filt)

        decisions_made = 0
        with session_scope(self._session_factory) as session:  # type: ignore[arg-type]
            repo = LedgerRepository(session)
            for listing in filtered:
                repo.record_listing_snapshot(listing)
            decisions: list[tuple[object, Listing]] = []
            if self._engine is not None:
                for listing in filtered:
                    decision = self._engine.decide(  # type: ignore[attr-defined]
                        listing, expected_resale_price
                    )
                    decisions_made += 1
                    DECISIONS_TOTAL.labels(
                        outcome="accepted" if decision.accepted else "rejected"
                    ).inc()
                    if decision.accepted:
                        decisions.append((decision, listing))
            # La sesión ya confirmó las decisiones en BD (regla n.º 6):
            # solo ahora puede ejecutarse (o simularse) la compra.
            if self._buy_executor is not None:
                for decision, listing in decisions:
                    await self._buy_executor.execute(decision, listing)  # type: ignore[attr-defined]
            repo.record_audit(
                "scan_ok",
                f"{len(listings)} listings, {len(filtered)} tras filtro",
            )

        log.info(
            "Escaneo completado",
            extra={
                "extra_fields": {
                    "found": len(listings),
                    "filtered": len(filtered),
                    "decisions": decisions_made,
                }
            },
        )
        return ScanResult(
            ok=True,
            found=len(listings),
            after_filter=len(filtered),
            snapshots_saved=len(filtered),
            decisions_made=decisions_made,
        )

    async def _handle_api_error(self, exc: MarketApiError) -> ScanResult:
        """Aplica la política por tipo de error (regla n.º 3)."""
        self._breaker.record_failure(exc.kind.value, f"HTTP {exc.status_code}")
        SEARCHES_TOTAL.labels(result=exc.kind.value).inc()
        with session_scope(self._session_factory) as session:  # type: ignore[arg-type]
            repo = LedgerRepository(session)
            if exc.kind is MarketErrorKind.CAPTCHA:
                repo.set_captcha_required(True)
            repo.record_audit(
                f"market_error_{exc.status_code}",
                str(exc),
                {"kind": exc.kind.value, "retry_after": exc.retry_after_seconds},
            )
        if self._notifier is not None and exc.kind in (
            MarketErrorKind.CAPTCHA,
            MarketErrorKind.SESSION_EXPIRED,
            MarketErrorKind.MARKET_BLOCKED,
        ):
            await self._notifier.send_alert(
                f"Error del mercado HTTP {exc.status_code} ({exc.kind.value}): {exc}. "
                "Bot en parada; revisa el runbook.",
                level="critical",
            )
        log.error(
            "Error del mercado en escaneo",
            extra={"extra_fields": {"status": exc.status_code, "kind": exc.kind.value}},
        )
        return ScanResult(ok=False, error_kind=exc.kind, detail=str(exc))
