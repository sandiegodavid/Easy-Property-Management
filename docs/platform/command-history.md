# Shared command history, receipts and retained-history validation

## Current implementation

The server consolidates command receipt plumbing, write-time audit enforcement, and startup retained-history validation in `app/platform/command_history/` (retiring the former `app/platform/command_validation.py` shim). The package owns four focused modules:

- **`envelope.py`** — canonical JSON serialization (`canonical_json(..., ensure_ascii=...)`), SHA-256 `fingerprint`, identity checks (`canonical_uuid`, `bounded_nonblank_key`, `canonical_utc`), `validate_command_concurrency`, and receipt-schema helpers (`receipt_payload`, `profile_timestamps`, `validate_receipt_schema`). Envelope errors raise `CommandIdentityError(ValueError)`; domain services map this to their module error type, and startup validators translate it into `MigrationSchemaError`.
- **`spec.py`** — single-source-of-truth declarative specs (`CommandSpec`, `EventRule`, `CommandVariant`, `VariantContext`, `ProofContext`, `ReceiptAdapter`). `EventRule` declares `(entity_type, action)`, cardinality (`min_count`, `max_count`), `role` (`"chain_snapshot"` or `"business"`), `match_scope` (`"aggregate"` or `"correlated"`), and `owned` (`True` for orphan-checked module events, `False` for shared/foreign entity types such as `task`, `task_reminder`, `party`, `party_contact_method`, `space_occupancy`, or `file`/`file_link`). `CommandSpec` validates invariants at import time (forbidding illegal `is_create` / `noop_policy` / `noop_events` combinations and multiple `chain_snapshot` rules).
- **`runner.py`** — write-time enforcement (`SpecAuditScope`, `execute_spec_command`, `CommandSpecViolationError`). `SpecAuditScope` wraps the transaction's audit sink, rejects undeclared `(entity_type, action)` writes immediately, observes cross-module correlated audits, and executes `verify_before_commit(...)` inside the open SQLite write transaction before storing the receipt and operation marker. Any missing, extra, or disallowed no-op audit raises `CommandSpecViolationError` and rolls back the transaction.
- **`validator.py`** — generic startup chain validator (`validate_command_chain`, `ChainValidatorConfig`, `ReceiptStorage`, `ValidationInputs`). Loads receipts in deterministic order through `ReceiptStorage` and loads `audit_events` in a single spec-derived `WHERE entity_type IN (...)` query. Verifies unique receipt/idempotency/correlation IDs, canonical JSON and fingerprints, UTC timestamps, strict `effective in (0, 1)`, revision continuity, operation marker exactness, non-lossy per-rule event matching, sequential `before_snapshot` -> `after_snapshot` chaining, module-owned `ProofContext` domain proofs, final state agreement, and global orphan rejection for owned entity types.

## Brownfield retained-history invariants

Receipt tables are brownfield persisted data; no SQLite DDL or wire-format unification is performed. `ReceiptAdapter` preserves every module's on-disk receipt contract:

- **Wire encoding:** `ensure_ascii=False` is preserved for `vendors` categories, `tenants`, and `files`; `ensure_ascii=True` is preserved for the remaining six modules.
- **Idempotency keys:** canonical lowercase UUIDs by default, and trimmed bounded nonblank keys (`1..200` chars) for `leases` and `portfolio` inventory.
- **Revision and effectiveness shapes:** explicit `effective` columns (`owner_accounting`, `portfolio`, `leases`, `finance` core), revision-delta derived effectiveness (`vendors` categories, `finance` expense categories, `tenants`, `owner_management`), seeded initial baselines (`vendors` and `finance` expense categories), composite `(scope_kind, scope_id)` scopes with `allow_any_initial=True` (`finance` core), and non-revisioned per-receipt validation (`files`, `revisioned=False`).
- **Append-only specs:** action names stored in receipts are part of the persisted format and are never renamed or deleted for shipped actions. When an action's audit footprint branches, a `CommandVariant` selected by a persisted receipt/request/response discriminator is added to the spec.
- **Shared-table orphan boundaries:** foreign or cross-module audit entity types use `owned=False` (or an explicit `owned_event_predicate`) so per-receipt correlation checks remain strict without falsely flagging audits written by other modules.

## Module adoption matrix

| Module | Receipt table | Writer enforcement | Startup validation | Notes |
| --- | --- | --- | --- | --- |
| `owner_accounting` | `owner_rent_report_operations` | `execute_spec_command` + `SpecAuditScope` | `validate_command_chain` + `ProofContext` | Maps `CommandIdentityError` to `OwnerReportError`; `unchanged_chain_snapshot` no-ops |
| `vendors` categories | `provider_category_command_operations` | `execute_spec_command` + `SpecAuditScope` | `validate_command_chain` + `ProofContext` | `ensure_ascii=False`; seeded `PROVIDER_CATEGORY_SEEDS` baseline |
| `finance` expense categories | `expense_category_command_operations` | `execute_spec_command` + `SpecAuditScope` | `validate_command_chain` + `ProofContext` | Seeded `EXPENSE_CATEGORY_SEEDS` baseline; `patch` allows no-op |
| `tenants` | `tenant_command_operations` | `execute_spec_command` + `SpecAuditScope` | `validate_command_chain` + `ProofContext` | `ensure_ascii=False`; `resolve_contact` uses `strict_foreign_correlation=False` |
| `owner_management` (concerns) | `owner_concern_command_operations` | `execute_spec_command` + `SpecAuditScope` | `validate_command_chain` + `ProofContext` | `create` `with_follow_up` variant; `task` `owned=False` |
| `files` | `file_command_operations` | `SpecAuditScope` | `validate_command_chain` (`revisioned=False`) | `ensure_ascii=False`; enforces `allowed_actor_kinds` and `file_command_operation` orphan checks |
| `portfolio` inventory | `portfolio_inventory_operations` | `SpecAuditScope` | `validate_command_chain` + `ProofContext` | Bounded nonblank keys; `replace_ownerships` `reschedule`/`cancel` variants |
| `leases` | `lease_command_operations` | `SpecAuditScope` | `validate_command_chain` + `ProofContext` | Bounded nonblank keys; `draft_void`, `after_early_move_out`, `timeline_corrected` variants |
| `finance` core (56 actions) | `finance_command_operations` | `SpecAuditScope` in `store_command` | `validate_command_chain` + `ProofContext` | Composite `(scope_kind, scope_id)`; `SCOPE_ACTIONS` derived from specs |

### Deferred / outside scope

`maintenance`, `vendors` children, `parties`, `inspections`, `tasks`, `communications`, `intake`, `ai_governance`, `operator`, and hosted recovery/coverage validators are not migrated onto `validate_command_chain` (optional Phase 4). `vendors` children and `attempt_fences` already import envelope primitives from `app.platform.command_history`.

## Validation matrix

| Area | Required proof when changing the boundary |
| --- | --- |
| Happy paths | Command execution + `validate_latest_schema` across every action and `CommandVariant` branch |
| Invalid combinations | Import-time `CommandSpec` invariants, undeclared write-time audits (`CommandSpecViolationError`), malformed UUID/UTC/revision/`effective`, rogue extra correlated actions, missing child events, orphan owned audits, and domain error mapping |
| Retry and idempotency | Same key replays original response without re-running mutation or duplicating audits; changed payload conflicts (including non-ASCII UTF-8 payloads) |
| Transaction rollback | Failure in `SpecAuditScope.verify_before_commit`, receipt insert, or marker audit rolls back all domain and audit writes |
| Persistence / schema | Zero DDL changes; exact trigger/schema checks and pre-existing retained-workspace fixtures validate cleanly |
| Query bounds | One ordered receipt query and one spec-derived `audit_events` `IN (...)` query per module; zero extra write-time SQL queries from `SpecAuditScope` |

## Code entry points

- [Command-history package](../../application/apps/server/app/platform/command_history/__init__.py) (`envelope.py`, `spec.py`, `runner.py`, `validator.py`).
- [Kit unit and integration tests](../../application/apps/server/app/platform/tests/test_command_history.py) and [envelope/schema tests](../../application/apps/server/app/platform/tests/test_command_validation.py).
- [Persistence and transactions guide](persistence.md).
- [Redesign record](../active/COMMAND_HISTORY_REDESIGN.md).
