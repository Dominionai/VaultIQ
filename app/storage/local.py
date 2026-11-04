import os
import tempfile
from pathlib import Path

from app.storage.base import StorageError, StorageObjectNotFoundError


class LocalFileStorage:
    """Store files on local disk under one root directory."""

    def __init__(self, root: str | Path) -> None:
        self._root = Path(root).resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, key: str) -> Path:
        """Turn a storage key into a path that is guaranteed to stay inside
        the root, so a key like "../../etc/passwd" can never escape it."""

        path = (self._root / key).resolve()

        if not path.is_relative_to(self._root):
            raise StorageError("Invalid storage key.")

        return path

    def save(self, key: str, data: bytes, content_type: str) -> None:
        path = self._resolve(key)
        path.parent.mkdir(parents=True, exist_ok=True)

        # Write to a temporary file first, then rename. A crash halfway
        # through never leaves a half-written file under the real name.
        fd, temp_name = tempfile.mkstemp(dir=path.parent)

        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)

            os.replace(temp_name, path)
        except OSError as exc:
            Path(temp_name).unlink(missing_ok=True)
            raise StorageError("Could not write the file.") from exc

    def read(self, key: str) -> bytes:
        path = self._resolve(key)

        try:
            return path.read_bytes()
        except FileNotFoundError:
            raise StorageObjectNotFoundError(key) from None
        except OSError as exc:
            raise StorageError("Could not read the file.") from exc

    def delete(self, key: str) -> None:
        self._resolve(key).unlink(missing_ok=True)
