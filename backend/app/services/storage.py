"""Object storage for uploaded documents and generated reports.

Keys are opaque ("documents/<building uuid>/<uuid>", "reports/<building uuid>/<uuid>.pdf"); neither the key nor any
filesystem path is returned by the API. Downloads go through endpoints that check the object belongs to the building."""
from __future__ import annotations

import re
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from ..core.config import Settings, get_settings

_KEY = re.compile(r"^[a-z]+/[0-9a-f-]{36}/[0-9a-f]{32}(\.[a-z]{2,5})?$")


class StorageError(Exception):
    pass


class Storage(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...
    def delete_prefix(self, prefix: str) -> None: ...
    def check(self) -> None: ...


def new_key(area: str, building_id: uuid.UUID, ext: str = "") -> str:
    return f"{area}/{building_id}/{uuid.uuid4().hex}{ext}"


def _valid(key: str) -> str:
    if not _KEY.match(key):
        raise StorageError("Invalid storage key")
    return key


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root.resolve()

    def _path(self, key: str) -> Path:
        p = (self.root / _valid(key)).resolve()
        if self.root not in p.parents:
            raise StorageError("Invalid storage key")
        return p

    def put(self, key: str, data: bytes, content_type: str) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(p)

    def get(self, key: str) -> bytes:
        p = self._path(key)
        if not p.is_file():
            raise StorageError("Stored file is missing")
        return p.read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def delete_prefix(self, prefix: str) -> None:
        import shutil
        if not re.match(r"^[a-z]+/[0-9a-f-]{36}/?$", prefix):
            raise StorageError("Invalid storage prefix")
        shutil.rmtree(self.root / prefix, ignore_errors=True)

    def check(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        probe = self.root / ".ready"
        probe.write_bytes(b"ok")
        probe.unlink()


class S3Storage:
    """MinIO or any S3-compatible service."""

    def __init__(self, s: Settings):
        import boto3
        from botocore.config import Config
        self.bucket = s.s3_bucket
        self.client = boto3.client("s3", endpoint_url=s.s3_endpoint_url, aws_access_key_id=s.s3_access_key,
                                   aws_secret_access_key=s.s3_secret_key, region_name=s.s3_region,
                                   config=Config(signature_version="s3v4", retries={"max_attempts": 3, "mode": "standard"},
                                                 connect_timeout=5, read_timeout=30))

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self.client.put_object(Bucket=self.bucket, Key=_valid(key), Body=data, ContentType=content_type)

    def get(self, key: str) -> bytes:
        try:
            return self.client.get_object(Bucket=self.bucket, Key=_valid(key))["Body"].read()
        except self.client.exceptions.NoSuchKey as e:
            raise StorageError("Stored file is missing") from e

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=_valid(key))

    def delete_prefix(self, prefix: str) -> None:
        if not re.match(r"^[a-z]+/[0-9a-f-]{36}/?$", prefix):
            raise StorageError("Invalid storage prefix")
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            objs = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if objs:
                self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": objs})

    def check(self) -> None:
        self.client.head_bucket(Bucket=self.bucket)


@lru_cache
def get_storage() -> Storage:
    s = get_settings()
    if s.storage_backend == "s3":
        return S3Storage(s)
    return LocalStorage(s.storage_dir)


def delete_building(building_id: uuid.UUID) -> None:
    st = get_storage()
    for area in ("documents", "reports"):
        st.delete_prefix(f"{area}/{building_id}/")
