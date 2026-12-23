"""R2 read-only & Cloudflare Create-Only Evidence Worker transport adapters (STORAGE-001.1).

Zero parent R2 secrets live here:
- Writes go exclusively through the Cloudflare Create-Only Evidence Worker using a
  short-lived per-operator Ed25519 bearer token from epm-r2-cred-issuer.
- Reads (HeadObject / GetObject with optional Range) use short-lived per-operator
  read-only R2 temp credentials (`GetObject`, `HeadObject` ONLY) from epm-r2-cred-issuer.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import ssl
import tempfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

from app.modules.host_agent.infrastructure.blob_contracts import (
    MAX_ENCRYPTED_BLOB_BYTES,
    BlobAlreadyExists,
    BlobNotFound,
    BlobObjectMetadata,
    BlobProxyDenied,
    BlobProxyUnavailable,
    R2ScopedCredentials,
    WorkerWriteToken,
    parse_evidence_object_key,
)
from app.modules.host_agent.infrastructure.r2_cred_issuer import LocalR2TempCredentialProvider

STREAM_CHUNK_BYTES = 256 * 1024  # 256 KiB streaming buffer (peak RAM << 8 MiB)


@dataclass(frozen=True)
class ByteRange:
    """Inclusive HTTP byte range [start, end]."""

    start: int
    end: int

    def header_value(self) -> str:
        if self.start < 0 or self.end < self.start:
            raise BlobProxyDenied("Invalid byte range.")
        return f"bytes={self.start}-{self.end}"


class EvidenceWriteTransport(Protocol):
    """Create-only evidence upload port (backed by Cloudflare Worker in hosted mode)."""

    def put_create_only(
        self,
        *,
        full_key: str,
        content_length: int,
        chunks: Iterable[bytes],
        write_token: WorkerWriteToken,
    ) -> BlobObjectMetadata: ...


class EvidenceReadTransport(Protocol):
    """Read-only evidence port (backed by per-operator R2 temp creds in hosted mode)."""

    def head_object(self, *, full_key: str, creds: R2ScopedCredentials) -> BlobObjectMetadata: ...

    def get_object_stream(
        self,
        *,
        full_key: str,
        creds: R2ScopedCredentials,
        byte_range: ByteRange | None = None,
    ) -> tuple[BlobObjectMetadata, int, Iterator[bytes]]: ...


def _parse_worker_url(worker_url: str) -> tuple[str, str, int | None, str]:
    parsed = urlsplit(worker_url.rstrip("/"))
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise BlobProxyDenied("Worker URL must be a valid http(s) origin.")
    return parsed.scheme, parsed.hostname, parsed.port, parsed.path.rstrip("/")


class CreateOnlyWorkerClient:
    """Streams create-only ciphertext PUTs to the Cloudflare Create-Only Evidence Worker.

    Accepts ONLY HTTP 201 Created with valid metadata as a fresh write, maps HTTP 412
    to BlobAlreadyExists, and fails closed (BlobProxyUnavailable) on any unexpected status.
    """

    def __init__(self, worker_url: str, *, timeout_seconds: float = 120.0):
        self.scheme, self.host, self.port, self.base_path = _parse_worker_url(worker_url)
        self.timeout_seconds = timeout_seconds

    def put_create_only(
        self,
        *,
        full_key: str,
        content_length: int,
        chunks: Iterable[bytes],
        write_token: WorkerWriteToken,
    ) -> BlobObjectMetadata:
        parse_evidence_object_key(full_key)
        if not 0 <= content_length <= MAX_ENCRYPTED_BLOB_BYTES:
            raise BlobProxyDenied("Blob payload exceeds Workers 100 MiB ceiling.")
        conn = self._open_connection()
        try:
            path = f"{self.base_path}/{full_key}"
            conn.putrequest("PUT", path)
            conn.putheader("Authorization", f"Bearer {write_token.token}")
            conn.putheader("Content-Type", "application/octet-stream")
            conn.putheader("Content-Length", str(content_length))
            conn.endheaders()
            sent = 0
            for chunk in chunks:
                if chunk:
                    conn.send(chunk)
                    sent += len(chunk)
            if sent != content_length:
                raise BlobProxyUnavailable("Uploaded stream length did not match Content-Length.")
            response = conn.getresponse()
            raw_body = response.read(64 * 1024)
            return self._parse_response(response.status, raw_body, full_key)
        except BlobAlreadyExists, BlobProxyDenied, BlobProxyUnavailable:
            raise
        except (OSError, http.client.HTTPException) as error:
            raise BlobProxyUnavailable("Create-Only Evidence Worker request failed.") from error
        finally:
            conn.close()

    def _open_connection(self) -> http.client.HTTPConnection:
        if self.scheme == "https":
            return http.client.HTTPSConnection(
                self.host,
                self.port,
                timeout=self.timeout_seconds,
                context=ssl.create_default_context(),
            )
        return http.client.HTTPConnection(self.host, self.port, timeout=self.timeout_seconds)

    @staticmethod
    def _parse_response(status: int, raw_body: bytes, full_key: str) -> BlobObjectMetadata:
        if status == 412:
            raise BlobAlreadyExists("Evidence blob already exists (HTTP 412).")
        if status in {401, 403}:
            raise BlobProxyDenied(f"Create-Only Evidence Worker denied write (HTTP {status}).")
        if status != 201:
            raise BlobProxyUnavailable(
                f"Create-Only Evidence Worker returned unexpected HTTP {status}."
            )
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as error:
            raise BlobProxyUnavailable("Worker returned malformed JSON response.") from error
        etag = payload.get("etag") if isinstance(payload, dict) else None
        size = payload.get("size") if isinstance(payload, dict) else None
        if (
            not isinstance(etag, str)
            or not etag
            or isinstance(size, bool)
            or not isinstance(size, int)
        ):
            raise BlobProxyUnavailable("Worker 201 response missing valid etag or size.")
        return BlobObjectMetadata(exists=True, key=full_key, etag=etag, size=size)


def _is_not_found(error: Exception) -> bool:
    response = getattr(error, "response", None)
    if not isinstance(response, dict):
        return False
    code = str((response.get("Error") or {}).get("Code", ""))
    status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return code in {"404", "NoSuchKey", "NotFound"} or status == 404


def _is_access_denied(error: Exception) -> bool:
    response = getattr(error, "response", None)
    if not isinstance(response, dict):
        return False
    code = str((response.get("Error") or {}).get("Code", ""))
    status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return code in {"403", "AccessDenied"} or status == 403


class R2ReadOnlyClient:
    """S3v4 read-only R2 client using per-operator temporary credentials (GetObject/HeadObject)."""

    def __init__(self, *, connect_timeout: int = 10, read_timeout: int = 60):
        self.connect_timeout = connect_timeout
        self.read_timeout = read_timeout

    def _s3_client(self, creds: R2ScopedCredentials):
        try:
            boto3 = import_module("boto3")
            botocore_config = import_module("botocore.config")
        except ImportError as error:
            raise BlobProxyUnavailable("R2 read client requires optional boto3 package.") from error
        return boto3.client(
            "s3",
            endpoint_url=creds.endpoint_url,
            region_name="auto",
            aws_access_key_id=creds.access_key_id,
            aws_secret_access_key=creds.secret_access_key,
            aws_session_token=creds.session_token,
            config=botocore_config.Config(
                signature_version="s3v4",
                retries={"max_attempts": 2, "mode": "standard"},
                connect_timeout=self.connect_timeout,
                read_timeout=self.read_timeout,
            ),
        )

    def head_object(self, *, full_key: str, creds: R2ScopedCredentials) -> BlobObjectMetadata:
        _assert_key_within_creds(full_key, creds, action="HeadObject")
        client = self._s3_client(creds)
        try:
            resp = client.head_object(Bucket=creds.bucket, Key=full_key)
        except Exception as error:
            if _is_not_found(error):
                return BlobObjectMetadata(exists=False, key=full_key)
            if _is_access_denied(error):
                raise BlobProxyDenied("R2 head_object access denied.") from error
            raise BlobProxyUnavailable("R2 head_object failed.") from error
        etag = str(resp.get("ETag", "")).strip('"') or None
        size = resp.get("ContentLength")
        return BlobObjectMetadata(
            exists=True,
            key=full_key,
            etag=etag,
            size=int(size) if size is not None else None,
        )

    def get_object_stream(
        self,
        *,
        full_key: str,
        creds: R2ScopedCredentials,
        byte_range: ByteRange | None = None,
    ) -> tuple[BlobObjectMetadata, int, Iterator[bytes]]:
        _assert_key_within_creds(full_key, creds, action="GetObject")
        client = self._s3_client(creds)
        params: dict[str, object] = {"Bucket": creds.bucket, "Key": full_key}
        if byte_range is not None:
            params["Range"] = byte_range.header_value()
        try:
            resp = client.get_object(**params)
        except Exception as error:
            if _is_not_found(error):
                raise BlobNotFound("Requested R2 evidence blob does not exist.") from error
            if _is_access_denied(error):
                raise BlobProxyDenied("R2 get_object access denied.") from error
            raise BlobProxyUnavailable("R2 get_object failed.") from error
        content_length = int(resp.get("ContentLength", 0))
        etag = str(resp.get("ETag", "")).strip('"') or None
        content_range = resp.get("ContentRange")
        meta = BlobObjectMetadata(
            exists=True,
            key=full_key,
            etag=etag,
            size=content_length,
            content_range=str(content_range) if content_range else None,
        )
        body = resp["Body"]

        def _iter_chunks() -> Iterator[bytes]:
            try:
                while True:
                    chunk = body.read(STREAM_CHUNK_BYTES)
                    if not chunk:
                        break
                    yield chunk
            finally:
                body.close()

        return meta, content_length, _iter_chunks()


def _assert_key_within_creds(full_key: str, creds: R2ScopedCredentials, *, action: str) -> None:
    parse_evidence_object_key(full_key)
    if creds.is_expired():
        raise BlobProxyUnavailable("Temporary R2 credential expired before request.")
    if action not in creds.actions:
        raise BlobProxyDenied(f"Credential does not permit action {action}.")
    if not full_key.startswith(creds.prefix):
        raise BlobProxyDenied("Target key is outside credential operator prefix.")


class LocalFilesystemReadTransport:
    """Local-test / unit-test EvidenceReadTransport validating temp creds on every read."""

    def __init__(self, root: Path, *, cred_provider: LocalR2TempCredentialProvider):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.cred_provider = cred_provider

    def _object_path(self, bucket: str, full_key: str) -> Path:
        parse_evidence_object_key(full_key)
        target = (self.root / bucket / full_key).resolve()
        target.relative_to(self.root)
        return target

    def write_create_only_direct(
        self, bucket: str, full_key: str, data: bytes
    ) -> BlobObjectMetadata:
        """Atomic create-only write helper used by the local fake Create-Only Worker."""
        target = self._object_path(bucket, full_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise BlobAlreadyExists("Object already exists in local R2 store.")
        fd, tmp = tempfile.mkstemp(prefix=".blob-", dir=target.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(tmp, target)
            except FileExistsError as error:
                raise BlobAlreadyExists("Concurrent create-only write lost race.") from error
        finally:
            Path(tmp).unlink(missing_ok=True)
        etag = hashlib.md5(data).hexdigest()  # noqa: S324 - opaque R2 ETag stand-in
        return BlobObjectMetadata(exists=True, key=full_key, etag=etag, size=len(data))

    def head_object(self, *, full_key: str, creds: R2ScopedCredentials) -> BlobObjectMetadata:
        self.cred_provider.validate(
            creds.access_key_id, action="HeadObject", bucket=creds.bucket, key=full_key
        )
        target = self._object_path(creds.bucket, full_key)
        if not target.is_file():
            return BlobObjectMetadata(exists=False, key=full_key)
        data = target.read_bytes()
        etag = hashlib.md5(data).hexdigest()  # noqa: S324 - opaque R2 ETag stand-in
        return BlobObjectMetadata(exists=True, key=full_key, etag=etag, size=len(data))

    def get_object_stream(
        self,
        *,
        full_key: str,
        creds: R2ScopedCredentials,
        byte_range: ByteRange | None = None,
    ) -> tuple[BlobObjectMetadata, int, Iterator[bytes]]:
        self.cred_provider.validate(
            creds.access_key_id, action="GetObject", bucket=creds.bucket, key=full_key
        )
        target = self._object_path(creds.bucket, full_key)
        if not target.is_file():
            raise BlobNotFound("Requested object does not exist in local R2 store.")
        total = target.stat().st_size
        start = 0 if byte_range is None else byte_range.start
        end = total - 1 if byte_range is None else min(byte_range.end, total - 1)
        if total == 0 and byte_range is None:
            length = 0
        elif start > end or start >= total:
            raise BlobProxyDenied("Requested byte range is unsatisfiable.")
        else:
            length = end - start + 1
        etag = hashlib.md5(target.read_bytes()).hexdigest()  # noqa: S324 - opaque ETag
        content_range = f"bytes {start}-{end}/{total}" if byte_range is not None else None
        meta = BlobObjectMetadata(
            exists=True, key=full_key, etag=etag, size=length, content_range=content_range
        )

        def _iter_file() -> Iterator[bytes]:
            with target.open("rb") as handle:
                handle.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = handle.read(min(STREAM_CHUNK_BYTES, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk

        return meta, length, _iter_file()
