import pytest

from app.storage.base import StorageError, StorageObjectNotFoundError
from app.storage.local import LocalFileStorage


def test_save_then_read_returns_the_same_bytes(storage):
    storage.save("documents/finance/report.pdf", b"%PDF-data", "application/pdf")

    assert storage.read("documents/finance/report.pdf") == b"%PDF-data"


def test_saving_again_replaces_the_file(storage):
    storage.save("a.txt", b"old", "text/plain")
    storage.save("a.txt", b"new", "text/plain")

    assert storage.read("a.txt") == b"new"


def test_reading_a_missing_file_raises_not_found(storage):
    with pytest.raises(StorageObjectNotFoundError):
        storage.read("nope.txt")


def test_delete_removes_the_file_and_is_safe_to_repeat(storage):
    storage.save("a.txt", b"x", "text/plain")

    storage.delete("a.txt")
    storage.delete("a.txt")

    with pytest.raises(StorageObjectNotFoundError):
        storage.read("a.txt")


@pytest.mark.parametrize(
    "key",
    ["../outside.txt", "../../etc/passwd", "documents/../../escape.txt", "/etc/passwd"],
)
def test_keys_cannot_escape_the_storage_folder(storage, key):
    with pytest.raises(StorageError):
        storage.save(key, b"x", "text/plain")

    with pytest.raises(StorageError):
        storage.read(key)


def test_no_temporary_files_are_left_behind(tmp_path):
    local = LocalFileStorage(tmp_path / "root")
    local.save("folder/a.txt", b"x", "text/plain")

    names = [path.name for path in (tmp_path / "root" / "folder").iterdir()]

    assert names == ["a.txt"]
