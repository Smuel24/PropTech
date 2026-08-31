"""Dado un listado de búsqueda, devuelve las URLs de cada anuncio."""

from __future__ import annotations

from collections.abc import Iterator


def discover_listing_urls(search_url: str, max_pages: int = 50) -> Iterator[str]:
    raise NotImplementedError
