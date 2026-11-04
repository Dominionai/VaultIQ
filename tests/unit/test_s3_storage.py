"""S3 storage, tested with a fake boto3 so no AWS account or network is needed."""

import sys
import types

import pytest

from app.storage.base import StorageError, StorageObjectNotFoundError
from app.storage.s3 import S3FileStorage


class NoSuchKey(Exception):
    pass


class FakeBody:
    def __init__(self, data):
        self._data = data

    def read(self):
        return self._data


class FakeS3Client:
    def __init__(self):
        self.objects: dict[tuple[str, str], dict] = {}
        self.exceptions = types.SimpleNamespace(NoSuchKey=NoSuchKey)
        self.fail_with: Exception | None = None

    def _maybe_fail(self):
        if self.fail_with is not None:
            raise self.fail_with

    def put_object(self, **kwargs):
        self._maybe_fail()
        self.objects[(kwargs["Bucket"], kwargs["Key"])] = kwargs

    def get_object(self, *, Bucket, Key):
        self._maybe_fail()

        if (Bucket, Key) not in self.objects:
            raise NoSuchKey(Key)

        return {"Body": FakeBody(self.objects[(Bucket, Key)]["Body"])}

    def delete_object(self, *, Bucket, Key):
        self._maybe_fail()
        self.objects.pop((Bucket, Key), None)


@pytest.fixture
def s3(monkeypatch):
    client = FakeS3Client()
    created = {}

    def fake_client(service, region_name=None):
        created["service"] = service
        created["region"] = region_name
        return client

    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(client=fake_client))

    storage = S3FileStorage("vaultiq-bucket", "eu-west-1")
    storage.fake_client = client
    storage.created = created
    return storage


def test_client_is_created_for_s3_in_the_given_region(s3):
    assert s3.created == {"service": "s3", "region": "eu-west-1"}


def test_save_encrypts_and_records_the_content_type(s3):
    s3.save("documents/finance/a.pdf", b"data", "application/pdf")

    stored = s3.fake_client.objects[("vaultiq-bucket", "documents/finance/a.pdf")]
    assert stored["Body"] == b"data"
    assert stored["ContentType"] == "application/pdf"
    assert stored["ServerSideEncryption"] == "AES256"


def test_save_then_read_round_trips(s3):
    s3.save("a.txt", b"hello", "text/plain")

    assert s3.read("a.txt") == b"hello"


def test_reading_a_missing_object_raises_not_found(s3):
    with pytest.raises(StorageObjectNotFoundError):
        s3.read("missing.txt")


def test_delete_removes_the_object(s3):
    s3.save("a.txt", b"x", "text/plain")

    s3.delete("a.txt")

    with pytest.raises(StorageObjectNotFoundError):
        s3.read("a.txt")


@pytest.mark.parametrize("operation", ["save", "read", "delete"])
def test_aws_failures_become_storage_errors_without_details(s3, operation):
    s3.fake_client.fail_with = RuntimeError("AccessDenied: arn:aws:iam::123456789012:role/secret")

    calls = {
        "save": lambda: s3.save("a.txt", b"x", "text/plain"),
        "read": lambda: s3.read("a.txt"),
        "delete": lambda: s3.delete("a.txt"),
    }

    with pytest.raises(StorageError) as exc_info:
        calls[operation]()

    assert "arn:aws" not in str(exc_info.value)


def test_a_clear_error_appears_when_boto3_is_not_installed(monkeypatch):
    monkeypatch.setitem(sys.modules, "boto3", None)

    with pytest.raises(StorageError, match="uv sync --extra aws"):
        S3FileStorage("bucket")
