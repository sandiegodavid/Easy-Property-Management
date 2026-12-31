# Managed evidence files

## Responsibility and identities

Files owns immutable logical metadata/hash, exact storage location/state, validated domain associations and safe byte retrieval. One logical file can have several owning-workflow links. Identical bytes may share local physical content while remaining distinct uploads. Business modules retain IDs and approved purposes, not storage paths or copied metadata.

## Storage and publication

Managed local storage is `files/managed/<sha256>` under the external workspace (`storage_provider = "local"`, 50 MiB ceiling `LOCAL_MAX_FILE_BYTES`). Safe display names are NFC and at most 255 UTF-8 bytes, with separators/control characters rejected; names never choose paths. Local storage verifies regular files, exact size/hash, and symlink boundaries before reuse/read.

**Hosted Cloudflare R2 storage (`STORAGE-001`, implemented & locally verified, `storage_provider = "r2"`):** AWS S3 is not supported. Hosted workspaces raise the ceiling to 100 MB (`HOSTED_MAX_FILE_BYTES = 100_000_000`) and run server-side allowlist, magic-byte sniffing, and OOXML zip-bomb verification (`upload_verifier.py`) with per-category caps: **Email 25 MB** (`.eml`/`.msg`), **Images 50 MB** (JPEG/PNG/WebP/HEIC/HEIF/TIFF; SVG rejected), **Documents 50 MB** (PDF/TXT/CSV/OOXML/legacy `.doc`/`.xls`), **Audio 50 MB** (MP3/M4A/AAC/WAV/OGG/Opus/WebM audio), and **Video 100 MB** (MP4/MOV/WebM video), rejecting raw archives/executables/active web content (`415 file_type_not_allowed`, `422 file_type_mismatch`, `413 file_too_large`). Blobs are encrypted container-side (`cse_crypto.py`, `epm-evidence-cse-v1`: 144-byte HMAC-protected header, 1 MiB AES-256-GCM chunks, HKDF per-blob DEK/nonces, 48-byte workspace `context_binding`) under KMS-wrapped workspace KEKs in `recovery.sqlite` (`evidence_keys.py`) and uploaded through `epm-blob-proxy` (`r2_content_store.py`) using two-phase commit leases (`acquire_lease` → in-TX `confirm_lease_for_commit` → post-commit `release_lease`), workspace-scoped SHA-256 dedup, and `412` concurrent conditional-write loser verification.

Publish and verify before committing available metadata. Caller-owned attachment batches retain leases through database commit, coalesce local digest locks, release after success and roll back only operation-owned content in reverse order after failure. A process stop can leave orphan bytes; explicit verification reports them without inventing metadata or deleting automatically. Cleanup failures remain visible, with bounded safe audit attention.

## Associations, lifecycle and downloads

Every association uses the owning entity/purpose policy on the caller's transaction. Unknown targets/purposes and protected lifecycle fail closed. Public upload requires an owning context; Intake's immutable revision associations require its own workflow. Generic file discovery/linking is not provided.

Logical metadata and bytes have no physical-delete lifecycle. An incorrect association can be archived only with owning approval, confirmation/reason, expected link revision and UUID key. Active link revision is 1 and archived revision 2; archival is irreversible. Display missing/quarantined evidence explicitly, with unavailable download rather than an empty list.

Content GET streams a private verified snapshot and removes it when delivery finishes or fails (returning attachment disposition, `X-Content-Type-Options: nosniff`, and `Cache-Control: no-store`). For hosted R2 objects, `/api/files/{file_id}/content` also supports `O(1)` authenticated HTTP `Range` media playback (`206 Partial Content` / `416 Range Not Satisfiable`, `Accept-Ranges: bytes`). Operational read errors and rate limits (`file_provider_unavailable`, `429 file_rate_limited` with `Retry-After`) leave integrity state unchanged. Explicit writer-locked verification sets missing/quarantined/restored available and records audit; outages are never misclassified as missing. Local backup/export verifies all retained local content; hosted R2 workspaces use reference-only R2 backups (`epm-hosted-recovery-v2-r2-refs`) rather than duplicating blob bytes.

## Command recovery and integrity

Upload/archive retain immutable original receipts. Fingerprints include verified content identity and normalized metadata/context, or link revision/confirmation/reason. Same-key replay precedes later target-state changes. Key/ID lookup is indexed and never republishes bytes. Lost upload responses are reconciled before another attempt.

Storage verification is a separate explicit operation, not an OPS recoverable business command. A full verification checks retained local file bytes against recorded SHA-256 digests and sizes (reconciling `files/managed/` for missing, orphaned, or unverifiable entries) and, in hosted R2 mode, verifies R2 ciphertext/tag integrity (`verify_content`), updating `integrity_check_state` (`verified` / `verification_pending`), surfaced via `GET /api/files/integrity-attention` and batched hosted `POST /api/hosted/settings/verify-evidence` (25 files/batch; transient `file_provider_unavailable`/`file_rate_limited` defers remaining files without altering `storage_state`). Cleanup resolution requires a clean result across configured stores and excludes warnings opened after the scan started. Startup validates schema and retained metadata without rewriting file states. Restoring local availability requires the exact original bytes.

## API families

`/api/files`, file metadata/content/verification/command lookup and `/api/file-links/{id}` own generic plumbing. Each business screen supplies its permitted context. Current metadata, link and command tables are listed below; the older three-table-only planning description is superseded by the implemented command ledger.

## Implementation map

- [Domain values and invariants](../../application/apps/server/app/modules/files/domain).
- [Use cases and application ports](../../application/apps/server/app/modules/files/application).
- [HTTP contracts](../../application/apps/server/app/modules/files/api).
- [Persistence and source adapters](../../application/apps/server/app/modules/files/infrastructure).

Persistence identities below are read from the current models. Column definitions, checks and indexes live in the linked models and the [current baseline](../../application/database/sqlite-migrations/versions/0001_initial_schema.py); update them together.

| Tables | Model definitions |
| --- | --- |
| `file_records`, `file_links`, `file_content_locations`, `file_publication_cleanup_attentions`, `file_command_operations` | [sqlalchemy_models.py](../../application/apps/server/app/modules/files/infrastructure/sqlalchemy_models.py) |

## Validation

The following executable specifications are the starting point for focused validation. This documentation consolidation did not rerun them or establish feature completion.

- [test_command_readiness.py](../../application/apps/server/app/modules/files/tests/test_command_readiness.py).
- [test_files.py](../../application/apps/server/app/modules/files/tests/test_files.py).
- [test_verification_and_replay.py](../../application/apps/server/app/modules/files/tests/test_verification_and_replay.py).
- [test_storage_001_2.py](../../application/apps/server/app/modules/files/tests/test_storage_001_2.py).
- [test_storage_001_5_review.py](../../application/apps/server/app/modules/files/tests/test_storage_001_5_review.py).
- [test_pr2_review_fixes.py](../../application/apps/server/app/modules/files/tests/test_pr2_review_fixes.py).

Use the [shared validation matrix](../platform/persistence.md#validation-matrix) when changing this boundary. Core browser acceptance is recorded in [browser validation](../ui/validation.md); later capability acceptance remains in [active work](../active/README.md).

## Planned statement artifact policy

[OWNER-001](../active/owner-accounting/OWNER-001_DESIGN.md) requires purpose-restricted managed PDFs with recoverable publication. Ordinary individual evidence permission cannot unlock an issued statement through generic file, range, preview, search or linked endpoints. Authorize by logical artifact and recipient even when physical bytes are shared. Keep candidate PDFs and delivery ZIPs temporary. Original evidence keeps its source permissions.
