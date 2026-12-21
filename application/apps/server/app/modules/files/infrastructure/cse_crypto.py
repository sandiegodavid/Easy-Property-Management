"""Container-side chunked AES-256-GCM evidence encryption (`epm-evidence-cse-v1`).

Implements Decision 3.1 of STORAGE-001 with frozen binary encoding:
- `context_binding` (48 B exact):
    UUID(deployment_id).bytes [16 B] || UUID(operator_id).bytes [16 B] || UUID(workspace_id).bytes [16 B]
- `144-byte` big-endian header:
    [0..8]    magic: b"EPMEV01\\x00"
    [8..10]   format_version: uint16_be = 1
    [10..14]  chunk_plaintext_bytes: uint32_be = 1_048_576 (1 MiB)
    [14..22]  total_plaintext_bytes: uint64_be
    [22..26]  total_chunks: uint32_be = max(1, ceil(total_plaintext_bytes / chunk_plaintext_bytes))
    [26..42]  kek_id: raw 16 B RFC 4122 big-endian UUID
    [42..74]  envelope_salt: 32 B CSPRNG per-publication salt
    [74..106] content_sha256: 32 B raw plaintext SHA-256 digest
    [106..112] reserved: 6 B zeroed (non-zero rejected fail-closed)
    [112..144] header_mac: 32 B HMAC-SHA256(header_mac_key, header[0:112] || context_binding)
- Chunks (`i = 0 .. total_chunks - 1`):
    blob_key = HKDF-SHA256(workspace_kek, salt=envelope_salt, info=b"epm-ev-v1:dek" || context_binding || content_sha256, len=32)
    nonce_i  = HKDF-SHA256(blob_key, salt=b"", info=b"epm-ev-v1:nonce" || uint32_be(i), len=12)
    aad_i    = b"epm-ev-v1:chunk" || uint16_be(1) || kek_id || context_binding || content_sha256
               || uint64_be(total_plaintext_bytes) || uint32_be(total_chunks)
               || uint32_be(i) || uint8(1 if i == total_chunks - 1 else 0)
    wire_i   = AES-256-GCM(blob_key, nonce_i, plaintext_i, aad_i)
"""

from __future__ import annotations

import hashlib
import hmac
import math
import os
import struct
from collections.abc import Iterator
from dataclasses import dataclass
from typing import BinaryIO
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.modules.files.application.errors import FileError

ENCRYPTION_FORMAT_V1 = "epm-evidence-cse-v1"
MAGIC_V1 = b"EPMEV01\x00"
FORMAT_VERSION_V1 = 1
HEADER_BYTES = 144
HEADER_BODY_BYTES = 112
GCM_TAG_BYTES = 16
DEFAULT_CHUNK_PLAINTEXT_BYTES = 1_048_576  # 1 MiB
KEY_BYTES = 32
SALT_BYTES = 32
NONCE_BYTES = 12
RESERVED_BYTES = b"\x00" * 6

_LABEL_HDR = b"epm-ev-v1:hdr"
_LABEL_DEK = b"epm-ev-v1:dek"
_LABEL_NONCE = b"epm-ev-v1:nonce"
_LABEL_CHUNK = b"epm-ev-v1:chunk"

_HEADER_STRUCT = struct.Struct("!8sHIQI16s32s32s6s")
_CHUNK_AAD_STRUCT = struct.Struct("!15sH16s48s32sQIIB")


@dataclass(frozen=True)
class CseContext:
    """Canonical 3-UUID workspace context binding for epm-evidence-cse-v1."""

    deployment_id: str
    operator_id: str
    workspace_id: str

    def binding_bytes(self) -> bytes:
        """Return exact 48-byte raw RFC 4122 big-endian context_binding."""
        return (
            UUID(self.deployment_id).bytes
            + UUID(self.operator_id).bytes
            + UUID(self.workspace_id).bytes
        )


@dataclass(frozen=True)
class ParsedCseHeader:
    """Validated 144-byte epm-evidence-cse-v1 header."""

    format_version: int
    chunk_plaintext_bytes: int
    total_plaintext_bytes: int
    total_chunks: int
    kek_id: str
    kek_id_bytes: bytes
    envelope_salt: bytes
    content_sha256: str
    content_sha256_bytes: bytes
    header_mac: bytes

    def expected_ciphertext_bytes(self) -> int:
        return HEADER_BYTES + self.total_plaintext_bytes + GCM_TAG_BYTES * self.total_chunks


def _hkdf_sha256(ikm: bytes, *, salt: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def _derive_header_mac_key(
    workspace_kek: bytes, *, envelope_salt: bytes, context_binding: bytes, content_sha256: bytes
) -> bytes:
    info = _LABEL_HDR + context_binding + content_sha256
    return _hkdf_sha256(workspace_kek, salt=envelope_salt, info=info, length=KEY_BYTES)


def _derive_blob_key(
    workspace_kek: bytes, *, envelope_salt: bytes, context_binding: bytes, content_sha256: bytes
) -> bytes:
    info = _LABEL_DEK + context_binding + content_sha256
    return _hkdf_sha256(workspace_kek, salt=envelope_salt, info=info, length=KEY_BYTES)


def _derive_chunk_nonce(blob_key: bytes, chunk_index: int) -> bytes:
    info = _LABEL_NONCE + struct.pack("!I", chunk_index)
    return _hkdf_sha256(blob_key, salt=b"", info=info, length=NONCE_BYTES)


def _chunk_aad(header: ParsedCseHeader, context_binding: bytes, chunk_index: int) -> bytes:
    is_final = 1 if chunk_index == header.total_chunks - 1 else 0
    return _CHUNK_AAD_STRUCT.pack(
        _LABEL_CHUNK,
        header.format_version,
        header.kek_id_bytes,
        context_binding,
        header.content_sha256_bytes,
        header.total_plaintext_bytes,
        header.total_chunks,
        chunk_index,
        is_final,
    )


def expected_ciphertext_size(
    total_plaintext_bytes: int, *, chunk_plaintext_bytes: int = DEFAULT_CHUNK_PLAINTEXT_BYTES
) -> int:
    """Return exact encrypted object length for a plaintext size."""
    total_chunks = max(1, math.ceil(total_plaintext_bytes / chunk_plaintext_bytes))
    return HEADER_BYTES + total_plaintext_bytes + GCM_TAG_BYTES * total_chunks


@dataclass(frozen=True)
class CseEncryptParams:
    """Bundled parameters for building and streaming an epm-evidence-cse-v1 envelope."""

    context: CseContext
    kek_id: str
    workspace_kek: bytes
    content_sha256_hex: str
    total_plaintext_bytes: int
    envelope_salt: bytes | None = None
    chunk_plaintext_bytes: int = DEFAULT_CHUNK_PLAINTEXT_BYTES


@dataclass(frozen=True)
class PlaintextRange:
    """Inclusive plaintext byte range [start, end]."""

    start: int
    end: int


def build_cse_header(params: CseEncryptParams) -> tuple[bytes, ParsedCseHeader]:
    """Construct and MAC-authenticate a 144-byte epm-evidence-cse-v1 header."""
    if len(params.workspace_kek) != KEY_BYTES:
        raise FileError("Workspace KEK must be 32 bytes.", "file_integrity_failed")
    salt = os.urandom(SALT_BYTES) if params.envelope_salt is None else params.envelope_salt
    if len(salt) != SALT_BYTES:
        raise FileError("Envelope salt must be 32 bytes.", "file_integrity_failed")
    kek_bytes = UUID(params.kek_id).bytes
    sha_bytes = bytes.fromhex(params.content_sha256_hex)
    if len(sha_bytes) != 32:
        raise FileError("content_sha256 must be 32 bytes.", "file_integrity_failed")
    total_chunks = max(1, math.ceil(params.total_plaintext_bytes / params.chunk_plaintext_bytes))
    body = _HEADER_STRUCT.pack(
        MAGIC_V1,
        FORMAT_VERSION_V1,
        params.chunk_plaintext_bytes,
        params.total_plaintext_bytes,
        total_chunks,
        kek_bytes,
        salt,
        sha_bytes,
        RESERVED_BYTES,
    )
    ctx_binding = params.context.binding_bytes()
    mac_key = _derive_header_mac_key(
        params.workspace_kek,
        envelope_salt=salt,
        context_binding=ctx_binding,
        content_sha256=sha_bytes,
    )
    mac = hmac.new(mac_key, body + ctx_binding, hashlib.sha256).digest()
    parsed = ParsedCseHeader(
        format_version=FORMAT_VERSION_V1,
        chunk_plaintext_bytes=params.chunk_plaintext_bytes,
        total_plaintext_bytes=params.total_plaintext_bytes,
        total_chunks=total_chunks,
        kek_id=str(UUID(bytes=kek_bytes)),
        kek_id_bytes=kek_bytes,
        envelope_salt=salt,
        content_sha256=params.content_sha256_hex,
        content_sha256_bytes=sha_bytes,
        header_mac=mac,
    )
    return body + mac, parsed


def parse_unverified_header(header_bytes: bytes) -> ParsedCseHeader:
    """Parse structural fields from the 144-byte header before MAC verification (to look up kek_id)."""
    if len(header_bytes) != HEADER_BYTES:
        raise FileError("Encrypted evidence header has invalid length.", "file_integrity_failed")
    (
        magic,
        version,
        chunk_size,
        total_bytes,
        total_chunks,
        kek_bytes,
        salt,
        sha_bytes,
        reserved,
    ) = _HEADER_STRUCT.unpack(header_bytes[:HEADER_BODY_BYTES])
    if magic != MAGIC_V1 or version != FORMAT_VERSION_V1 or reserved != RESERVED_BYTES:
        raise FileError(
            "Encrypted evidence header failed format validation.", "file_integrity_failed"
        )
    if chunk_size <= 0 or total_chunks != max(1, math.ceil(total_bytes / chunk_size)):
        raise FileError(
            "Encrypted evidence header chunk metadata is invalid.", "file_integrity_failed"
        )
    return ParsedCseHeader(
        format_version=version,
        chunk_plaintext_bytes=chunk_size,
        total_plaintext_bytes=total_bytes,
        total_chunks=total_chunks,
        kek_id=str(UUID(bytes=kek_bytes)),
        kek_id_bytes=kek_bytes,
        envelope_salt=salt,
        content_sha256=sha_bytes.hex(),
        content_sha256_bytes=sha_bytes,
        header_mac=header_bytes[HEADER_BODY_BYTES:],
    )


def verify_cse_header(
    header_bytes: bytes,
    *,
    context: CseContext,
    workspace_kek: bytes,
    expected_sha256_hex: str | None = None,
    expected_plaintext_bytes: int | None = None,
) -> ParsedCseHeader:
    """Parse and cryptographically authenticate a 144-byte epm-evidence-cse-v1 header."""
    parsed = parse_unverified_header(header_bytes)
    if len(workspace_kek) != KEY_BYTES:
        raise FileError("Workspace KEK must be 32 bytes.", "file_integrity_failed")
    ctx_binding = context.binding_bytes()
    mac_key = _derive_header_mac_key(
        workspace_kek,
        envelope_salt=parsed.envelope_salt,
        context_binding=ctx_binding,
        content_sha256=parsed.content_sha256_bytes,
    )
    expected_mac = hmac.new(
        mac_key, header_bytes[:HEADER_BODY_BYTES] + ctx_binding, hashlib.sha256
    ).digest()
    if not hmac.compare_digest(parsed.header_mac, expected_mac):
        raise FileError(
            "Encrypted evidence header MAC verification failed.", "file_integrity_failed"
        )
    if expected_sha256_hex is not None and parsed.content_sha256 != expected_sha256_hex:
        raise FileError("Encrypted evidence header digest mismatch.", "file_integrity_failed")
    if (
        expected_plaintext_bytes is not None
        and parsed.total_plaintext_bytes != expected_plaintext_bytes
    ):
        raise FileError("Encrypted evidence header length mismatch.", "file_integrity_failed")
    return parsed


def encrypt_stream(source: BinaryIO, params: CseEncryptParams) -> Iterator[bytes]:
    """Stream-encrypt plaintext into 144-byte header + authenticated AES-256-GCM chunks."""
    header_bytes, parsed = build_cse_header(params)
    yield header_bytes
    ctx_binding = params.context.binding_bytes()
    blob_key = _derive_blob_key(
        params.workspace_kek,
        envelope_salt=parsed.envelope_salt,
        context_binding=ctx_binding,
        content_sha256=parsed.content_sha256_bytes,
    )
    aesgcm = AESGCM(blob_key)
    if params.total_plaintext_bytes == 0:
        nonce = _derive_chunk_nonce(blob_key, 0)
        yield aesgcm.encrypt(nonce, b"", _chunk_aad(parsed, ctx_binding, 0))
        return
    written = 0
    for idx in range(parsed.total_chunks):
        expected_len = min(params.chunk_plaintext_bytes, params.total_plaintext_bytes - written)
        plaintext = source.read(expected_len)
        if len(plaintext) != expected_len:
            raise FileError(
                "Plaintext stream truncated during encryption.", "file_integrity_failed"
            )
        written += len(plaintext)
        nonce = _derive_chunk_nonce(blob_key, idx)
        yield aesgcm.encrypt(nonce, plaintext, _chunk_aad(parsed, ctx_binding, idx))


def _pull_exact(stream: Iterator[bytes], buf: bytearray, count: int) -> bytes:
    while len(buf) < count:
        try:
            piece = next(stream)
        except StopIteration as error:
            raise FileError(
                "Encrypted evidence stream truncated.", "file_integrity_failed"
            ) from error
        if piece:
            buf.extend(piece)
    out = bytes(buf[:count])
    del buf[:count]
    return out


def decrypt_and_verify_full(
    ciphertext_chunks: Iterator[bytes],
    *,
    context: CseContext,
    kek_resolver,
    expected_sha256_hex: str,
    expected_plaintext_bytes: int,
) -> Iterator[bytes]:
    """Stream-decrypt ALL chunks, authenticating header MAC, every GCM tag/AAD, SHA-256 & size."""
    buf = bytearray()
    header_bytes = _pull_exact(ciphertext_chunks, buf, HEADER_BYTES)
    unverified = parse_unverified_header(header_bytes)
    workspace_kek = kek_resolver(unverified.kek_id)
    header = verify_cse_header(
        header_bytes,
        context=context,
        workspace_kek=workspace_kek,
        expected_sha256_hex=expected_sha256_hex,
        expected_plaintext_bytes=expected_plaintext_bytes,
    )
    ctx_binding = context.binding_bytes()
    blob_key = _derive_blob_key(
        workspace_kek,
        envelope_salt=header.envelope_salt,
        context_binding=ctx_binding,
        content_sha256=header.content_sha256_bytes,
    )
    aesgcm = AESGCM(blob_key)
    sha = hashlib.sha256()
    remaining_plain = header.total_plaintext_bytes
    for idx in range(header.total_chunks):
        plain_len = min(header.chunk_plaintext_bytes, remaining_plain)
        wire = _pull_exact(ciphertext_chunks, buf, plain_len + GCM_TAG_BYTES)
        nonce = _derive_chunk_nonce(blob_key, idx)
        try:
            plaintext = aesgcm.decrypt(nonce, wire, _chunk_aad(header, ctx_binding, idx))
        except InvalidTag as error:
            raise FileError(
                "Encrypted evidence chunk failed authentication.", "file_integrity_failed"
            ) from error
        sha.update(plaintext)
        remaining_plain -= len(plaintext)
        if plaintext:
            yield plaintext
    if buf or any(chunk for chunk in ciphertext_chunks):
        raise FileError(
            "Encrypted evidence contains trailing unauthenticated bytes.", "file_integrity_failed"
        )
    if remaining_plain != 0 or sha.hexdigest() != expected_sha256_hex:
        raise FileError(
            "Decrypted evidence failed SHA-256 or length verification.", "file_integrity_failed"
        )


def ciphertext_range_for_plaintext_range(
    header: ParsedCseHeader, *, start: int, end: int
) -> tuple[int, int, int, int]:
    """Map inclusive plaintext range [start, end] -> (start_chunk, end_chunk, ct_start, ct_end)."""
    if start < 0 or end < start or end >= header.total_plaintext_bytes:
        raise FileError("Requested plaintext range is out of bounds.", "file_request_invalid")
    stride = header.chunk_plaintext_bytes + GCM_TAG_BYTES
    start_chunk = start // header.chunk_plaintext_bytes
    end_chunk = end // header.chunk_plaintext_bytes
    ct_start = HEADER_BYTES + start_chunk * stride
    ct_end = min(
        header.expected_ciphertext_bytes() - 1,
        HEADER_BYTES + (end_chunk + 1) * stride - 1,
    )
    return start_chunk, end_chunk, ct_start, ct_end


def decrypt_plaintext_range(
    ciphertext_chunks: Iterator[bytes],
    *,
    header: ParsedCseHeader,
    context: CseContext,
    workspace_kek: bytes,
    byte_range: PlaintextRange,
) -> Iterator[bytes]:
    """Authenticate and decrypt touched chunks for plaintext range [start, end]."""
    start_chunk, end_chunk, _, _ = ciphertext_range_for_plaintext_range(
        header, start=byte_range.start, end=byte_range.end
    )
    ctx_binding = context.binding_bytes()
    blob_key = _derive_blob_key(
        workspace_kek,
        envelope_salt=header.envelope_salt,
        context_binding=ctx_binding,
        content_sha256=header.content_sha256_bytes,
    )
    aesgcm = AESGCM(blob_key)
    buf = bytearray()
    for idx in range(start_chunk, end_chunk + 1):
        chunk_plain_start = idx * header.chunk_plaintext_bytes
        chunk_plain_len = min(
            header.chunk_plaintext_bytes, header.total_plaintext_bytes - chunk_plain_start
        )
        wire = _pull_exact(ciphertext_chunks, buf, chunk_plain_len + GCM_TAG_BYTES)
        nonce = _derive_chunk_nonce(blob_key, idx)
        try:
            plaintext = aesgcm.decrypt(nonce, wire, _chunk_aad(header, ctx_binding, idx))
        except InvalidTag as error:
            raise FileError(
                "Encrypted evidence range chunk failed authentication.", "file_integrity_failed"
            ) from error
        slice_start = max(0, byte_range.start - chunk_plain_start)
        slice_end = min(chunk_plain_len, byte_range.end - chunk_plain_start + 1)
        if slice_end > slice_start:
            yield plaintext[slice_start:slice_end]
