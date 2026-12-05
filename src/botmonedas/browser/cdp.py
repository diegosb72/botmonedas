"""Loop de mercado vía CDP: el fetch se ejecuta DENTRO de la página.

Ejecutar ``fetch`` desde el contexto de la Web App (con ``credentials:
include``) reutiliza cookies, headers y fingerprint del navegador real,
en vez de reproducirlos desde fuera. Playwright implementa ``evaluate``
sobre CDP (``Runtime.evaluate``); aquí solo orquestamos la llamada y
devolvemos (status, cuerpo parseado) sin interpretar el payload: eso es
trabajo del parser fail-closed de ``market.parser``.
"""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, Any

from botmonedas.config import HTTP_TIMEOUT_SECONDS
from botmonedas.market.errors import MarketTransportError

if TYPE_CHECKING:
    from playwright.async_api import Page

# JS que se evalúa en la página: hace el fetch y devuelve status + texto.
_FETCH_JS = """
async ({url, method, body}) => {
  const opts = {method, credentials: 'include',
                headers: {'Accept': 'application/json'}};
  if (body !== null && body !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  const resp = await fetch(url, opts);
  const text = await resp.text();
  return {status: resp.status, text};
}
"""


async def fetch_in_page(
    page: Page,
    path: str,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    timeout_seconds: float = HTTP_TIMEOUT_SECONDS,
) -> tuple[int, Any]:
    """Ejecuta una petición autenticada dentro de la página vía CDP.

    Devuelve ``(status, payload)`` donde payload es el JSON parseado, o el
    texto crudo si la respuesta no era JSON (el parser decidirá: fail-closed).
    Lanza :class:`MarketTransportError` si la propia llamada CDP falla.
    """
    url = path if path.startswith("http") else _absolute_url(page, path)
    try:
        result = await asyncio.wait_for(
            page.evaluate(_FETCH_JS, {"url": url, "method": method, "body": body}),
            timeout=timeout_seconds,
        )
    except Exception as exc:  # timeout, página cerrada, JS roto...
        raise MarketTransportError(f"fetch in-page falló ({method} {path}): {exc}") from exc

    status = int(result["status"])
    text = result.get("text") or ""
    if not text:
        return status, {}
    try:
        return status, json.loads(text)
    except json.JSONDecodeError:
        return status, text


def _absolute_url(page: Page, path: str) -> str:
    """Resuelve rutas relativas contra el origen de la Web App abierta."""
    current = page.url or ""
    if "://" not in current:
        raise MarketTransportError(
            "La página no está en la Web App: navega primero (goto_webapp) "
            f"antes de llamar a rutas relativas. URL actual: {current!r}"
        )
    scheme, rest = current.split("://", 1)
    host = rest.split("/", 1)[0]
    normalized = path if path.startswith("/") else f"/{path}"
    return f"{scheme}://{host}{normalized}"
