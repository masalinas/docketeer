"""BlobStore port for S3-compatible object storage."""

from __future__ import annotations

from typing import Protocol


class BlobStore(Protocol):
    """Port abstracting raw and parsed document object storage."""

    async def ensure_bucket(self) -> None:
        """Ensure the configured target bucket exists idempotently."""
        ...

    async def put_object(self, key: str, data: bytes, content_type: str) -> None:
        """Upload raw object bytes to the given key."""
        ...

    async def get_object(self, key: str) -> bytes | None:
        """Retrieve object bytes for key, or None if not found."""
        ...

    async def delete_object(self, key: str) -> None:
        """Delete a single object key if present."""
        ...

    async def delete_prefix(self, prefix: str) -> int:
        """Delete all objects matching prefix and return count deleted."""
        ...

    async def health_check(self) -> None:
        """Raise an exception if object storage is unreachable."""
        ...
