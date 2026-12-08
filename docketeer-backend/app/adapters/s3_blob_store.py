"""S3-compatible BlobStore adapter (SeaweedFS S3 in local/on-prem, Amazon S3 in cloud)."""

from __future__ import annotations

from typing import Any

import aioboto3
from botocore.config import Config
from botocore.exceptions import ClientError


class S3BlobStore:
    """Async S3 BlobStore backed by aioboto3."""

    def __init__(
        self,
        *,
        bucket: str,
        endpoint_url: str | None = None,
        access_key: str = "",
        secret_key: str = "",
        region: str = "us-east-1",
    ) -> None:
        self.bucket = bucket
        self.endpoint_url = endpoint_url or None
        self.access_key = access_key
        self.secret_key = secret_key
        self.region = region
        self._session = aioboto3.Session()
        self._boto_config = Config(
            s3={"addressing_style": "path"} if self.endpoint_url else {},
            connect_timeout=5,
            read_timeout=30,
            retries={"max_attempts": 2},
        )

    def _client_kwargs(self) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "region_name": self.region,
            "config": self._boto_config,
        }
        if self.endpoint_url:
            kwargs["endpoint_url"] = self.endpoint_url
        if self.access_key and self.secret_key:
            kwargs["aws_access_key_id"] = self.access_key
            kwargs["aws_secret_access_key"] = self.secret_key
        return kwargs

    async def ensure_bucket(self) -> None:
        async with self._session.client("s3", **self._client_kwargs()) as client:
            try:
                await client.head_bucket(Bucket=self.bucket)
            except ClientError as exc:
                code = str(exc.response.get("Error", {}).get("Code", ""))
                if code in {"404", "NoSuchBucket", "NotFound"}:
                    await client.create_bucket(Bucket=self.bucket)
                else:
                    raise

    async def put_object(self, key: str, data: bytes, content_type: str) -> None:
        async with self._session.client("s3", **self._client_kwargs()) as client:
            await client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=data,
                ContentType=content_type,
            )

    async def get_object(self, key: str) -> bytes | None:
        async with self._session.client("s3", **self._client_kwargs()) as client:
            try:
                resp = await client.get_object(Bucket=self.bucket, Key=key)
                body = await resp["Body"].read()
                return bytes(body)
            except ClientError as exc:
                code = str(exc.response.get("Error", {}).get("Code", ""))
                if code in {"404", "NoSuchKey", "NotFound"}:
                    return None
                raise

    async def delete_object(self, key: str) -> None:
        async with self._session.client("s3", **self._client_kwargs()) as client:
            await client.delete_object(Bucket=self.bucket, Key=key)

    async def delete_prefix(self, prefix: str) -> int:
        deleted = 0
        async with self._session.client("s3", **self._client_kwargs()) as client:
            continuation_token: str | None = None
            while True:
                list_kwargs: dict[str, Any] = {"Bucket": self.bucket, "Prefix": prefix}
                if continuation_token:
                    list_kwargs["ContinuationToken"] = continuation_token
                resp = await client.list_objects_v2(**list_kwargs)
                contents = resp.get("Contents") or []
                keys = [{"Key": obj["Key"]} for obj in contents if "Key" in obj]
                if keys:
                    await client.delete_objects(
                        Bucket=self.bucket,
                        Delete={"Objects": keys, "Quiet": True},
                    )
                    deleted += len(keys)
                if not resp.get("IsTruncated"):
                    break
                continuation_token = resp.get("NextContinuationToken")
        return deleted

    async def health_check(self) -> None:
        async with self._session.client("s3", **self._client_kwargs()) as client:
            await client.head_bucket(Bucket=self.bucket)
