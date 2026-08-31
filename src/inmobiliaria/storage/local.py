"""RawStorage sobre disco local (lo que se usa en el sprint 1)."""

from __future__ import annotations

from pathlib import Path

from inmobiliaria.storage.base import RawStorage


class LocalRawStorage(RawStorage):
    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir)

    def save(self, key: str, data: bytes) -> str:
        raise NotImplementedError

    def exists(self, key: str) -> bool:
        raise NotImplementedError
