"""RawStorage sobre S3 (boto3). Misma interfaz que LocalRawStorage."""

from __future__ import annotations

from inmobiliaria.storage.base import RawStorage


class S3RawStorage(RawStorage):
    def __init__(self, bucket: str, prefix: str = "") -> None:
        self.bucket = bucket
        self.prefix = prefix

    def save(self, key: str, data: bytes) -> str:
        raise NotImplementedError

    def exists(self, key: str) -> bool:
        raise NotImplementedError
