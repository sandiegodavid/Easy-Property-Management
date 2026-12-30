# Operator exports operational store (`exports.sqlite`)

[Schema master](overview.md) · [Schema resource ownership](schema-resources.md) · [DATA-004 design](../active/DATA-004_DESIGN.md) · [Executable baseline](../../application/database/exports-migrations/versions/exports_0001_initial.py)

Per-Operator protected operational store for `DATA-004` workspace CSV exports (`HostedStore.EXPORTS`, revision `exports_0001_initial`). Kept outside the business SQLite database, encrypted backups, R2 evidence buckets, and portable recovery archives.

## Ownership and boundaries

- **Owner:** `exports` module (`application/apps/server/app/modules/exports/infrastructure/`).
- **Initialization & validation:** Exclusively via `app.platform.hosted_schema.initialize_store(HostedStore.EXPORTS, ...)` and `validate_schema(..., HostedStore.EXPORTS, ...)` using `application/database/exports-migrations/`. Shared read-only record validation (`validate_exports_records`) runs in both runtime schema validation and `python -m app.workspace_audit --exports-db`.
- **Privacy & backup boundary:** Retained tables never store raw request keys, raw verification proofs, download grants, CSV cells, original filenames, or financial totals. Short-lived encrypted display summaries live exclusively in `export_transient_results` and are deleted immediately upon expiry, deletion, invalidation, or missing-artifact detection.

## Tables (`exports_0001_initial`)

| Table | Purpose | Key invariants and triggers |
| --- | --- | --- |
| `export_meta` | Singleton (`id = 1`) workspace binding, monotonic `workspace_generation`, and emergency `admissions_suspended` flag. | `id` and `workspace_id` immutable; `workspace_generation` monotonic; `revision` strictly `OLD.revision + 1`; `admissions_suspended = 1` requires `suspension_reason_code`. |
| `export_operations` | Scoped idempotent export jobs, lifecycle/stage/artifact states, byte reservations, counts, and retention metadata. | Unique scoped `(workspace_id, workspace_generation, initiating_member_id, request_key_fingerprint)`; partial unique index `export_operations_one_active_per_workspace` enforcing one active generation per workspace; immutable intent columns; terminal outcome freeze (`lifecycle_state`, `started_at`, `snapshot_at_utc`, `completed_at`, `package_bytes`, `total_rows`, counts, `artifact_handle`); `canceling` may only finish `canceled`, `failed`, or `interrupted` (never `complete`/`partial`); monotonic `artifact_state` (never resurrects `available`); absolute immutable `expires_at`; delete blocked when `legal_hold = 1`, active, `available`, or `reserved_bytes > 0`; 30-day compaction clears `reusable_selection_json` and `disclosures_json`. |
| `export_datasets` | Per-operation dataset selection origin, disclosure booleans, execution outcome, nullable `row_count`, and safe warning/reason codes. | Composite PK `(operation_id, dataset_key)`; FK `operation_id → export_operations.operation_id` (`ON DELETE RESTRICT`); `outcome_status = 'included'` requires `row_count IS NOT NULL` while absent states require `row_count IS NULL`; `BEFORE UPDATE` and `BEFORE INSERT` blocked once parent operation reaches terminal state; `BEFORE INSERT` blocks `INSERT OR REPLACE` on existing `(operation_id, dataset_key)`; `BEFORE DELETE` blocked while parent operation is protected (`legal_hold = 1`, active, `available`, or `reserved_bytes > 0`). |
| `export_events` | Append-only attributed operational audit stream (`sequence_no` strictly monotonic per workspace). | Strictly append-only (`BEFORE UPDATE` aborts); `DELETE` blocked while referenced operation still exists; `measurements_json` bounded (`AUDIT_JSON`) and validated against forbidden sensitive/financial keys. |
| `export_transient_results` | Short-lived artifact pointer (`artifact_handle`, `artifact_sha256`, `expires_at`) and optional AEAD-encrypted display summary (`12`-byte nonce). | PK/FK `operation_id → export_operations.operation_id` (`ON DELETE RESTRICT`); immutable identity columns; required while `artifact_state = 'available'` and deleted immediately upon any terminal artifact transition. |
