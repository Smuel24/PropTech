"""Interfaz de almacenamiento del HTML crudo.

La ingesta depende de esta abstracción, no de S3 ni del disco. Cambiar de
destino = inyectar otra implementación, sin tocar la ingesta.
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class RawStorage(ABC):
    @abstractmethod
    def save(self, key: str, data: bytes) -> str:
        """Guarda `data` bajo `key`. Idempotente. Devuelve la ruta/URI final."""

    @abstractmethod
    def exists(self, key: str) -> bool:
        """True si ya hay algo guardado bajo `key`."""
