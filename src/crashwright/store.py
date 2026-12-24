"""Where build artifacts (map files, regmaps) come from: a local directory or an S3 prefix.

Tools take an artifact *name*, never a path. Names are validated, then looked
up under one fixed root, so a tool call cannot read anything outside it.
"""
from __future__ import annotations

import os
import re
from collections import OrderedDict
from pathlib import Path
from typing import Any, Protocol

from . import mapfile
from .mapfile import MapFile
from .util import ToolError, clean

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._\-/]{0,199}")
MAX_ARTIFACT_BYTES = mapfile.MAX_MAP_BYTES


def check_name(name: Any) -> str:
    if not isinstance(name, str):
        raise ToolError("artifact name must be a string")
    if not _NAME.fullmatch(name) or ".." in name.split("/") or "//" in name or name.endswith("/"):
        raise ToolError(f"invalid artifact name {clean(name, 60)!r}: use letters, digits, '.', '_', '-' and '/' without '..'")
    return name


class Store(Protocol):
    def list(self, prefix: str, limit: int) -> list[dict[str, Any]]: ...
    def read(self, name: str, max_bytes: int) -> tuple[bytes, str]:
        """Return (content, version-tag). The tag changes when the content changes."""
        ...


class LocalStore:
    def __init__(self, root: str | os.PathLike[str]):
        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise ToolError(f"artifact directory does not exist: {root}")

    def _path(self, name: str) -> Path:
        check_name(name)
        p = (self.root / name).resolve()
        if p != self.root and self.root not in p.parents:
            raise ToolError("artifact is outside the artifact directory")
        return p

    def list(self, prefix: str, limit: int) -> list[dict[str, Any]]:
        out = []
        for p in sorted(self.root.rglob("*")):
            if not p.is_file():
                continue
            rp = p.resolve()
            if self.root not in rp.parents:
                continue  # a symlink pointing outside
            name = p.relative_to(self.root).as_posix()
            if not _NAME.fullmatch(name) or not name.startswith(prefix):
                continue
            out.append({"name": name, "bytes": p.stat().st_size})
            if len(out) >= limit:
                break
        return out

    def read(self, name: str, max_bytes: int) -> tuple[bytes, str]:
        p = self._path(name)
        if not p.is_file():
            raise ToolError(f"no such artifact: {clean(name, 80)}")
        st = p.stat()
        if st.st_size > max_bytes:
            raise ToolError(f"artifact is {st.st_size} bytes; the limit is {max_bytes}")
        return p.read_bytes(), f"{st.st_mtime_ns}-{st.st_size}"


class S3Store:
    """Reads from s3://bucket/prefix. The client is injectable so tests need no AWS."""

    def __init__(self, bucket: str, prefix: str = "", client: Any = None):
        if not bucket:
            raise ToolError("S3 bucket name is empty")
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        if self.prefix:
            self.prefix += "/"
        if client is None:
            import boto3  # imported here so local use needs no boto3

            client = boto3.client("s3")
        self.client = client

    def list(self, prefix: str, limit: int) -> list[dict[str, Any]]:
        resp = self.client.list_objects_v2(Bucket=self.bucket, Prefix=self.prefix + prefix, MaxKeys=min(limit, 1000))
        out = []
        for o in resp.get("Contents", []):
            name = o["Key"][len(self.prefix):]
            if name and _NAME.fullmatch(name):
                out.append({"name": name, "bytes": o["Size"]})
        return out[:limit]

    def read(self, name: str, max_bytes: int) -> tuple[bytes, str]:
        check_name(name)
        key = self.prefix + name
        try:
            head = self.client.head_object(Bucket=self.bucket, Key=key)
        except Exception as e:  # botocore ClientError: 404/403 look the same to the caller
            raise ToolError(f"no such artifact: {clean(name, 80)}") from e
        if head["ContentLength"] > max_bytes:
            raise ToolError(f"artifact is {head['ContentLength']} bytes; the limit is {max_bytes}")
        obj = self.client.get_object(Bucket=self.bucket, Key=key, IfMatch=head["ETag"])
        data = obj["Body"].read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ToolError(f"artifact is larger than the limit of {max_bytes} bytes")
        return data, head["ETag"]


class Artifacts:
    """A store plus a small cache of parsed map files."""

    def __init__(self, store: Store, cache_size: int = 4):
        self.store = store
        self._cache: OrderedDict[tuple[str, str], MapFile] = OrderedDict()
        self._size = cache_size

    def list(self, prefix: str = "", limit: int = 100) -> list[dict[str, Any]]:
        if prefix:
            check_name(prefix.rstrip("/") or "x")
        return self.store.list(prefix, limit)

    def text(self, name: str, max_bytes: int = MAX_ARTIFACT_BYTES) -> tuple[str, str]:
        data, tag = self.store.read(check_name(name), max_bytes)
        return data.decode("utf-8", errors="replace"), tag

    def map(self, name: str) -> MapFile:
        text, tag = self.text(name)
        key = (name, tag)
        hit = self._cache.get(key)
        if hit is not None:
            self._cache.move_to_end(key)
            return hit
        parsed = mapfile.parse(text)
        if not parsed.in_sections:
            raise ToolError(f"{clean(name, 80)} does not look like a GNU ld map file: " + "; ".join(parsed.warnings[:2]))
        self._cache[key] = parsed
        while len(self._cache) > self._size:
            self._cache.popitem(last=False)
        return parsed
