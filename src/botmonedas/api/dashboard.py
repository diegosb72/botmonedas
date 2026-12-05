"""Rutas del dashboard (M6) y plantilla HTML mínima.

Seguridad: todo salvo ``/health`` exige ``Authorization: Bearer <token>``
(el token vive en .env; sin token configurado las rutas protegidas
responden 503: fail-closed). El dashboard se sirve pensando en acceso por
localhost/túnel SSH/VPN, nunca expuesto a Internet (ver README).
"""

from __future__ import annotations

import html
import secrets
from collections.abc import Callable

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import HTMLResponse

from botmonedas.api.schemas import DecisionOut, OkOut, PauseIn, PnlOut, StatusOut, TradeOut
from botmonedas.config import Settings
from botmonedas.core.circuit_breaker import CircuitBreaker
from botmonedas.store.db import session_scope
from botmonedas.store.ledger import LedgerRepository

SessionFactory = Callable[..., object]


def require_auth(settings: Settings, authorization: str | None = Header(default=None)) -> None:
    """Exige Bearer token; 503 si no hay token configurado (fail-closed)."""
    expected = settings.dashboard_token.get_secret_value()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="DASHBOARD_TOKEN no configurado: API protegida deshabilitada",
        )
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="No autorizado")
    provided = authorization.removeprefix("Bearer ").strip()
    if not secrets.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="No autorizado")


def build_router(settings: Settings, session_factory: SessionFactory) -> APIRouter:
    """Construye el router con las dependencias ya cerradas (factory pattern)."""
    router = APIRouter()
    breaker = CircuitBreaker(cooldown_seconds=settings.circuit_breaker_cooldown_seconds)
    router._breaker_for_dashboard = breaker  # type: ignore[attr-defined]

    def auth(authorization: str | None = Header(default=None)) -> None:
        require_auth(settings, authorization)

    # -- salud ---------------------------------------------------------------
    @router.get("/health", include_in_schema=False)
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @router.get("/ready")
    def ready() -> dict[str, str]:
        try:
            with session_scope(session_factory) as session:  # type: ignore[arg-type]
                LedgerRepository(session).get_state()
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"BD no lista: {exc}") from exc
        return {"status": "ready"}

    # -- datos ---------------------------------------------------------------
    @router.get("/api/status", response_model=StatusOut, dependencies=[Depends(auth)])
    def status() -> StatusOut:
        with session_scope(session_factory) as session:  # type: ignore[arg-type]
            repo = LedgerRepository(session)
            state = repo.get_state()
            return StatusOut(
                paused=state.paused,
                pause_reason=state.pause_reason,
                captcha_required=state.captcha_required,
                live=settings.live,
                live_trading_enabled=settings.live_trading_enabled,
                dry_run=not settings.live_trading_enabled,
                daily_spend_coins=repo.daily_spend(),
                max_daily_spend_coins=settings.max_daily_spend_coins,
                ops_last_hour=repo.ops_last_hour(),
                max_ops_per_hour=settings.max_ops_per_hour,
                pnl_coins=repo.pnl_coins(),
                inventory_count=len(repo.inventory()),
                circuit_breaker_state=breaker.state.value,
            )

    @router.get("/api/decisions", response_model=list[DecisionOut], dependencies=[Depends(auth)])
    def decisions(limit: int = 50) -> list[DecisionOut]:
        with session_scope(session_factory) as session:  # type: ignore[arg-type]
            rows = LedgerRepository(session).list_decisions(limit=max(1, min(limit, 500)))
            return [
                DecisionOut(
                    id=int(r.id),
                    listing_id=r.listing_id,
                    asset_id=r.asset_id,
                    buy_now_price=r.buy_now_price,
                    expected_resale_price=r.expected_resale_price,
                    estimated_margin_pct=r.estimated_margin_pct,
                    accepted=r.accepted,
                    reason=r.reason,
                    dry_run=r.dry_run,
                )
                for r in rows
            ]

    @router.get("/api/trades", response_model=list[TradeOut], dependencies=[Depends(auth)])
    def trades(limit: int = 50) -> list[TradeOut]:
        with session_scope(session_factory) as session:  # type: ignore[arg-type]
            rows = LedgerRepository(session).list_trades(limit=max(1, min(limit, 500)))
            return [
                TradeOut(
                    id=int(t.id),
                    listing_id=t.listing_id,
                    asset_id=t.asset_id,
                    name=t.name,
                    buy_price=t.buy_price,
                    resale_price=t.resale_price,
                    status=t.status,
                )
                for t in rows
            ]

    @router.get("/api/inventory", response_model=list[TradeOut], dependencies=[Depends(auth)])
    def inventory() -> list[TradeOut]:
        with session_scope(session_factory) as session:  # type: ignore[arg-type]
            rows = LedgerRepository(session).inventory()
            return [
                TradeOut(
                    id=int(t.id),
                    listing_id=t.listing_id,
                    asset_id=t.asset_id,
                    name=t.name,
                    buy_price=t.buy_price,
                    resale_price=t.resale_price,
                    status=t.status,
                )
                for t in rows
            ]

    @router.get("/api/pnl", response_model=PnlOut, dependencies=[Depends(auth)])
    def pnl() -> PnlOut:
        with session_scope(session_factory) as session:  # type: ignore[arg-type]
            repo = LedgerRepository(session)
            return PnlOut(
                pnl_coins=repo.pnl_coins(),
                daily_spend_coins=repo.daily_spend(),
                inventory_count=len(repo.inventory()),
            )

    # -- control -------------------------------------------------------------
    @router.post("/api/pause", response_model=OkOut, dependencies=[Depends(auth)])
    def pause(payload: PauseIn) -> OkOut:
        with session_scope(session_factory) as session:  # type: ignore[arg-type]
            repo = LedgerRepository(session)
            repo.set_paused(True, payload.reason)
            repo.record_audit("paused", payload.reason)
        breaker.trip(f"pausa manual: {payload.reason}")
        return OkOut(ok=True, detail="Bot pausado")

    @router.post("/api/resume", response_model=OkOut, dependencies=[Depends(auth)])
    def resume() -> OkOut:
        with session_scope(session_factory) as session:  # type: ignore[arg-type]
            repo = LedgerRepository(session)
            repo.set_paused(False)
            repo.record_audit("resumed", "resume desde dashboard")
        breaker.reset()
        return OkOut(ok=True, detail="Bot reanudado (breaker reseteado)")

    # -- HTML ----------------------------------------------------------------
    @router.get("/", response_class=HTMLResponse, include_in_schema=False)
    def dashboard_home(request: Request) -> HTMLResponse:
        try:
            auth()
        except HTTPException as exc:
            return HTMLResponse(
                content=_login_html(str(exc.detail)),
                status_code=exc.status_code,
            )
        with session_scope(session_factory) as session:  # type: ignore[arg-type]
            repo = LedgerRepository(session)
            state = repo.get_state()
            data = {
                "paused": state.paused,
                "captcha": state.captcha_required,
                "pnl": repo.pnl_coins(),
                "spend": repo.daily_spend(),
                "inventory": repo.inventory(),
                "decisions": repo.list_decisions(limit=20),
                "breaker": breaker.state.value,
            }
        return HTMLResponse(content=render_dashboard_html(data))

    return router


def _login_html(message: str) -> str:
    return (
        "<!doctype html><html lang='es'><head><meta charset='utf-8'>"
        "<title>botmonedas</title></head><body>"
        "<h1>botmonedas</h1><p>Introduce el token en la cabecera "
        "<code>Authorization: Bearer …</code> (p. ej. con curl) o configura "
        f"<code>DASHBOARD_TOKEN</code>.</p><p>{html.escape(message)}</p></body></html>"
    )


def render_dashboard_html(data: dict[str, object]) -> str:
    """HTML del dashboard con los datos agregados (escapado, sin JS obligatorio)."""
    paused = bool(data.get("paused"))
    captcha = bool(data.get("captcha"))
    breaker = html.escape(str(data.get("breaker", "")))
    state_badge = "PAUSADO" if paused else ("CAPTCHA" if captcha else "OPERATIVO")
    decisions_rows = "".join(
        "<tr>"
        f"<td>{int(d.id)}</td>"
        f"<td>{html.escape(str(d.listing_id))}</td>"
        f"<td>{int(d.buy_now_price)}</td>"
        f"<td>{'sí' if d.accepted else 'no'}</td>"
        f"<td>{html.escape(str(d.reason))}</td>"
        f"<td>{'dry-run' if d.dry_run else 'live'}</td>"
        "</tr>"
        for d in data.get("decisions", [])  # type: ignore[attr-defined]
    )
    inventory_rows = "".join(
        "<tr>"
        f"<td>{html.escape(str(t.name))}</td>"
        f"<td>{int(t.buy_price)}</td>"
        f"<td>{html.escape(str(t.status))}</td>"
        "</tr>"
        for t in data.get("inventory", [])  # type: ignore[attr-defined]
    )
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<title>botmonedas — dashboard</title>
<style>body{{font-family:system-ui,sans-serif;margin:2rem;background:#111;color:#eee}}
table{{border-collapse:collapse;margin:1rem 0}}td,th{{border:1px solid #444;padding:.3rem .6rem}}
.badge{{padding:.2rem .6rem;border-radius:.5rem;background:#444}}
button{{margin-right:.5rem;padding:.4rem 1rem}}</style></head>
<body>
<h1>botmonedas</h1>
<p>Estado: <span class="badge">{state_badge}</span>
· Circuit breaker: {breaker}
· P&amp;L: {html.escape(str(data.get("pnl", 0)))} monedas
· Gasto hoy: {html.escape(str(data.get("spend", 0)))} monedas</p>
<form onsubmit="event.preventDefault();fetch('/api/'+this.dataset.action,
{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{reason:'dashboard'}})}}).then(()=>location.reload())">
<button data-action="pause" onclick="this.form.dataset.action='pause'">Pausar</button>
<button data-action="resume" onclick="this.form.dataset.action='resume'">Reanudar</button>
</form>
<h2>Inventario</h2>
<table><tr><th>Jugador</th><th>Compra</th><th>Estado</th></tr>
{inventory_rows or "<tr><td colspan=3>Vacío</td></tr>"}</table>
<h2>Últimas decisiones</h2>
<table><tr><th>#</th><th>Listing</th><th>Precio</th><th>Aceptada</th><th>Motivo</th><th>Modo</th></tr>
{decisions_rows or "<tr><td colspan=6>Sin decisiones aún</td></tr>"}</table>
</body></html>"""
