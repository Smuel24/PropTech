"""Modelo de dominio: un anuncio ya normalizado. Sin dependencias externas."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Listing:
    # TODO: campos -> url, titulo, precio, area_m2, habitaciones, banos, barrio, tipo, fecha
    ...
