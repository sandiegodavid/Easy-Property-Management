# Workspace storage, portable export, and local dev recovery

## Workspace boundary

Each operator's data lives in one isolated workspace directory outside the Git checkout. In **hosted production**, the platform provisions a private persistent mount per operator container with off-host encrypted Cloudflare R2 + GCP Cloud KMS backups and operator-authorized self-service restore (see [Hosted Live Architecture](../hosting/ARCHITECTURE.md)). In **local development, testing, and demo mode**, the workspace is a configurable external folder pointed to by a Git-ignored machine-local locator. The non-secret manifest carries stable workspace identity/version. SQLite is under `database/`; retained files are under `files/`; exports/backups have separate locations. Opening never silently initializes a replacement empty database.

Initialization/open checks paths, private permissions, exact current schema, retained records and runtime writer ownership. New workspaces initialize at the latest schema; during the greenfield phase, workspaces use the latest schema under the [project lifecycle guide](../PROJECT_LIFECYCLE.md). A server-lifetime writer lock and runtime readiness protect writes. Reopen/restore changes runtime epoch so old continuations cannot cross runtime boundaries.

## Portable recovery

Backup/export create one versioned authenticated-encrypted package with manifest, consistent SQLite snapshot and verified retained files. Passphrases require at least 12 characters. Credentials and machine-local external authorization are excluded. The package keeps stable IDs, audit, command receipts, source history and managed evidence.

Publish only complete verified encrypted archives to a separately configured destination. Destination checks require atomic hard-link publication; unsupported filesystems fail configuration. Restore validates into a new/empty external destination and never overwrites or switches the active workspace automatically. Validate identity, exact schema, retained data, file hashes and archive path safety before using it.

Manual local backup is available through CLI. Optional daily backup stores the passphrase in the OS credential store only after explicit opt-in; startup composes the scheduler and exposes outcome/failure state. Local `WorkspaceArchiveService` packages local managed files (`files/managed/<sha256>`) and refuses R2 rows unless a configured R2 `portable_exporter` is supplied (`portable_export.py` streams detached offline-restorable `EPMB` exports rewriting `'r2'` → `'local'`). Hosted backups (`HostedWorkspaceRecoveryService` + `r2_recovery.py`) use reference-only R2 manifests (`epm-hosted-recovery-v2-r2-refs`), enforcing the complete-R2 gate, embedding wrapped `evidence_keys`, publishing Ed25519-signed `control/evidence-refs.json` via `evidence_ref_publication_state`, and running 4-state R2 restore verification (`verified` / `verification_pending` / `missing` / `quarantined`).

## Operational entry points

Follow the [root README](../../README.md#local-workspace-foundation) for environment/configuration and CLI commands. `WorkspaceService` initializes/opens; archive/backup services validate, publish and restore; `runtime.py` owns readiness/lifetime; bootstrap composes API and scheduling. Operator bootstrap supplies safe browser guidance when a workspace is unavailable.

For offline, read-only snapshot verification, run `python -m app.workspace_audit <workspace-or-sqlite-path>` (`app/workspace_audit.py`). It reuses the runtime Tier 1 + Tier 2 validator registry, verifies `workspace.json` and local `files/managed/` bytes, supports optional hosted cross-store assignment consistency checks, and explicitly reports `r2_content: skipped (offline_r2_unverified)` for offline snapshots containing R2 records.

Keep portable identity separate from host configuration and runtime epoch. Recovery must never mistake a missing workspace for a verified empty portfolio.

## Implementation map

- [Domain values and invariants](../../application/apps/server/app/modules/workspace/domain).
- [Use cases and application ports](../../application/apps/server/app/modules/workspace/application).
- [HTTP contracts](../../application/apps/server/app/modules/workspace/api).
- [Persistence and source adapters](../../application/apps/server/app/modules/workspace/infrastructure).

## Validation

The following executable specifications are the starting point for focused validation. This documentation consolidation did not rerun them or establish feature completion.

- [test_api.py](../../application/apps/server/app/modules/workspace/tests/test_api.py).
- [test_backup_service.py](../../application/apps/server/app/modules/workspace/tests/test_backup_service.py).
- [test_bootstrap_gate.py](../../application/apps/server/app/modules/workspace/tests/test_bootstrap_gate.py).
- [test_command_baseline.py](../../application/apps/server/app/modules/workspace/tests/test_command_baseline.py).
- [test_locking.py](../../application/apps/server/app/modules/workspace/tests/test_locking.py).
- [test_service.py](../../application/apps/server/app/modules/workspace/tests/test_service.py).
- [test_workspace_audit.py](../../application/apps/server/app/platform/tests/test_workspace_audit.py).
- [test_storage_001_3.py](../../application/apps/server/app/modules/hosted_recovery/tests/test_storage_001_3.py).
- [test_h05_operator_restore_and_recovery_mode.py](../../application/apps/server/app/modules/hosted_recovery/tests/test_h05_operator_restore_and_recovery_mode.py).

Use the [shared validation matrix](../platform/persistence.md#validation-matrix) when changing this boundary. Core browser acceptance is recorded in [browser validation](../ui/validation.md); later capability acceptance remains in [active work](../active/README.md).
