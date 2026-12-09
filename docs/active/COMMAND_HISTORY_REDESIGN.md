# Shared Command-History Redesign & Real Phase 1–3 Migration

- **Status:** Delivered (2026-12-09 — Slices 1–7 complete)
- **Owning review:** [COMMAND_HISTORY_2026-12-09_REVIEW_COMMENTS.txt](../pending_code_review_comments/COMMAND_HISTORY_2026-12-09_REVIEW_COMMENTS.txt)
- **Permanent platform target:** [docs/platform/command-history.md](../platform/command-history.md)
- **Related architecture:** [docs/ARCHITECTURE.md](../ARCHITECTURE.md), [docs/platform/persistence.md](../platform/persistence.md), [docs/PROJECT_LIFECYCLE.md](../PROJECT_LIFECYCLE.md)

## 1. Problem & Root Causes

The December 9, 2026 review of `docs/platform/command-history.md` and `app/platform/command_history/` (commit `90270756`) identified 17 actionable defects across 6 boundaries, including 4 P0 regressions/bugs:

1. **Brownfield data regression (`vendors` categories, P0):** switching provider category commands from `ensure_ascii=False` to `canonical_json` (`ensure_ascii=True`) breaks startup validation and idempotency replay for any retained workspace with non-ASCII category names or descriptions.
2. **Core validator bugs (`app/platform/command_history/validator.py`, P0):**
   - `_validate_effective_events` pops the entire `(entity_type, agg_id, correlation_id)` bucket and silently drops events with other actions (active tamper-check regression in `owner_accounting`; breaks multi-action rules on the same `entity_type`).
   - Every `EventRule` — even `role="child"` — is looked up by primary `agg_id`, making `validate_command_chain` incapable of validating child or multi-aggregate events; `CommandSpec.proof` also drops correlated events.
   - `noop_policy="derived"` falls through into `unchanged_primary_snapshot`, inverting derived effectiveness.
   - Missing receipt-envelope checks: `effective` not bounded to `{0, 1}`, `request["expectedRevision"]` not checked against `row["expected_revision"]`, `created_at` not validated with `canonical_utc`, no duplicate receipt/key/correlation guard, and broken sequential chaining when >1 primary event exists.
3. **Architectural cause of Phase 3 failure (P0/P1):** the previous `validator.py` hardcoded one rigid receipt schema (`response_json`, `response_fingerprint`, `result_revision`, `effective`, `created_at`, `after_snapshot == dict(row)`, UUID-only `idempotency_key`, empty initial state, and `ensure_ascii=True`). Because the 8 Phase 3 modules already have distinct brownfield receipt table shapes on disk, none of them could call `validate_command_chain` — all 8 kept bespoke chain walkers, 5 never consumed their specs in writers, no shared writer runner was built, and `FINANCE_CORE_COMMAND_SPECS` accumulated ~22 fabricated `EventRule` action names that were never executed.
4. **Error mapping & documentation drift (P1):** `owner_accounting` leaks uncaught `CommandIdentityError` (`ValueError`) past `router.py`; `owner_accounting/infrastructure/command_validation.py` has a dead `report_fields` comprehension; `docs/platform/command-history.md` and `docs/DOCUMENT_INVENTORY.md` overclaim Phases 1–3 complete while retaining pre-implementation draft prose.

## 2. Goals, Non-Goals & Brownfield Invariants

### Goals
- **Zero DDL or persisted format changes.** Every existing SQLite receipt table, column name, trigger, JSON encoding (`ensure_ascii`), `idempotency_key` rule, and audit marker snapshot shape stays 100% compatible with retained workspaces.
- **Eliminate "spec as third copy" by construction.** Every migrated module declares one `CommandSpec` table consumed by:
  1. a **shared write-time spec runner / audit scope** (`app/platform/command_history/runner.py`) that validates emitted audit footprints inside the write transaction before commit, and
  2. the **shared startup chain validator** (`app/platform/command_history/validator.py`) that replays receipts and audit events using the exact same `CommandSpec` + `ReceiptAdapter`.
- **Preserve every existing domain proof and cross-module audit boundary.** Domain transition reconstruction, response schemas, and trigger/DDL checks stay module-owned via `ProofContext` hooks; foreign/shared audit entity types (`task`, `task_reminder`, `party`, `party_contact_method`, `space_occupancy`, `file`, `file_link`) are verified per-correlation without false orphan failures from other modules.
- **Clean platform documentation.** Rewrite `docs/platform/command-history.md` in the concise, factual style of `docs/platform/persistence.md` once implementation passes all gates.

### Non-Goals
- No SQLite migrations or receipt table unification (brownfield data preservation takes precedence).
- No forced migration of Phase 4 modules (`maintenance`, `vendors` children, `parties`, `inspections`, `tasks`, `communications`, `intake`, `ai_governance`, `operator`, hosted recovery/coverage). They remain outside Phase 1–3 scope and are not claimed migrated.
- No unification of module-owned domain exceptions or response payload shapes.

## 3. Brownfield Wire-Format Inventory (All 9 Modules)

The kit must support every persisted receipt layout already shipped across the 9 modules without altering on-disk rows:

| Module | Receipt table | Deterministic order | Aggregate key | Revision / effect cols | Response / FP cols | Timestamp col | `ensure_ascii` | Idempotency key | Seeded origins | Marker `after_snapshot` | Owned orphan scope |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `owner_accounting` | `owner_rent_report_operations` | `(report_id, result_revision, effective DESC, created_at, id)` | `report_id` | `expected_revision`, `result_revision`, `effective` | `response_json` + `response_fingerprint` | `created_at` (strict UTC) | `True` | UUID | No | `dict(row)` | `owner_rent_report`, `owner_rent_report_operation` |
| `vendors` categories | `provider_category_command_operations` | `rowid` | `category_id` | `expected_revision`, `resulting_revision` (derived `effective`) | `result_json` (no response FP) | `created_at` (strict UTC) | **`False`** | UUID | Yes (`PROVIDER_CATEGORY_SEEDS`) | Compact 5-key dict | `provider_category`, `provider_category_command_operation` |
| `finance` expense categories | `expense_category_command_operations` | `rowid` | `category_id` | `expected_revision`, `resulting_revision` (derived `effective`) | `result_json` (no response FP) | `created_at` (strict UTC) | `True` | UUID | Yes (`EXPENSE_CATEGORY_SEEDS`) | Compact 5-key dict | `expense_category`, `expense_category_command_operation` |
| `tenants` | `tenant_command_operations` | `rowid` | `party_id` | `expected_revision`, `resulting_revision` (derived `effective`) | `result_json` (no response FP) | `created_at` (strict UTC) | **`False`** | UUID | No | Compact 5-key dict | `tenant_profile`, `tenant_command_operation` (`party`/`party_contact_method` foreign) |
| `owner_management` | `owner_concern_command_operations` | `rowid` | `concern_id` | `expected_revision`, `resulting_revision` (derived `effective`) | `result_json` (no response FP) | `created_at_utc` (strict UTC) | `True` | UUID | No | Compact 5-key dict | `owner_concern` (business actions), `owner_concern_command_operation`, `owner_concern_follow_up_operation` (`task` foreign) |
| `portfolio` inventory | `portfolio_inventory_operations` | `(property_id, result_revision, effective DESC, created_at, id)` | `property_id` | `expected_revision`, `result_revision`, `effective` | `response_json` + `response_fingerprint` | `created_at` (UTC) | `True` | Bounded 1..200 nonblank string | No | Row minus JSON cols | `portfolio_inventory_operation`, `("property", "inventory_command_applied")` (`space` shared with timeline) |
| `leases` | `lease_command_operations` | `(lease_id, result_revision, effective DESC, created_at, id)` | `lease_id` | `expected_revision`, `result_revision`, `effective` | `response_json` + `response_fingerprint` | `created_at` (UTC) | `True` | Bounded 1..200 nonblank string | No | Row minus JSON cols | `lease_command_operation`, `("lease", "command_applied")` (`space_occupancy` foreign) |
| `finance` core | `finance_command_operations` | `sequence` | `(scope_kind, scope_id)` | `expected_revision`, `result_revision`, `effective` | `response_json` + `response_fingerprint` | `created_at` (strict UTC) | `True` | UUID | No | Row minus JSON cols | `finance_command_operation`, `("finance_command_scope", "command_applied")` (`task`/`task_reminder` foreign) |
| `files` | `file_command_operations` | `rowid` (stateless per receipt) | `link_id` (non-revisioned receipt) | None on receipt table (`expectedRevision` only in `archive_link` request JSON) | `result_json` (no response FP) | `created_at` (UTC `+00:00`/`Z`) | **`False`** | UUID | No | `asdict(receipt)` | `file_command_operation` (`file`/`file_link` also written by verification & caller-tx links) |

## 4. Target Kit Architecture (`app/platform/command_history/`)

The package owns four focused modules and retires the legacy `app/platform/command_validation.py` shim (migrating its 4 remaining callers).

### 4.1 `envelope.py` — Canonicalization, Identity & Schema Primitives
- `CommandIdentityError(ValueError)` — kit-owned validation error; writers translate to their module error type, validators translate to `MigrationSchemaError`.
- `canonical_json(value: object, *, ensure_ascii: bool = True) -> str` — deterministic `sort_keys=True, separators=(",", ":"), allow_nan=False`, preserving per-module ASCII vs. UTF-8 wire compatibility.
- `fingerprint(value: str) -> str` — lowercase SHA-256 hex digest of UTF-8 string.
- `canonical_uuid(value: object) -> str` — exact lowercase canonical UUID string check.
- `bounded_nonblank_key(value: object, *, max_length: int = 200, require_trimmed: bool = True) -> str` — non-UUID bounded idempotency key check for `leases` and `portfolio`.
- `canonical_utc(value: object, *, strict_isoformat: bool = True) -> datetime` — UTC-aware ISO-8601 check (`strict_isoformat=True` requires exact `instant.isoformat() == value`; `False` accepts valid UTC offsets including `Z`).
- `validate_command_concurrency(expected_revision: int, idempotency_key: str, *, key_validator=canonical_uuid) -> None`.
- `receipt_payload`, `profile_timestamps`, `validate_receipt_schema` — retained from `command_validation.py`, which is deleted after updating its 4 callers (`attempt_fences.py`, `vendors/infrastructure/command_validation.py`, `vendors/infrastructure/child_command_validation.py`, `platform/tests/test_command_validation.py`).

### 4.2 `spec.py` — Declarative Single-Source-of-Truth Specs
- **`EventRule`** (frozen dataclass):
  - `entity_type: str`
  - `action: str`
  - `min_count: int = 1`
  - `max_count: int | None = 1`
  - `role: Literal["chain_snapshot", "business"] = "business"`
    - `"chain_snapshot"`: carries the aggregate/scope `before_snapshot` -> `after_snapshot` chain (either direct entity audit as in `owner_accounting`/`tenants`/`vendors`/`owner_management`/expense categories, or dedicated command witness as in `leases`/`portfolio`/`finance` core).
    - `"business"`: correlated business/child audit event verified for action, cardinality, predicate, and proof.
  - `match_scope: Literal["aggregate", "correlated"] = "aggregate"`
    - `"aggregate"`: matched event's `entity_id` must equal the receipt's primary aggregate entity ID.
    - `"correlated"`: matched event may have any `entity_id` under the receipt's `correlation_id` (child rows, batch items, secondary aggregates).
  - `owned: bool = True` — `True` if this module exclusively owns `(entity_type, action)` for orphan detection; `False` for foreign/shared entity types (`task`, `task_reminder`, `party`, `party_contact_method`, `space_occupancy`, or `file`/`file_link` outside command receipts).
  - `predicate: Callable[[Mapping[str, object], Mapping[str, object]], bool] | None = None`
  - `__post_init__` rejects `min_count < 0`, `max_count < min_count`, and non-singleton or non-aggregate `chain_snapshot` rules.
- **`VariantContext`** (frozen dataclass): `row`, `request`, `response`, `previous`, `extra` (mutable per-validation-run tracker dict, e.g., `leases`' `early_moves`).
- **`CommandVariant`** (frozen dataclass): `name: str`, `matcher: Callable[[VariantContext], bool]`, `event_rules: tuple[EventRule, ...]`.
- **`ProofContext`** (frozen dataclass): `row`, `request`, `response`, `effective: bool`, `previous`, `before`, `after` (normalized), `raw_after`, `correlated_events: tuple[Mapping[str, object], ...]`, `operation_event: Mapping[str, object]`, `extra: dict[str, object]`.
- **`CommandSpec`** (frozen dataclass):
  - `action: str`
  - `event_rules: tuple[EventRule, ...] = ()`
  - `variants: tuple[CommandVariant, ...] = ()`
  - `noop_policy: Literal["never", "allowed", "derived"] = "never"`
  - `noop_events: Literal["none", "unchanged_chain_snapshot"] = "none"`
  - `is_create: bool = False`
  - `strict_foreign_correlation: bool = True` — set `False` only on commands invoked inside a foreign caller's correlation (e.g., `tenants.resolve_contact` called during `parties` contact archival).
  - `successor_predicate: Callable[[Mapping[str, object], Mapping[str, object], Mapping[str, object]], bool] | None = None`
  - `proof: Callable[[ProofContext], None] | None = None`
  - `__post_init__` enforces invariants at import time:
    - rejects `is_create=True` with `noop_policy != "never"`;
    - rejects `noop_policy == "derived"` with `noop_events != "none"`;
    - rejects `noop_policy == "never"` with `noop_events != "none"`;
    - rejects >1 `role="chain_snapshot"` rule in any default or variant rule tuple.
  - Methods: `resolve_event_rules(ctx)`, `all_event_rules()`, `chain_snapshot_rule(ctx=None)`, `rule_for(entity_type, action=None, *, ctx=None)` (helper for writers so no writer indexes `event_rules[0]` blindly).
- **`ReceiptAdapter`** (frozen dataclass): captures the exact brownfield receipt table wire format from Section 3 (table column names, `aggregate_key` extractor, `aggregate_entity_id` extractor, `action_key` extractor, `ensure_ascii`, `idempotency_key_validator`, `request_fingerprint_fn`, `marker_snapshot_fn`, `timestamp_canonical_strict`, `revisioned: bool = True`, `allowed_actor_kinds: frozenset[str] | None = None`).
  - Note: removes unused `scope_kind` and `target_kind` fields from `CommandSpec` (dead metadata never read anywhere).

### 4.3 `runner.py` — Shared Spec-Consuming Writer Runner & `SpecAuditScope`
To eliminate writer/validator drift by construction, `runner.py` provides two composable primitives that run inside the module's existing immediate SQLite write transaction:

1. **`SpecAuditScope`**: wraps a transaction's audit sink (`record_change`) for one command invocation:
   - Tracks every `(entity_type, entity_id, action, before, after)` emitted under `correlation_id`.
   - Provides typed spec-driven helpers:
     - `scope.emit_chain_snapshot(entity_id, *, before, after, reason=..., ctx=...)` — reads `(entity_type, action)` directly from `spec.chain_snapshot_rule(ctx)`.
     - `scope.emit(entity_type, entity_id, action, *, before, after, reason=...)` — verifies `(entity_type, action)` exists in `spec.all_event_rules()` (raising immediately on undeclared entity/action!).
     - `scope.observe(entity_type, entity_id, action)` — records audits emitted by delegated cross-module ports (e.g., `tasks`, `parties`, `portfolio` timeline, `receipt_handoff`) sharing `correlation_id` so the commit-time check sees the full correlation footprint.
   - `scope.verify_before_commit(*, effective: bool, ctx: VariantContext)`:
     - Enforces `spec.noop_policy` and `spec.noop_events` before persisting the receipt:
       - `effective == False` and `noop_policy == "never"` -> raises `CommandSpecViolationError` (rolls back transaction!).
       - `effective == False` and `noop_policy == "allowed"` with `noop_events == "none"` -> requires zero emitted events.
       - `effective == False` and `noop_policy == "allowed"` with `noop_events == "unchanged_chain_snapshot"` -> requires exact 1 `chain_snapshot` event with unchanged state and zero `business` events.
       - `effective == True` -> evaluates every rule in `spec.resolve_event_rules(ctx)` for exact `(entity_type, action)` match and `[min_count, max_count]` bounds, and rejects any unconsumed emitted event!
     - For `noop_policy == "derived"`, computes `effective = len(emitted_business_events) > 0` directly from the scope.
2. **`execute_spec_command(...)`**: shared command-envelope orchestration inside an open transaction:
   - Looks up `spec = specs[action_key]`.
   - Validates `expected_revision` and `idempotency_key` via `adapter`, translating `CommandIdentityError` through the module's `on_validation_error` callback (preserving domain error types at API boundaries).
   - Canonicalizes `request_json` (using `adapter.ensure_ascii`) and computes `request_fingerprint` (using `adapter.request_fingerprint_fn`).
   - Checks idempotency replay via `load_prior_by_key(key)` before live-state lookup; on payload mismatch raises via `on_idempotency_conflict`; on match returns stored response JSON immediately.
   - Verifies current aggregate revision against `expected_revision` (when `adapter.revisioned`); on mismatch raises via `on_revision_conflict`.
   - Invokes the module's mutation callback with a live `SpecAuditScope`.
   - Runs `scope.verify_before_commit(...)`, builds the persisted receipt row using `adapter`'s exact column names and `ensure_ascii`, calls `store_receipt(row)`, and emits the exact operation marker audit (`adapter.operation_entity_type`, `adapter.operation_audit_action`, `after=adapter.marker_snapshot_fn(row)`).

Because every write goes through `SpecAuditScope` (and `execute_spec_command`), **any writer branch that emits an undeclared audit event, omits a required event, or violates `noop_policy` fails immediately during the write transaction and rolls back**, making silent writer/validator drift impossible.

### 4.4 `validator.py` — Unified Spec-Driven Chain Validator
`validate_command_chain(connection, *, config: ChainValidatorConfig, storage: ReceiptStorage, current_states: Mapping, initial_states: Mapping = {}, extra: dict | None = None)` implements:

1. **Wired `ReceiptStorage` protocol:** `load_ordered_receipts(connection) -> Iterable[Mapping[str, object]]` guarantees deterministic ordering per module (no raw unsorted iterables).
2. **Spec-derived SQL query:** loads `SELECT rowid AS _audit_position, * FROM audit_events WHERE entity_type IN :entity_types ORDER BY rowid` from `config.declared_entity_types()` (union of `adapter.operation_entity_type`, all `EventRule.entity_type` across specs & variants, and `legacy_entity_types`). Single bounded query — zero N+1 queries.
3. **Strict receipt-envelope checks (fixing Review Finding 1.4):**
   - Unique receipt `id`, `idempotency_key`, and `correlation_id` across all rows.
   - `canonical_uuid` on `id` and `correlation_id`; `adapter.idempotency_key_validator` on `idempotency_key`.
   - `canonical_utc(row[adapter.created_at_field], strict_isoformat=adapter.timestamp_canonical_strict)`.
   - Canonical JSON round-trip using `adapter.ensure_ascii` and request/response fingerprint verification.
   - `request_validator(row, request, response)` hook for module-owned request/response envelope identity fields (including checking `request["expectedRevision"] == row["expected_revision"]`, with a default check whenever `expectedRevision` is present in `request`).
   - Strict `effective` validation: `type(val) is int and val in (0, 1)` when explicit column, or `effective = result_revision - expected_revision` validated in `{0, 1}` when derived from `resulting_revision`.
   - Revision continuity (when `adapter.revisioned=True`): `expected_revision == prev_rev` (using `initial_states` for seeded rows), `result_revision == expected_revision + effective`, `(previous is None) == spec.is_create`.
   - `spec.successor_predicate(previous, row, request)` when `previous is not None`.
4. **Operation marker verification:** exact 1 event in `audit_events` for `(adapter.operation_entity_type, row["id"])` with `action == adapter.operation_audit_action`, `correlation_id == row["correlation_id"]`, `before_snapshot is None`, and `loads(after_snapshot) == adapter.marker_snapshot_fn(row)`.
5. **Exact, non-lossy event matching (fixing Review Findings 1.1, 1.2, 1.3):**
   - Events for `row["correlation_id"]` (excluding the operation marker) are matched **without popping unmatched actions**: each `EventRule` consumes only unconsumed events matching `(entity_type, action)` (plus `entity_id == agg_entity_id` when `match_scope == "aggregate"`).
   - Evaluates `min_count <= len(matched) <= max_count`, `rule.predicate`, and `adapter.allowed_actor_kinds` (when set).
   - **No-op semantics:**
     - `effective == 0` with `noop_policy == "never"` -> fail.
     - `effective == 0` with `noop_policy == "allowed"` and `noop_events == "none"` -> reject any owned (and if `strict_foreign_correlation`, any loaded) correlated events; state remains `previous`.
     - `effective == 0` with `noop_policy == "allowed"` and `noop_events == "unchanged_chain_snapshot"` -> consume exact 1 `chain_snapshot` event, verify `before == previous` and `canonical_json(normalized_after) == canonical_json(previous)`, and reject any remaining business events on this correlation.
     - `noop_policy == "derived"`: when `effective == 0`, reject any business events; when `effective == 1`, require >=1 matched business/chain_snapshot event.
   - **Strict per-receipt leftover check:** after matching all resolved rules for a receipt, any unconsumed **owned** event under that receipt's `correlation_id` fails immediately (and if `spec.strict_foreign_correlation` is `True`, any unconsumed foreign event under that receipt's `correlation_id` also fails immediately). This completely fixes the `owner_accounting` rogue-action bypass while supporting `tenants.resolve_contact` cleanly.
   - **Sequential snapshot chaining:** verifies `before == previous` and chains every `chain_snapshot` event into `histories[agg_key] = normalized_after`.
6. **Module-owned proof hook:** invokes `spec.proof(ProofContext(...))` with the full receipt, request, response, snapshots, all matched `correlated_events`, `operation_event` (with `_audit_position`), and `extra`.
7. **Final state & owned orphan reconciliation:**
   - When `adapter.revisioned=True`, compares `histories` against `current_states`.
   - Rejects any unconsumed **owned** audit event across the entire loaded table (orphan detection) using `config.is_owned_event(event)` (derived from `operation_entity_type` + `EventRule(owned=True)` pairs, with optional module predicate for tables with partial ownership such as `owner_concern` `BUSINESS_ACTIONS`).

## 5. Key Design Decisions

| # | Decision | Recommendation | Rationale |
| --- | --- | --- | --- |
| D1 | **Canonical JSON `ensure_ascii` compatibility for `vendors` categories** | Restore `ensure_ascii=False` on `vendors` category writer + validator via `ReceiptAdapter(ensure_ascii=False)`. For any non-ASCII category receipt written during the brief window on commit `90270756` (`ensure_ascii=True`), allow validator fallback to `ensure_ascii=True` ONLY if `ensure_ascii=False` mismatches while still requiring exact canonical match + fingerprint match under one of the two encodings? | Wait: commit `90270756` was never deployed to production (only local branch `hosted_mvp`, December 8), so restoring `ensure_ascii=False` cleanly preserves all deployed Pilot 0 and local workspaces without loosening validation to accept dual encodings. **Recommend strict `ensure_ascii=False` matching pre-`90270756`.** |
| D2 | **Runtime `SpecAuditScope` enforcement in writers** | Enforce `CommandSpec` inside the write transaction (`SpecAuditScope.verify_before_commit`) for all 9 modules — raising `CommandSpecViolationError` (triggering transaction rollback) if a writer emits an undeclared or incomplete audit footprint. | Makes writer/validator drift impossible by construction instead of relying solely on round-trip tests; zero SQL overhead and catches bugs immediately in unit tests and dev. |
| D3 | **Stateless `files` command validation model** | Support `ReceiptAdapter(revisioned=False)` in `validate_command_chain` so `files` uses the exact same spec + validator + `SpecAuditScope` pipeline without inventing fake revision columns on `file_command_operations`. | Avoids DDL changes while bringing `files` onto the real shared engine (including `allowed_actor_kinds`, spec-driven audit checks, and `file_command_operation` orphan detection). |
| D4 | **Retiring `app/platform/command_validation.py`** | Migrate the 4 remaining imports (`attempt_fences.py`, `vendors/infrastructure/command_validation.py`, `vendors/infrastructure/child_command_validation.py`, `platform/tests/test_command_validation.py`) to `app.platform.command_history` and remove `command_validation.py`. | Eliminates split platform command validation modules as originally decided in §9. |
| D5 | **Error mapping in `owner_accounting`** | Translate `CommandIdentityError` to `OwnerReportError` inside `OwnerRentReportService` (via `runner.py`'s `on_validation_error` callback), keeping HTTP 400 mapping in `owner_accounting/api/router.py` consistent with all other modules. | Prevents unhandled `ValueError` -> 500 and keeps platform errors behind domain service boundaries. |

## 6. Ordered Implementation Slices

Each slice is independently testable and preserves green focused tests + round-trip validation tests before proceeding.

### Slice 1 — Core Kit Redesign (`app/platform/command_history/`) & Legacy Shim Removal
- **Files:** `envelope.py`, `spec.py`, `runner.py` (new), `validator.py`, `__init__.py`; migrate 4 callers and remove `app/platform/command_validation.py`; delete stale `.pyc` remnants (`chain.cpython-314.pyc`, `command_spec.cpython-314.pyc`); expand `app/platform/tests/test_command_history.py` and `test_command_validation.py`.
- **Gate:** Full unit + negative/tamper tests covering every review finding (`1.1`–`1.6`): rogue extra action, multi-rule same `entity_type`, child/correlated rules, `noop_policy` (`never`/`allowed`/`derived`), `noop_events` (`none`/`unchanged_chain_snapshot`), `CommandVariant` runtime selection, `ProofContext.correlated_events`, `ReceiptAdapter` (`ensure_ascii=False`, bounded keys, derived `effective`, seeded `initial_states`, `revisioned=False`), invalid `effective=2`, mismatched `expectedRevision`, duplicate receipt/key/correlation IDs, `SpecAuditScope` commit-time rejection & rollback.

### Slice 2 — `owner_accounting` Pilot Upgrade + Immediate P0 `vendors` Categories Fix
- **Files:**
  - `owner_accounting`: `command_specs.py`, `service.py` (route through `execute_spec_command` + `SpecAuditScope`, map `CommandIdentityError` -> `OwnerReportError`), `command_validation.py` (fix dead `report_fields`, use `ReceiptAdapter` + `ReceiptStorage` + `ProofContext`).
  - `vendors` categories: `category_command_specs.py` (accurate per-action `noop_policy`), `category_commands.py` + `service.py` (restore `ensure_ascii=False` via `ReceiptAdapter`, route through `execute_spec_command` + `SpecAuditScope`), `category_command_validation.py` (migrate `CategoryHistory` chain validation onto `validate_command_chain` + `ProofContext`, remove unfiltered full-table scan dependency for categories).
- **Gate:** `test_owner_accounting.py`, `test_command_history.py`, `test_vendor_validation_roundtrip.py`, `test_category_command_readiness.py`, plus new regression tests for (a) non-ASCII provider category create/patch/replay/validate, (b) `owner_accounting` rogue extra audit action rejection, and (c) `owner_accounting` `CommandIdentityError` -> `OwnerReportError` mapping.

### Slice 3 — `finance` Expense Categories & `tenants`
- **Files:**
  - `finance` expense categories: `category_command_specs.py` (accurate `noop_policy`: `patch` allowed, `create`/`archive`/`restore` never), `category_commands.py` + `expense_service.py` (route category writes and audits through `execute_spec_command` + `SpecAuditScope`), `category_command_validation.py` (migrate onto `validate_command_chain` + `ReceiptStorage` + seeded `initial_states` + domain transition proof).
  - `tenants`: `command_specs.py` (mark `party`/`party_contact_method` `owned=False`; `resolve_contact` `strict_foreign_correlation=False`), `commands.py` + `service.py` (route through `execute_spec_command` + `SpecAuditScope`, preserve `ensure_ascii=False`), `command_validation.py` (migrate onto `validate_command_chain` + domain transition/creation proofs).
- **Gate:** `test_expenses.py`, `test_finance_validation_roundtrip.py`, `test_tenants.py`, `test_tenant_validation_roundtrip.py`, plus tamper tests (including `resolve_contact` shared correlation with `parties` and orphan `tenant_profile` rejection).

### Slice 4 — `owner_management` (Concerns) & `files`
- **Files:**
  - `owner_management`: `command_specs.py` (add `with_follow_up` variant on `create` including `("owner_concern", "follow_up_created")`, mark `task` `owned=False`), `commands.py` + `service.py` (route through `execute_spec_command` + `SpecAuditScope`), `command_validation.py` (migrate onto `validate_command_chain`, remove hardcoded `BUSINESS_ACTIONS` / action switch / `command.action != "patch"`).
  - `files`: `command_specs.py` (mark `file`/`file_link` `owned=False` for global orphan check while enforcing exact per-receipt correlation + `allowed_actor_kinds`), `commands.py` + `service.py` + `sqlite_repository.py` (emit command audits via `SpecAuditScope`, preserve `ensure_ascii=False`), `command_validation.py` (migrate onto `validate_command_chain` with `revisioned=False`, adding `file_command_operation` orphan audit check).
- **Gate:** `test_owner_management.py` / concern command & tamper tests, `test_files.py`, `test_command_readiness.py`, `test_files_validation_roundtrip.py`, plus `file_command_operation` orphan tamper test.

### Slice 5 — `portfolio` Inventory & `leases`
- **Files:**
  - `portfolio` inventory: `inventory_command_specs.py` (fix contradictory `noop_policy="allowed"` + `noop_events="unchanged_chain_snapshot"`, `create_property` `noop_policy="never"`, accurate `replace_ownerships` `reschedule`/`cancel` variants, `owned` scoping), `inventory_commands.py` (derive `INVENTORY_ACTIONS` from `INVENTORY_COMMAND_SPECS`), `service.py` (route `_inventory_write` through `execute_spec_command` + `SpecAuditScope`), `inventory_validation.py` (migrate onto `validate_command_chain` + domain proof).
  - `leases`: `command_specs.py` (add accurate `draft_void`, `early_move_out` closure, and `correct_start_date` timeline variants via `VariantContext`; `create` `noop_policy="never"`; `space_occupancy` `owned=False`), `commands.py` (derive `COMMAND_ACTIONS` from `LEASE_COMMAND_SPECS`), `service.py` (route `_command_write` through `execute_spec_command` + `SpecAuditScope`), `command_validation.py` (migrate onto `validate_command_chain`, deleting duplicate `BUSINESS_AUDITS` / hardcoded `draft_void` logic).
- **Gate:** `test_portfolio.py`, `test_inventory_validation_roundtrip.py` / portfolio round-trip tests, `test_leases.py`, `test_lease_validation_roundtrip.py` (including scheduled ownership reschedule/cancel, draft void, early move-out closure, and start-date correction).

### Slice 6 — `finance` Core (All 56 Actions Across `rent_ledger`, `expense`, `deposit_account`)
- **Files:**
  - `finance/application/command_specs.py`: audit and correct EVERY single one of the 56 action specs against actual writers (`service.py`, `expense_service.py`, `deposit_service.py`, `prepaid_check_service.py`, `late_fee_service.py`, `pay001_late_fee_adapter.py`, `receipt_handoff.py`) and validators (`command_validation.py`, `consumer_command_validation.py`), including accurate `noop_policy`, `task`/`task_reminder` `owned=False`, and `create_lease_late_fee_waiver` optional `late_fee_waiver` rule.
  - `finance/application/commands.py`: derive `SCOPE_ACTIONS` from `FINANCE_CORE_COMMAND_SPECS` (eliminating duplicate table), fix `validate_command_concurrency` UUID error message (Finding 4.3), integrate `SpecAuditScope` into `apply_finance_command` so every Finance write enforces its spec before commit.
  - `finance/infrastructure/command_validation.py` & `consumer_command_validation.py`: migrate chain validation onto `validate_command_chain` with `ReceiptAdapter` (`aggregate_key=(scope_kind, scope_id)`, `action_key=f"{scope_kind}:{action}"`), keeping `_required_roots` and per-scope `_rent_result` / `validate_consumer_result` as `ProofContext` domain proofs.
- **Gate:** Full Finance suite (`test_finance.py`, `test_expenses.py`, `test_deposits.py`, `test_prepaid_checks.py`, `test_late_fees.py`, `test_finance_validation_roundtrip.py`, `test_owner_accounting.py`) plus negative tests proving undeclared Finance audit events fail immediately at write time AND at startup validation.

### Slice 7 — Documentation Rewrite, Index Updates & Review Response
- **Files:**
  - Rewrite [docs/platform/command-history.md](../platform/command-history.md) in the concise, factual style of [docs/platform/persistence.md](../platform/persistence.md): "Current implementation", API & invariants (`envelope.py`, `spec.py`, `runner.py`, `validator.py`), accurate module adoption table (Phases 1–3 implemented vs. Phase 4 explicitly deferred), code entry points, and validation matrix.
  - Update [docs/DOCUMENT_INVENTORY.md](../DOCUMENT_INVENTORY.md) and [docs/active/README.md](README.md) (mark redesign delivered).
  - Save [COMMAND_HISTORY_2026-12-09_REVIEW_RESPONSE.txt](../pending_code_review_comments/COMMAND_HISTORY_2026-12-09_REVIEW_RESPONSE.txt) mapping every finding (1.1–6.3) to file/line changes and validation results.
  - Confirm `manual/` requires no changes (internal server platform refactor; zero operator workflow or configuration changes).
- **Gate:** `ruff check` and `ruff format --check` on every changed Python file; full focused validation matrix + workspace backup/restore round-trip check.

## 7. Validation Test Matrix

| Validation Area | Required Proof |
| --- | --- |
| **Happy paths** | End-to-end command execution + `validate_latest_schema` across all 9 modules (`owner_accounting`, `vendors` categories, `finance` expense categories, `tenants`, `owner_management`, `portfolio` inventory, `leases`, `finance` core — including every branch variant: `draft_void`, `early_move_out` closure, `correct_start_date`, `replace_ownerships` direct/reschedule/cancel, `carry_over_deposit`, `create_settlement` copy, `prepaid_check` handoff, `create_lease_late_fee_waiver`, `resolve_contact`, `create`+`follow_up`, `upload`/`archive_link`). |
| **Invalid combinations** | Kit rejects malformed UUIDs, non-UTC timestamps, `effective=2`, mismatched `expectedRevision`, invalid `CommandSpec` combinations at import time, undeclared writer audits (`SpecAuditScope`), disallowed no-ops (`noop_policy="never"`), rogue extra audit actions under an existing correlation, missing child events, orphan owned audits, broken snapshot chains, and wrong `actor_kind` (`files`). `owner_accounting` maps `CommandIdentityError` -> `OwnerReportError` (HTTP 400); `finance` preserves distinct revision vs. UUID error messages. |
| **Idempotency & retry** | Replaying identical key returns original immutable response without re-running mutation or emitting duplicate audits; reusing key with changed payload raises module-specific conflict error (including non-ASCII `vendors` category replay). |
| **Transaction rollback** | Fault injected inside `SpecAuditScope.verify_before_commit`, `store_receipt`, or operation marker audit rolls back the entire SQLite transaction leaving zero partial domain rows, receipts, or audit events. |
| **Persistence / schema validation** | Zero DDL changes; existing exact-schema & trigger checks remain green; pre-`90270756` retained SQLite fixtures (including non-ASCII UTF-8 `vendors` categories, non-UUID `leases`/`portfolio` idempotency keys, and seeded category origins) validate cleanly under `validate_latest_schema`. |
| **Backup / restore** | Workspace backup/export and restore preserve all command receipts, revisions, and correlated audits across all 9 modules and pass `validate_latest_schema` after restore. |
| **Query budget / N+1 constraints** | `validate_command_chain` executes **1** `audit_events` query per module (filtered by spec-derived `entity_type IN (...)`) plus **1** ordered receipts query — replacing `vendors`' unfiltered full-table `audit_events` scan for categories and introducing zero per-receipt SQL queries inside the chain loop. `SpecAuditScope` performs zero extra SQL queries at write time. |

## 8. Slice Status & Checkpoints

| Slice | Scope | Status | Checkpoint |
| --- | --- | --- | --- |
| Slice 1 | Core kit (`envelope`, `spec`, `runner`, `validator`) + remove `command_validation.py` + kit tests | Done | 2026-12-09: `envelope.py`, `spec.py`, `runner.py`, `validator.py` redesigned; 4 callers migrated & `command_validation.py` removed; 32 tests + ruff pass |
| Slice 2 | `owner_accounting` pilot + P0 `vendors` categories fix & migration | Done | 2026-12-09: `owner_accounting` routed through `execute_spec_command` + `OwnerReportError` mapping + static `_REPORT_FIELDS`; `vendors` categories restored to `ensure_ascii=False` + migrated to `execute_spec_command` & `validate_command_chain`; 58 tests + ruff pass |
| Slice 3 | `finance` expense categories + `tenants` | Done | 2026-12-09: both modules migrated to `execute_spec_command`, `SpecAuditScope`, `ReceiptAdapter`, and `validate_command_chain` (`tenants` preserving `ensure_ascii=False` and `resolve_contact` `strict_foreign_correlation=False`); 46 tests + ruff pass |
| Slice 4 | `owner_management` (concerns) + `files` | Done | 2026-12-09: `owner_management` migrated to `execute_spec_command` + `with_follow_up` variant + `validate_command_chain`; `files` migrated to `SpecAuditScope` + `validate_command_chain` (`revisioned=False`, `file_command_operation` orphan checks); 115 tests + ruff pass |
| Slice 5 | `portfolio` inventory + `leases` | Done | 2026-12-09: both modules migrated to `SpecAuditScope` + `validate_command_chain` + accurate variants (`reschedule`/`cancel`, `draft_void`, `after_early_move_out`, `timeline_corrected`) and unified action sets; 60 tests + ruff pass |
| Slice 6 | `finance` core (all 56 actions + `SpecAuditScope` + `validate_command_chain`) | Done | 2026-12-09: all 56 actions reconciled against writers/validators; `SCOPE_ACTIONS` derived from specs; `SpecAuditScope` wired in `command_operations.py`; `command_validation.py` migrated to `validate_command_chain`; initial rev-0 no-op witness supported for `allow_any_initial`; 130/130 `test_command_history`+`test_command_validation`+`test_owner_accounting`+`test_finance`+`test_expenses` + ruff pass |
| Slice 7 | Rewrite `docs/platform/command-history.md`, update indexes, write review response | Done | 2026-12-09: rewrote `docs/platform/command-history.md`, updated `docs/DOCUMENT_INVENTORY.md` & `docs/active/README.md`, saved `COMMAND_HISTORY_2026-12-09_REVIEW_RESPONSE.txt`; all 44 changed Python files pass `ruff check` & `ruff format --check` |
