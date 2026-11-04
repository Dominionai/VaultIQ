from typing import Protocol


class StorageError(Exception):
    """Raised when a file cannot be stored or fetched."""


class StorageObjectNotFoundError(StorageError):
    """Raised when a storage key does not point to a file."""


class FileStorage(Protocol):
    """Where uploaded files live.

    The app only talks to this interface. Moving from local disk to S3 means
    changing one setting, not rewriting the upload or ingestion code.
    """

    def save(self, key: str, data: bytes, content_type: str) -> None: ...

    def read(self, key: str) -> bytes: ...

    def delete(self, key: str) -> None: ...
