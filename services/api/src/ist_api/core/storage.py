"""Async S3 object storage adapter (aioboto3 15.5.0) for RustFS dev & AWS S3 ap-south-1."""

from __future__ import annotations

import contextlib
from typing import Any, cast

import aioboto3
from botocore.config import Config
from botocore.exceptions import ClientError

from ist_api.core.config import settings


class S3StorageClient:
    """S3-compatible storage client supporting local RustFS (path style) and AWS S3 ap-south-1."""

    def __init__(self) -> None:
        self._session = aioboto3.Session(
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            region_name=settings.s3_region,
        )
        self._config = Config(
            signature_version="s3v4",
            s3={"addressing_style": settings.s3_addressing_style},
        )
        self._ensured_buckets: set[str] = set()

    def _client_kwargs(self, *, presign: bool = False) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "service_name": "s3",
            "region_name": settings.s3_region,
            "config": self._config,
        }
        endpoint = (
            (settings.s3_public_endpoint or settings.s3_endpoint_url)
            if presign
            else settings.s3_endpoint_url
        )
        if endpoint:
            kwargs["endpoint_url"] = endpoint
        return kwargs

    async def ensure_bucket_exists(self, bucket: str | None = None) -> None:
        """Create the configured S3/RustFS bucket and dev CORS policy idempotently."""
        target_bucket = bucket or settings.s3_bucket
        if target_bucket in self._ensured_buckets:
            return
        async with self._session.client(**self._client_kwargs()) as s3:
            try:
                await s3.head_bucket(Bucket=target_bucket)
            except ClientError:
                create_kwargs: dict[str, Any] = {"Bucket": target_bucket}
                if not settings.s3_endpoint_url and settings.s3_region != "us-east-1":
                    create_kwargs["CreateBucketConfiguration"] = {
                        "LocationConstraint": settings.s3_region
                    }
                try:
                    await s3.create_bucket(**create_kwargs)
                except ClientError:
                    await s3.head_bucket(Bucket=target_bucket)
            if settings.s3_endpoint_url:
                with contextlib.suppress(ClientError, AttributeError, TypeError):
                    await s3.put_bucket_cors(
                        Bucket=target_bucket,
                        CORSConfiguration={
                            "CORSRules": [
                                {
                                    "AllowedOrigins": list(settings.cors_origins),
                                    "AllowedMethods": ["GET", "PUT", "HEAD"],
                                    "AllowedHeaders": ["*"],
                                    "ExposeHeaders": ["ETag"],
                                    "MaxAgeSeconds": 3600,
                                }
                            ]
                        },
                    )
        self._ensured_buckets.add(target_bucket)

    async def create_presigned_put_url(
        self,
        *,
        object_key: str,
        content_type: str,
        expires_in: int = 300,
        bucket: str | None = None,
    ) -> str:
        """Generate a short-lived presigned PUT URL compatible with RustFS and AWS S3."""
        target_bucket = bucket or settings.s3_bucket
        await self.ensure_bucket_exists(target_bucket)
        async with self._session.client(**self._client_kwargs(presign=True)) as s3:
            url = await s3.generate_presigned_url(
                ClientMethod="put_object",
                Params={
                    "Bucket": target_bucket,
                    "Key": object_key,
                    "ContentType": content_type,
                },
                ExpiresIn=expires_in,
            )
            return cast(str, url)

    async def create_presigned_get_url(
        self,
        *,
        object_key: str,
        expires_in: int = 300,
        bucket: str | None = None,
    ) -> str:
        """Generate a short-lived presigned GET URL."""
        target_bucket = bucket or settings.s3_bucket
        async with self._session.client(**self._client_kwargs(presign=True)) as s3:
            url = await s3.generate_presigned_url(
                ClientMethod="get_object",
                Params={"Bucket": target_bucket, "Key": object_key},
                ExpiresIn=expires_in,
            )
            return cast(str, url)

    async def put_object_bytes(
        self,
        *,
        object_key: str,
        data: bytes,
        content_type: str,
        bucket: str | None = None,
    ) -> None:
        """Upload raw object bytes directly (used by server-side verification/tests)."""
        target_bucket = bucket or settings.s3_bucket
        async with self._session.client(**self._client_kwargs()) as s3:
            await s3.put_object(
                Bucket=target_bucket,
                Key=object_key,
                Body=data,
                ContentType=content_type,
            )

    async def head_object(self, *, object_key: str, bucket: str | None = None) -> dict[str, Any]:
        """Fetch object metadata to confirm upload exists."""
        target_bucket = bucket or settings.s3_bucket
        async with self._session.client(**self._client_kwargs()) as s3:
            res = await s3.head_object(Bucket=target_bucket, Key=object_key)
            return cast(dict[str, Any], res)

    async def get_object_bytes(
        self,
        *,
        object_key: str,
        bucket: str | None = None,
        max_bytes: int = 10 * 1024 * 1024,
    ) -> tuple[bytes, str]:
        """Fetch encrypted object bytes and content-type in memory via aioboto3."""
        target_bucket = bucket or settings.s3_bucket
        async with self._session.client(**self._client_kwargs()) as s3:
            res = await s3.get_object(Bucket=target_bucket, Key=object_key)
            content_type = str(res.get("ContentType") or "application/octet-stream")
            body = res["Body"]
            raw = await body.read(max_bytes + 1)
            if len(raw) > max_bytes:
                raise ValueError("Uploaded object exceeds maximum allowed 10 MB OCR size.")
            return bytes(raw), content_type
