"""Parser fail-closed de respuestas del mercado (regla n.º 4).

IMPORTANTE (ver docs/CHECKLIST_VERIFICACION_MANUAL.md): los nombres de
campo de ``FIELD_MAP`` son el contrato *esperado* según la forma histórica
de la API de Ultimate Team, pero deben validarse contra tráfico real de
FC27 capturado con mitmproxy antes de M4. Si un campo requerido falta o
llega con otro tipo, se lanza :class:`ParseError` y el bot para: nunca se
asumen valores por defecto para datos de dinero.

Para adaptar el parser tras la captura basta tocar ``FIELD_MAP``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from botmonedas.market.errors import ParseError

# Campo de nivel superior que contiene la lista de subastas.
AUCTIONS_KEY: str = "auctionInfo"

# Mapeo canónico -> nombre en la respuesta (validar con captura real).
FIELD_MAP: dict[str, str] = {
    "listing_id": "id",
    "asset_id": "assetId",
    "name": "name",
    "rating": "rating",
    "position": "position",
    "buy_now_price": "buyNowPrice",
    "current_bid": "currentBid",
    "bid_count": "bids",
    "expires_at": "expires",
}

# Campos sin los cuales no se puede decidir de forma segura.
REQUIRED_FIELDS: frozenset[str] = frozenset(
    {"listing_id", "asset_id", "rating", "position", "buy_now_price"}
)


@dataclass(frozen=True, slots=True)
class Listing:
    """Una subasta parseada y validada."""

    listing_id: str
    asset_id: int
    name: str
    rating: int
    position: str
    buy_now_price: int
    current_bid: int = 0
    bid_count: int = 0
    expires_at: datetime | None = None


def _require_int(value: Any, field: str, where: str) -> int:
    # bool es subclase de int en Python: rechazarlo explícitamente.
    if isinstance(value, bool) or not isinstance(value, int):
        raise ParseError(
            f"{where}: '{field}' debe ser int, llegó {type(value).__name__}: {value!r}"
        )
    return value


def _require_str(value: Any, field: str, where: str) -> str:
    if not isinstance(value, str) or not value:
        raise ParseError(f"{where}: '{field}' debe ser str no vacío, llegó {value!r}")
    return value


def parse_listing(item: Any, index: int) -> Listing:
    """Parsea un elemento de ``auctionInfo``; fail-closed ante cualquier desviación."""
    where = f"{AUCTIONS_KEY}[{index}]"
    if not isinstance(item, dict):
        raise ParseError(f"{where}: se esperaba objeto JSON, llegó {type(item).__name__}")

    for canonical in REQUIRED_FIELDS:
        wire = FIELD_MAP[canonical]
        if wire not in item:
            raise ParseError(f"{where}: falta campo requerido '{wire}' ({canonical})")

    raw_id = item[FIELD_MAP["listing_id"]]
    if isinstance(raw_id, bool) or not isinstance(raw_id, (str, int)):
        raise ParseError(f"{where}: id con tipo inesperado {type(raw_id).__name__}")
    listing_id = str(raw_id)
    if not listing_id:
        raise ParseError(f"{where}: id vacío")

    asset_id = _require_int(item[FIELD_MAP["asset_id"]], FIELD_MAP["asset_id"], where)
    rating = _require_int(item[FIELD_MAP["rating"]], FIELD_MAP["rating"], where)
    if not (0 <= rating <= 99):
        raise ParseError(f"{where}: rating fuera de rango: {rating}")
    position = _require_str(item[FIELD_MAP["position"]], FIELD_MAP["position"], where)
    buy_now = _require_int(item[FIELD_MAP["buy_now_price"]], FIELD_MAP["buy_now_price"], where)
    if buy_now < 0:
        raise ParseError(f"{where}: buyNowPrice negativo: {buy_now}")

    # Opcionales: si están presentes deben ser válidos; si faltan, 0/"".
    name_value = item.get(FIELD_MAP["name"], "")
    if not isinstance(name_value, str):
        raise ParseError(f"{where}: 'name' debe ser str si está presente")
    current_bid = 0
    if FIELD_MAP["current_bid"] in item and item[FIELD_MAP["current_bid"]] is not None:
        current_bid = _require_int(item[FIELD_MAP["current_bid"]], FIELD_MAP["current_bid"], where)
    bid_count = 0
    if FIELD_MAP["bid_count"] in item and item[FIELD_MAP["bid_count"]] is not None:
        bid_count = _require_int(item[FIELD_MAP["bid_count"]], FIELD_MAP["bid_count"], where)

    expires_at: datetime | None = None
    raw_expiry = item.get(FIELD_MAP["expires_at"])
    if raw_expiry is not None:
        if not isinstance(raw_expiry, str):
            raise ParseError(f"{where}: 'expires' debe ser str ISO-8601 si está presente")
        try:
            expires_at = datetime.fromisoformat(raw_expiry.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ParseError(f"{where}: 'expires' no es ISO-8601 válido: {raw_expiry!r}") from exc

    return Listing(
        listing_id=listing_id,
        asset_id=asset_id,
        name=name_value,
        rating=rating,
        position=position,
        buy_now_price=buy_now,
        current_bid=current_bid,
        bid_count=bid_count,
        expires_at=expires_at,
    )


def parse_search_response(payload: Any) -> list[Listing]:
    """Parsea la respuesta completa de búsqueda; fail-closed (regla n.º 4)."""
    if not isinstance(payload, dict):
        raise ParseError(f"respuesta de búsqueda no es objeto JSON: {type(payload).__name__}")
    if AUCTIONS_KEY not in payload:
        raise ParseError(
            f"respuesta sin clave requerida '{AUCTIONS_KEY}'; claves presentes: "
            f"{sorted(payload.keys())}"
        )
    auctions = payload[AUCTIONS_KEY]
    if not isinstance(auctions, list):
        raise ParseError(f"'{AUCTIONS_KEY}' debe ser una lista, llegó {type(auctions).__name__}")
    return [parse_listing(item, idx) for idx, item in enumerate(auctions)]


def parse_purchase_confirmation(payload: Any) -> str:
    """Valida la confirmación de compra y devuelve el listing_id confirmado.

    Fail-closed: sin un id explícito en la respuesta NO se registra la
    compra como ejecutada (mejor auditar a mano que inventar un éxito).
    """
    if not isinstance(payload, dict):
        raise ParseError(f"confirmación de compra no es objeto JSON: {type(payload).__name__}")
    wire = FIELD_MAP["listing_id"]
    if wire not in payload or payload[wire] in (None, ""):
        raise ParseError(
            f"confirmación de compra sin '{wire}'; claves presentes: {sorted(payload.keys())}"
        )
    value = payload[wire]
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ParseError(f"'{wire}' de confirmación con tipo inesperado {type(value).__name__}")
    return str(value)
