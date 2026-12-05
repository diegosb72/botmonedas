"""Arranque del dashboard: ``python -m botmonedas.api`` (o ``botmonedas-api``)."""

from __future__ import annotations

import uvicorn

from botmonedas.config import get_settings
from botmonedas.core.logging import configure_logging


def main() -> None:
    """Sirve la API con uvicorn usando la factory create_app."""
    configure_logging()
    settings = get_settings()
    uvicorn.run(
        "botmonedas.api.app:create_app",
        factory=True,
        host=settings.dashboard_host,
        port=settings.dashboard_port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
