/**
 * Client-side STORAGE-001 category upload validation and structured server error formatting.
 *
 * Mirrors Decision 10 (r2-evidence-storage.md):
 * - Images, Documents, Audio: 50 MB (50,000,000 B)
 * - Email (.eml, .msg): 25 MB (25,000,000 B)
 * - Video (.mp4, .mov, .webm): 100 MB (100,000,000 B)
 * - Explicitly rejects raw archives, executables/scripts, and active web content (.svg, .html).
 */

export const MAX_IMAGE_BYTES = 50_000_000;
export const MAX_DOCUMENT_BYTES = 50_000_000;
export const MAX_EMAIL_BYTES = 25_000_000;
export const MAX_AUDIO_BYTES = 50_000_000;
export const MAX_VIDEO_BYTES = 100_000_000;

const BLOCKED_EXTENSIONS = new Set([
  ".zip",
  ".tar",
  ".gz",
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
]);

const VIDEO_EXTENSIONS = new Set([".mp4", ".mov", ".webm"]);
const EMAIL_EXTENSIONS = new Set([".eml", ".msg"]);

function fileExtension(name: string): string {
  const idx = name.lastIndexOf(".");
  return idx >= 0 ? name.slice(idx).toLowerCase() : "";
}

export function categoryLimitForFile(file: Pick<File, "name" | "type">): {
  category: string;
  maxBytes: number;
  label: string;
} {
  const ext = fileExtension(file.name);
  const mime = (file.type || "").toLowerCase();
  if (mime.startsWith("video/") || VIDEO_EXTENSIONS.has(ext)) {
    return { category: "video", maxBytes: MAX_VIDEO_BYTES, label: "100 MB" };
  }
  if (
    mime === "message/rfc822" ||
    mime === "application/vnd.ms-outlook" ||
    EMAIL_EXTENSIONS.has(ext)
  ) {
    return { category: "email", maxBytes: MAX_EMAIL_BYTES, label: "25 MB" };
  }
  if (mime.startsWith("audio/")) {
    return { category: "audio", maxBytes: MAX_AUDIO_BYTES, label: "50 MB" };
  }
  if (mime.startsWith("image/")) {
    return { category: "image", maxBytes: MAX_IMAGE_BYTES, label: "50 MB" };
  }
  return { category: "document", maxBytes: MAX_DOCUMENT_BYTES, label: "50 MB" };
}

export function validateUploadFile(file: Pick<File, "name" | "type" | "size">): string | null {
  if (!file.size || file.size <= 0) {
    return "Choose a non-empty file.";
  }
  const ext = fileExtension(file.name);
  const mime = (file.type || "").toLowerCase();
  if (
    BLOCKED_EXTENSIONS.has(ext) ||
    mime === "image/svg+xml" ||
    mime === "text/html" ||
    mime === "application/zip"
  ) {
    return (
      `File type "${ext || mime || "unknown"}" is not allowed. ` +
      "Upload images (JPEG, PNG, WebP, HEIC, TIFF), documents (PDF, Office, CSV, TXT), " +
      "email (.eml, .msg), audio, or video (MP4, MOV, WebM)."
    );
  }
  const { category, maxBytes, label } = categoryLimitForFile(file);
  if (file.size > maxBytes) {
    return `File exceeds the ${label} limit for ${category} uploads.`;
  }
  return null;
}

export function formatUploadResponseError(
  status: number,
  body: unknown,
  retryAfterHeader?: string | null,
): string {
  const record =
    body && typeof body === "object"
      ? (body as { code?: string; message?: string; detail?: { code?: string; message?: string } })
      : {};
  const code = record.code ?? record.detail?.code ?? "";
  const message = record.message ?? record.detail?.message ?? "";

  if (status === 413 || code === "file_too_large") {
    return (
      message ||
      "File exceeds the maximum allowed size for its category (50 MB images/documents/audio, 25 MB email, 100 MB video)."
    );
  }
  if (status === 415 || status === 422 || code === "file_type_mismatch") {
    return (
      message ||
      "Unsupported or mismatched file type. Archives, executables, HTML, and SVG files are not allowed."
    );
  }
  if (status === 429 || code === "file_rate_limited") {
    const retryNote =
      retryAfterHeader && /^\d+$/.test(retryAfterHeader.trim())
        ? ` Retry after ${retryAfterHeader.trim()} seconds.`
        : " Wait a moment and retry.";
    return `Upload rate limit reached. Your form inputs are preserved.${retryNote}`;
  }
  if (status === 503 || code === "file_provider_unavailable") {
    return "Evidence storage is temporarily unavailable — retry later. Your form inputs are preserved.";
  }
  return message || "Attachment rejected. Review the file and try again.";
}
