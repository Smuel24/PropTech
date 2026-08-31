"""HTML crudo -> objetos Listing. No toca la red (se testea con HTML fijo)."""

from __future__ import annotations

from inmobiliaria.domain.listing import Listing


class FincaraizParser:
    def parse(self, html: bytes, source_url: str) -> list[Listing]:
        raise NotImplementedError
