from app.storage.base import StorageError, StorageObjectNotFoundError


class S3FileStorage:
    """Store files in an S3 bucket.

    Needs the optional AWS dependencies: `uv sync --extra aws`.
    Credentials come from the standard AWS chain (an IAM role on ECS or EC2,
    or environment variables locally), so no keys live in this code.
    """

    def __init__(self, bucket: str, region: str | None = None) -> None:
        try:
            import boto3
        except ImportError as exc:
            raise StorageError("boto3 is not installed. Run: uv sync --extra aws") from exc

        self._bucket = bucket
        self._client = boto3.client("s3", region_name=region)

    def save(self, key: str, data: bytes, content_type: str) -> None:
        try:
            self._client.put_object(
                Bucket=self._bucket,
                Key=key,
                Body=data,
                ContentType=content_type,
                ServerSideEncryption="AES256",
            )
        except Exception as exc:
            raise StorageError("Could not upload the file to S3.") from exc

    def read(self, key: str) -> bytes:
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=key)
            return response["Body"].read()
        except self._client.exceptions.NoSuchKey:
            raise StorageObjectNotFoundError(key) from None
        except Exception as exc:
            raise StorageError("Could not download the file from S3.") from exc

    def delete(self, key: str) -> None:
        try:
            self._client.delete_object(Bucket=self._bucket, Key=key)
        except Exception as exc:
            raise StorageError("Could not delete the file from S3.") from exc
