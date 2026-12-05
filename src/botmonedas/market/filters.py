"""Filtros de búsqueda del scanner (M2). Solo lectura: filtrar no compra."""

from __future__ import annotations

from dataclasses import dataclass, field

from botmonedas.market.parser import Listing


@dataclass(frozen=True, slots=True)
class SearchFilter:
    """Criterios de una búsqueda en el mercado.

    ``extra_params`` permite pasar parámetros validados por captura real
    (liga, nación, posición...) sin cambiar el código: los nombres de
    parámetro exactos se fijan tras el checklist de mitmproxy.
    """

    min_buy_now_coins: int = 0
    max_buy_now_coins: int | None = None
    min_rating: int = 0
    max_rating: int = 99
    positions: tuple[str, ...] = ()
    exclude_positions: tuple[str, ...] = ()
    extra_params: dict[str, str] = field(default_factory=dict)

    def validate(self) -> None:
        """Falla pronto ante filtros imposibles (mejor que buscar en vacío)."""
        if self.min_buy_now_coins < 0:
            raise ValueError("min_buy_now_coins no puede ser negativo")
        if self.max_buy_now_coins is not None and self.max_buy_now_coins < self.min_buy_now_coins:
            raise ValueError("max_buy_now_coins < min_buy_now_coins")
        if not (0 <= self.min_rating <= 99 and 0 <= self.max_rating <= 99):
            raise ValueError("rating fuera de rango 0..99")
        if self.min_rating > self.max_rating:
            raise ValueError("min_rating > max_rating")


def matches_filter(listing: Listing, filt: SearchFilter) -> bool:
    """True si el listing cumple todos los criterios del filtro."""
    if listing.buy_now_price < filt.min_buy_now_coins:
        return False
    if filt.max_buy_now_coins is not None and listing.buy_now_price > filt.max_buy_now_coins:
        return False
    if not (filt.min_rating <= listing.rating <= filt.max_rating):
        return False
    if filt.positions and listing.position not in filt.positions:
        return False
    return not (filt.exclude_positions and listing.position in filt.exclude_positions)


def apply_filter(listings: list[Listing], filt: SearchFilter) -> list[Listing]:
    """Filtra una lista conservando el orden de llegada."""
    filt.validate()
    return [item for item in listings if matches_filter(item, filt)]
