"""Server-side upload allowlist, magic-byte, OOXML zip-bomb & category-limit verifier.

Implements Decision 10.2 of STORAGE-001:
- Images:    50 MB (50,000,000 B)  — JPEG, PNG, WebP, HEIC/HEIF, TIFF (rejects SVG)
- Documents: 50 MB (50,000,000 B)  — PDF, plain text, CSV, OOXML (.docx/.xlsx/.pptx), legacy .doc/.xls
- Email:     25 MB (25,000,000 B)  — RFC 5322 .eml, Outlook .msg
- Audio:     50 MB (50,000,000 B)  — MP3, M4A/AAC, WAV, OGG/Opus, WebM audio
- Video:    100 MB (100,000,000 B) — MP4, QuickTime MOV, WebM video
- Rejects raw archives (.zip/.tar/.gz/.7z/.rar/.iso/.dmg), executables/scripts/active web
  content (.exe/.dll/.sh/.js/.html/.svg/.xml), MIME/magic-byte spoofing, and OOXML zip bombs.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path

from app.modules.files.application.errors import FileError

CATEGORY_IMAGE = "image"
CATEGORY_DOCUMENT = "document"
CATEGORY_EMAIL = "email"
CATEGORY_AUDIO = "audio"
CATEGORY_VIDEO = "video"

DEFAULT_CATEGORY_LIMITS: dict[str, int] = {
    CATEGORY_IMAGE: 50_000_000,
    CATEGORY_DOCUMENT: 50_000_000,
    CATEGORY_EMAIL: 25_000_000,
    CATEGORY_AUDIO: 50_000_000,
    CATEGORY_VIDEO: 100_000_000,
}

OOXML_MAX_ENTRIES = 2_000
OOXML_MAX_UNCOMPRESSED_BYTES = 250_000_000
OOXML_MAX_COMPRESSION_RATIO = 100.0

FORBIDDEN_EXTENSIONS = frozenset(
    {
        ".zip",
        ".tar",
        ".gz",
        ".tgz",
        ".bz2",
        ".xz",
        ".7z",
        ".rar",
        ".iso",
        ".dmg",
        ".exe",
        ".dll",
        ".sh",
        ".bat",
        ".ps1",
        ".js",
        ".mjs",
        ".html",
        ".htm",
        ".xhtml",
        ".svg",
        ".xml",
    }
)

FORBIDDEN_MEDIA_TYPES = frozenset(
    {
        "application/zip",
        "application/x-zip-compressed",
        "application/x-tar",
        "application/gzip",
        "application/x-7z-compressed",
        "application/vnd.rar",
        "application/x-msdownload",
        "application/x-sh",
        "application/javascript",
        "text/javascript",
        "text/html",
        "application/xhtml+xml",
        "image/svg+xml",
        "application/xml",
        "text/xml",
    }
)

_EXT_TO_CATEGORY: dict[str, str] = {
    ".jpg": CATEGORY_IMAGE,
    ".jpeg": CATEGORY_IMAGE,
    ".png": CATEGORY_IMAGE,
    ".webp": CATEGORY_IMAGE,
    ".heic": CATEGORY_IMAGE,
    ".heif": CATEGORY_IMAGE,
    ".tif": CATEGORY_IMAGE,
    ".tiff": CATEGORY_IMAGE,
    ".pdf": CATEGORY_DOCUMENT,
    ".txt": CATEGORY_DOCUMENT,
    ".csv": CATEGORY_DOCUMENT,
    ".docx": CATEGORY_DOCUMENT,
    ".xlsx": CATEGORY_DOCUMENT,
    ".pptx": CATEGORY_DOCUMENT,
    ".doc": CATEGORY_DOCUMENT,
    ".xls": CATEGORY_DOCUMENT,
    ".eml": CATEGORY_EMAIL,
    ".msg": CATEGORY_EMAIL,
    ".mp3": CATEGORY_AUDIO,
    ".m4a": CATEGORY_AUDIO,
    ".aac": CATEGORY_AUDIO,
    ".wav": CATEGORY_AUDIO,
    ".ogg": CATEGORY_AUDIO,
    ".opus": CATEGORY_AUDIO,
    ".weba": CATEGORY_AUDIO,
    ".mp4": CATEGORY_VIDEO,
    ".mov": CATEGORY_VIDEO,
    ".webm": CATEGORY_VIDEO,
}

_MIME_TO_CATEGORY: dict[str, str] = {
    "image/jpeg": CATEGORY_IMAGE,
    "image/png": CATEGORY_IMAGE,
    "image/webp": CATEGORY_IMAGE,
    "image/heic": CATEGORY_IMAGE,
    "image/heif": CATEGORY_IMAGE,
    "image/tiff": CATEGORY_IMAGE,
    "application/pdf": CATEGORY_DOCUMENT,
    "text/plain": CATEGORY_DOCUMENT,
    "text/csv": CATEGORY_DOCUMENT,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": CATEGORY_DOCUMENT,
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": CATEGORY_DOCUMENT,
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": CATEGORY_DOCUMENT,
    "application/msword": CATEGORY_DOCUMENT,
    "application/vnd.ms-excel": CATEGORY_DOCUMENT,
    "message/rfc822": CATEGORY_EMAIL,
    "application/vnd.ms-outlook": CATEGORY_EMAIL,
    "audio/mpeg": CATEGORY_AUDIO,
    "audio/mp4": CATEGORY_AUDIO,
    "audio/aac": CATEGORY_AUDIO,
    "audio/wav": CATEGORY_AUDIO,
    "audio/x-wav": CATEGORY_AUDIO,
    "audio/ogg": CATEGORY_AUDIO,
    "audio/webm": CATEGORY_AUDIO,
    "video/mp4": CATEGORY_VIDEO,
    "video/quicktime": CATEGORY_VIDEO,
    "video/webm": CATEGORY_VIDEO,
}

_OOXML_PREFIX_BY_EXT: dict[str, str] = {
    ".docx": "word/",
    ".xlsx": "xl/",
    ".pptx": "ppt/",
}

_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ZIP_MAGIC = b"PK\x03\x04"
_EBML_MAGIC = b"\x1a\x45\xdf\xa3"


@dataclass(frozen=True)
class VerifiedUpload:
    """Result of server-side allowlist, magic-byte, and category-limit verification."""

    category: str
    max_bytes: int
    size_bytes: int


def verify_upload_file(
    source: Path,
    *,
    original_name: str,
    declared_media_type: str,
    category_limits: dict[str, int] | None = None,
) -> VerifiedUpload:
    """Validate extension, declared MIME, magic bytes, OOXML safety, and category size cap."""
    limits = category_limits or DEFAULT_CATEGORY_LIMITS
    ext = Path(original_name).suffix.lower()
    base_mime = declared_media_type.split(";", 1)[0].strip().lower()
    if ext in FORBIDDEN_EXTENSIONS or base_mime in FORBIDDEN_MEDIA_TYPES:
        raise FileError(f"File type '{ext or base_mime}' is not allowed.", "file_type_not_allowed")
    declared_cat = _resolve_declared_category(ext, base_mime)
    size_bytes = source.stat().st_size
    head = _read_head(source, 8192)
    detected_cat = _detect_category(source, head, ext=ext, base_mime=base_mime)
    if detected_cat != declared_cat:
        raise FileError(
            "Uploaded file content does not match its declared file type.", "file_type_mismatch"
        )
    max_bytes = limits[detected_cat]
    if size_bytes > max_bytes:
        raise FileError(
            f"File exceeds the {max_bytes // 1_000_000} MB limit for {detected_cat} uploads.",
            "file_too_large",
        )
    return VerifiedUpload(category=detected_cat, max_bytes=max_bytes, size_bytes=size_bytes)


def _resolve_declared_category(ext: str, base_mime: str) -> str:
    ext_cat = _EXT_TO_CATEGORY.get(ext)
    mime_cat = _MIME_TO_CATEGORY.get(base_mime)
    if ext_cat is None and mime_cat is None:
        raise FileError(
            f"File type '{ext or base_mime}' is not supported.", "file_type_not_allowed"
        )
    if ext_cat is not None and mime_cat is not None and ext_cat != mime_cat:
        # Allow audio/webm with .webm extension.
        if not (ext == ".webm" and base_mime == "audio/webm"):
            raise FileError(
                "Declared file extension and media type do not match.", "file_type_mismatch"
            )
        return CATEGORY_AUDIO
    return mime_cat if (ext == ".webm" and base_mime == "audio/webm") else (ext_cat or mime_cat)  # type: ignore[return-value]


def _read_head(source: Path, limit: int) -> bytes:
    with source.open("rb") as handle:
        return handle.read(limit)


def _detect_category(source: Path, head: bytes, *, ext: str, base_mime: str) -> str:
    if _looks_like_forbidden_binary_or_markup(head):
        raise FileError(
            "File contains disallowed archive, executable, or active web content.",
            "file_type_mismatch",
        )
    if head.startswith(_ZIP_MAGIC):
        return _verify_ooxml_zip(source, ext)
    image_or_media = _detect_binary_magic(head, ext=ext, base_mime=base_mime)
    if image_or_media is not None:
        return image_or_media
    if ext in {".txt", ".csv", ".eml"} or base_mime in {"text/plain", "text/csv", "message/rfc822"}:
        return _detect_text_or_email(head, ext=ext, base_mime=base_mime)
    raise FileError("Uploaded file content does not match an allowed format.", "file_type_mismatch")


def _looks_like_forbidden_binary_or_markup(head: bytes) -> bool:
    binary_sigs = (
        b"7z\xbc\xaf\x27\x1c",
        b"Rar!",
        b"\x1f\x8b",
        b"BZh",
        b"\xfd7zXZ\x00",
        b"MZ",
        b"\x7fELF",
    )
    if any(head.startswith(sig) for sig in binary_sigs):
        return True
    stripped = head.lstrip().lower()
    markup_prefixes = (b"<!doctype html", b"<html", b"<svg", b"<?xml", b"<script", b"#!")
    return any(stripped.startswith(prefix) for prefix in markup_prefixes)


def _detect_binary_magic(head: bytes, *, ext: str, base_mime: str) -> str | None:
    if _is_image_magic(head):
        return CATEGORY_IMAGE
    if head.startswith(b"%PDF-"):
        return CATEGORY_DOCUMENT
    if head.startswith(_OLE2_MAGIC):
        return (
            CATEGORY_EMAIL
            if (ext == ".msg" or base_mime == "application/vnd.ms-outlook")
            else CATEGORY_DOCUMENT
        )
    if head.startswith(_EBML_MAGIC):
        return CATEGORY_AUDIO if (ext == ".weba" or base_mime == "audio/webm") else CATEGORY_VIDEO
    if len(head) >= 12 and head[4:8] == b"ftyp":
        return _detect_ftyp_brand(head[8:12])
    if _is_audio_magic(head):
        return CATEGORY_AUDIO
    return None


def _is_image_magic(head: bytes) -> bool:
    if head.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"II*\x00", b"MM\x00*")):
        return True
    return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP"


def _detect_ftyp_brand(brand: bytes) -> str | None:
    if brand in {b"heic", b"heix", b"mif1", b"msf1", b"hevc"}:
        return CATEGORY_IMAGE
    if brand in {b"M4A ", b"M4B "}:
        return CATEGORY_AUDIO
    if brand in {b"mp41", b"mp42", b"isom", b"iso2", b"avc1", b"M4V ", b"qt  "}:
        return CATEGORY_VIDEO
    return None


def _is_audio_magic(head: bytes) -> bool:
    if head.startswith(
        (b"ID3", b"OggS", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2", b"\xff\xf1", b"\xff\xf9")
    ):
        return True
    return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WAVE"


def _detect_text_or_email(head: bytes, *, ext: str, base_mime: str) -> str:
    if b"\x00" in head:
        raise FileError("Binary bytes found in declared text or email file.", "file_type_mismatch")
    try:
        decoded = head.decode("utf-8")
    except UnicodeDecodeError as error:
        raise FileError("Declared text file is not valid UTF-8.", "file_type_mismatch") from error
    if ext == ".eml" or base_mime == "message/rfc822":
        lower = decoded.lower()
        if not any(
            hdr in lower for hdr in ("from:", "date:", "subject:", "mime-version:", "received:")
        ):
            raise FileError(
                "File does not contain valid RFC 5322 email headers.", "file_type_mismatch"
            )
        return CATEGORY_EMAIL
    return CATEGORY_DOCUMENT


def _verify_ooxml_zip(source: Path, ext: str) -> str:
    required_prefix = _OOXML_PREFIX_BY_EXT.get(ext)
    if required_prefix is None:
        raise FileError("Raw ZIP archives are not allowed.", "file_type_mismatch")
    try:
        with source.open("rb") as handle, zipfile.ZipFile(handle, "r") as archive:
            infos = archive.infolist()
    except zipfile.BadZipFile as error:
        raise FileError("Invalid OOXML archive.", "file_type_mismatch") from error
    if len(infos) > OOXML_MAX_ENTRIES:
        raise FileError("OOXML archive exceeds maximum entry count.", "file_type_mismatch")
    names = {info.filename for info in infos}
    if "[Content_Types].xml" not in names or not any(
        name.startswith(required_prefix) for name in names
    ):
        raise FileError("ZIP archive is not a valid OOXML document.", "file_type_mismatch")
    total_uncompressed = sum(info.file_size for info in infos)
    total_compressed = max(1, sum(info.compress_size for info in infos))
    if (
        total_uncompressed > OOXML_MAX_UNCOMPRESSED_BYTES
        or (total_uncompressed / total_compressed) > OOXML_MAX_COMPRESSION_RATIO
    ):
        raise FileError("OOXML archive failed zip-bomb safety check.", "file_type_mismatch")
    return CATEGORY_DOCUMENT


def recorded_media_category(media_type: str, name: str) -> str:
    """Classify stored metadata without invoking content verification."""
    mime = media_type.partition(";")[0].strip().lower()
    return _MIME_TO_CATEGORY.get(mime) or _EXT_TO_CATEGORY.get(Path(name).suffix.lower(), "unknown")
