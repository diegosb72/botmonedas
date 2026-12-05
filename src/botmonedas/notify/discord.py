"""Alertas por Discord vía webhook (M7).

Sin webhook configurado, las alertas quedan en el log (no se inventa
ningún destino). El contenido se recorta al límite seguro de la API.
"""

from __future__ import annotations

from typing import Any

import httpx

from botmonedas.config import DISCORD_MAX_CONTENT_CHARS, HTTP_TIMEOUT_SECONDS
from botmonedas.core.logging import get_logger

log = get_logger(__name__)

_LEVEL_PREFIX: dict[str, str] = {
    "info": "ℹ️",
    "warning": "⚠️",
    "critical": "🚨",
}


class DiscordNotifier:
    """Envía mensajes a un webhook de Discord (httpx async)."""

    def __init__(
        self,
        webhook_url: str = "",
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = HTTP_TIMEOUT_SECONDS,
    ) -> None:
        self._webhook_url = webhook_url.strip()
        self._transport = transport
        self._timeout = timeout_seconds

    @property
    def enabled(self) -> bool:
        return bool(self._webhook_url)

    async def send(self, message: str, level: str = "info") -> bool:
        """Envía un mensaje; devuelve False si no hay webhook o Discord falla."""
        prefix = _LEVEL_PREFIX.get(level, "ℹ️")
        content = f"{prefix} {message}"[:DISCORD_MAX_CONTENT_CHARS]
        if not self.enabled:
            log.info(
                "Discord no configurado; alerta solo en log",
                extra={"extra_fields": {"level": level, "message": message}},
            )
            return False
        payload: dict[str, Any] = {"content": content}
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=self._timeout
            ) as client:
                response = await client.post(self._webhook_url, json=payload)
                response.raise_for_status()
            return True
        except Exception as exc:  # nunca dejar que notificar tumbe el bot
            log.error(
                "Fallo enviando alerta a Discord", extra={"extra_fields": {"detail": str(exc)}}
            )
            return False

    async def send_alert(self, message: str, level: str = "warning") -> bool:
        """Atajo semántico para alertas operativas."""
        return await self.send(message, level=level)
