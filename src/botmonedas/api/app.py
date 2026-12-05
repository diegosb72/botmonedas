"""Factory de la aplicación FastAPI (dashboard M6 + métricas M7)."""

from __future__ import annotations

from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.responses import PlainTextResponse

from botmonedas.api.dashboard import build_router, require_auth
from botmonedas.config import Settings, get_settings
from botmonedas.core.metrics import render_metrics
from botmonedas.store.db import make_session_factory


def create_app(settings: Settings | None = None, session_factory: object | None = None) -> FastAPI:
    """Crea la app; inyectable en tests con SQLite temporal y token fijo."""
    resolved_settings = settings or get_settings()
    factory = session_factory or make_session_factory(resolved_settings.database_url)
    app = FastAPI(title="botmonedas", version="0.1.0")

    router = build_router(resolved_settings, factory)  # type: ignore[arg-type]
    app.include_router(router)
    app.state.settings = resolved_settings
    app.state.session_factory = factory
    app.state.breaker = router._breaker_for_dashboard  # type: ignore[attr-defined]

    @app.get("/metrics", response_class=PlainTextResponse, include_in_schema=False)
    def metrics(authorization: str | None = Header(default=None)) -> Response:
        # Mismas credenciales que el dashboard; Prometheus debe enviar el Bearer.
        try:
            require_auth(resolved_settings, authorization)
        except HTTPException as exc:
            return PlainTextResponse(str(exc.detail), status_code=exc.status_code)
        return Response(content=render_metrics(), media_type="text/plain; version=0.0.4")

    return app
