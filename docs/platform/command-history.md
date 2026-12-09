# Shared Command-History Design

Status: implemented (December 8, 2026) — Phase 1 (`app/platform/command_history/` kit), Phase 2 (`owner_accounting` pilot), and Phase 3 (all 8 table-driven modules: `vendors` categories, `tenants`, `leases`, `owner_concerns`, `portfolio` inventory, `finance` expense categories, `finance` core, and `files`) are implemented; Phase 4 (opportunistic envelope adoption in maintenance and remaining modules) is optional. This document proposes a common pattern and shared code for command receipts, audit expectations, and retained-history validation across the server modules. It grows out of the December 8, 2026 hardening audit; the reasoning is preserved alongside the conclusions so a future reader can see why each decision was taken.

## 1. Problem

Every consumer module independently implements the same machinery:

- A command envelope: canonical JSON, request and response fingerprints, idempotency keys, expected/result revision arithmetic.
- A receipt or operation table recording each command.
- Audit events correlated to the command, plus a marker or operation event.
- A startup validator that replays the retained receipts and audit events and rejects the workspace if the history does not reconstruct exactly.

The implementations are near-copies with local variations. Finance has `canonical_json`, maintenance has `canonical_payload`, files has `command_json`. The leases, tenants, owner-concern, and owner-accounting validators each re-walk the same receipt chain with the same checks: cardinality, before/after snapshot chaining, no-op legality, orphan-audit rejection.

The failure mode this creates is drift between a writer's branches and a validator's hand-maintained expectation list. On December 8, 2026, two production defects of exactly this class were found and fixed:

- The finance validator's history loader omitted `security_deposit_transfer` from its audit entity list, so any workspace containing a deposit carry-over failed validation at restart. The writer had the branch; the validator's list did not.
- The inventory validator expected the audit pair (property, ownership_changed) for every `replace_ownerships` command, but the scheduled reschedule and cancel branches emit only `property_ownership` events. A workspace with a scheduled ownership change could not reopen.

Both defects were invisible to the modules' own functional tests, because the tests exercised the writer without running the startup validator over the resulting history. The hardening audit closed the coverage gap with round-trip tests, but the structural cause remains: the same fact (which audit events a command emits) is written down twice, once in the writer and once in the validator, and the two copies can disagree.

## 2. Evidence that sharing works

Three modules already share semantics in three different ways, and all three audited clean:

- **Cross-module import.** Owner accounting's validator imports canonical JSON, fingerprinting, and concurrency checks from finance's commands module. Shared plumbing across a module boundary already works in this codebase.
- **Validator imports writer helpers.** The vendors child validator imports the writer's own child-construction helpers (`_new_child`, `_update_child`, `_new_reputation_link`, `_update_reputation`), so child semantics cannot drift by construction.
- **Derived effectiveness.** Maintenance's command runner derives `effective` from whether the command scope recorded any audit at all, and its validator replays that same fact. There is no expectation table, so there is nothing to drift.

The design below generalises these three precedents rather than inventing a new framework.

## 3. Goals and non-goals

Goals:

- Each fact about a command's audit footprint is declared exactly once and consumed by both the writer and the validator.
- A new module gets receipts, idempotency, and retained-history validation nearly free.
- Existing domain proofs (state reconstruction from payloads) stay where they are.
- Migration is incremental and provable at each step with the existing test suites plus the December 8 round-trip tests.

Non-goals:

- Unifying domain semantics. No-op legality, snapshot shapes, and reconstruction rules genuinely differ per module and stay module-owned.
- Rewriting the modules that already share well (maintenance's derived effectiveness, vendors' imported helpers). They adopt the shared envelope only where it is a clear win.
- Any change to receipt formats on disk. Retained history written by older code must keep validating; see section 6.

## 4. Design

### 4.1 The command spec

Each module declares, per command action, a single spec record. Indicative shape (final field names to be settled in the pilot):

- `action`: the command action name as stored in receipts (for example `record_expense`, `carry_over_deposit`, `archive_link`), with optional variant selection by a receipt discriminator (such as a payload/result branch field or schema version) when a single action has distinct audit footprints across branches.
- `scope_kind` and `target_kind`: how the command's target is identified.
- `event_rules`: a declared set of expected and permitted correlated `(entity_type, action)` rules with cardinality bounds (`1`, `1+`, `0+`, `0..1`) and optional predicates. This generalizes single-event commands, branch-variant commands (such as `replace_ownerships` direct vs `reschedule` vs `cancel`), batch commands (`auto_assess_late_fees`, `synchronize_expectations`, `ensure_rent_schedule` emitting `0+` events), and multi-aggregate commands (`carry_over_deposit` emitting correlated events across transfer, source account, and destination account/receipt).
- `noop_policy` and `noop_events`: `noop_policy` is one of `never` (a no-change success is a writer error), `allowed` (an ineffective receipt is legal), or `derived` (effectiveness is computed from recorded audits, maintenance-style). When `noop_policy` is `allowed`, `noop_events` declares whether ineffective receipts emit `none` (zero business events, as in tenants, vendors, and finance) or `unchanged_primary_snapshot` (one business event with `after == before`, preserving retained `owner_accounting` history).
- `successor_predicate`: optional per-action predicate (or delegation to `proof`) checking domain lifecycle legality against the prior state (for example `previous["status"] == "pending"` in `owner_accounting`).
- `proof`: an optional reference to the module's domain proof function for result reconstruction (section 4.4).

The invariant that makes the design work: **the writer's command runner consumes the spec too.** A spec that only the validator reads is just a third copy of the fact. The runner uses the spec to know which event rules to satisfy, what the marker event contains, and whether a no-change completion is legal; the validator uses the same spec to know what to expect.

### 4.2 Shared envelope

One implementation, housed in the platform-level package `app/platform/command_history/` (consolidating or folding in the existing `app/platform/command_validation.py` helpers — `canonical_uuid`, `canonical_utc`, `receipt_payload`, `profile_timestamps`, `validate_receipt_schema` — rather than splitting shared validation across two platform modules):

- Canonical JSON encoding and fingerprinting.
- Idempotency: key canonicalisation, replay detection, changed-payload conflict.
- Revision arithmetic: result revision equals expected revision plus effectiveness; chain continuity checks.
- The marker/operation event: one event per receipt, exact snapshot shape, written by the runner and checked by the validator.
- Receipt writing and reading against a minimal storage protocol, so modules keep their own tables where they already have them. The storage protocol must guarantee deterministic ordering when multiple no-op receipts share the same `result_revision` (either a monotonic `sequence` column as in finance, or `(result_revision, effective DESC, created_at, id)` as in `owner_accounting` so the effective command creating revision `N` precedes no-ops at revision `N`).

### 4.3 Generic chain validator

One validator driven by a module's spec table:

- Derives its `audit_events` SQL `WHERE entity_type IN (...)` query filter directly from the union of entity types declared across the module's spec table (plus any declared legacy entity types), so modules never maintain a separate hand-written entity-type list that can drift.
- Loads receipts in deterministic revision order per aggregate (per section 4.2) and checks generic chain continuity (first command is the create, each expected revision matches the previous result). Domain lifecycle checks on prior state (such as `previous["status"] == "pending"`) are evaluated via the spec's `successor_predicate` or module-owned `proof` hook rather than hardcoded into the generic chain walker.
- For each receipt (selecting the matching variant when a discriminator is declared), checks the correlated audit group against the spec: `event_rules` cardinality bounds when effective, and `noop_events` (`none` vs `unchanged_primary_snapshot`) when ineffective and `noop_policy` allows it.
- Checks snapshot chaining: each event's before equals the previous after; the final after equals current state.
- Rejects orphan audits: any business audit in the spec-derived entity types whose correlation is not a known receipt.

This replaces the four near-copy chain walkers in leases, tenants, owner concerns, and owner accounting, and the expectation tables in finance and files.

### 4.4 Domain proofs stay module-owned

The validators do more than chain-checking: they reconstruct expected state from request payloads and compare it against the recorded result. Deposit settlement children copied from a source settlement, prepaid receipt handoffs into rent receipts and tasks, maintenance's reporter-correction evidence, files' link reconstruction — these are domain semantics, not plumbing.

Finance's consumer dispatch already has the right shape: a shared ledger with per-scope proof functions plugged in (`validate_consumer_result` dispatching to expense, deposit, late-fee, and prepaid proofs). The design adopts that shape generally: the generic validator handles the chain, and calls the spec's `proof` hook for action-specific reconstruction. A proof hook receives the receipt, the recorded response, and the correlated events, and raises on mismatch — exactly the signature the consumer proofs use today.

### 4.5 Derived effectiveness where feasible

Maintenance's approach is the strongest anti-drift mechanism found in the audit: effectiveness is not declared, it is observed (did the command scope record any business audit). New modules should default to `derived`. Table-driven modules may keep declared effectiveness during migration, but the runner must compute it the same way the validator checks it — from the spec's primary event presence — so the two cannot disagree silently.

## 5. Module inventory and migration order

Current state per module, from the December 8 audit:

- **Finance core**: table-driven expectation lists in the history validator; the defect site. Migrates last among the table-driven group, after the pattern is proven, because it is the largest.
- **Finance consumer scopes** (expenses, deposits, prepaid, late fees): already in shared-ledger plus proof-hook shape. Becomes the reference implementation for section 4.4; light migration.
- **Expense categories**: own validator with trigger checks plus chain checks. Chain part migrates; trigger checks stay.
- **Portfolio inventory**: expectation sets per command in the validator; the second defect site. Migrates with the table-driven group.
- **Leases**: snapshot-transition validator, branch-aware. Generic chain applies; branch rules become spec entries.
- **Tenants**: table-driven with whitelisted no-op receipts. Generic chain applies.
- **Vendors**: categories table-driven; children already share writer helpers. Categories migrate; children keep their helpers and adopt the envelope.
- **Maintenance**: derived effectiveness, no expectation table. Adopts the shared envelope only; validator already drift-proof in the relevant sense.
- **Owner concerns**: snapshot-transition validator with strong tamper tests. Generic chain applies.
- **Owner accounting**: already imports finance plumbing. Recommended pilot: smallest table-driven module, and its writer's action-to-verb map is a single literal table that converts directly into a spec.
- **Files**: two actions only (upload, archive_link) with exact reconstruction. Migrates late; its schema and trigger equality checks stay module-owned regardless.
- **Inspections, parties, tasks, communications, intake, AI governance, operator coverage/recovery**: verified in the audit to already have validation coverage in their tests. They are candidates for envelope adoption opportunistically, not part of the core migration.

Migration sequence:

1. Build the kit (`app/platform/command_history/`: spec, envelope consolidating `app/platform/command_validation.py`, generic chain validator, proof-hook interface). No module changes yet.
2. Pilot on owner accounting. Convert its action-to-verb map into a spec, run its writer off the spec, swap its validator for the generic chain plus its existing proofs. Gate: its full test suite plus the December 8 round-trip tests pass unchanged in behaviour.
3. Migrate the table-driven group one module at a time: vendors categories, tenants, leases, owner concerns, portfolio inventory, expense categories, finance core, files.
4. Maintenance and the already-covered modules adopt the envelope opportunistically; no forced validator swap.

## 6. Retained-history compatibility

Validators judge history written by older code, so the spec cannot be a moving target:

- Specs are keyed by the action names stored in receipts. Action names are part of the persisted format and do not get renamed casually.
- If a command's audit footprint legitimately changes, the spec gains a variant keyed by a discriminator already present in the receipt (action name, schema version, or a payload field), and the generic validator selects the variant per receipt. The inventory fix of December 8 is the model: one action, three branch variants, selected by the receipt's own branch field.
- Deleting a spec entry is only safe when no retained workspace can contain that action — in practice, never for shipped actions. Specs are append-only for shipped actions.

## 7. Risks and mitigations

- **Over-abstraction.** The validators encode domain semantics that look similar but differ in detail. Mitigation: the kit owns plumbing and chain shape only; anything that mentions a domain noun stays in a proof hook. If a module needs a second special case in the generic validator, that is a signal to stop and keep that part module-owned.
- **Spec as third copy.** If any writer path bypasses the runner, the spec becomes another list that can drift. Mitigation: the pilot must route all of the pilot module's writes through the spec-consuming runner, and the generic validator's orphan check makes bypasses visible (audits with unknown correlations fail validation).
- **Migration during rollout.** The hosted fleet is mid-rollout and the December 8 hardening code is not yet deployed. Mitigation: ship the hardening first; this refactor is its own change with its own rollout, never mixed into a release that also changes behaviour.
- **Test blindness.** The original defects hid because functional tests did not run validation. Mitigation: the round-trip tests from the audit are the migration gate per module, and new modules get a round-trip test as part of adopting the kit.

## 8. Alternatives considered

- **Status quo plus round-trip tests.** The audit's tests catch drift after the fact, and they are cheap. Rejected as the whole answer because drift remains possible wherever a new branch is added without a matching test; the tests stay regardless, as the migration gate.
- **Code generation of validators from writer code.** Stronger than a spec in theory, but the writers are hand-branched service code, not declarative; generation would need the same spec as input. The spec is the generation source if this is ever revisited.
- **Full framework rewrite of all modules at once.** Rejected: the fleet is live, the modules differ where it matters, and a big-bang rewrite discards the three working precedents the codebase already has.

## 9. Decisions (resolved December 8, 2026)

David directed that the draft's recommendations be adopted as the decisions:

- **Kit home: a new platform package**, `app/platform/command_history/`. Modules importing shared command plumbing from finance reads as a dependency in the wrong direction for non-finance domains; the pilot (owner accounting) will prove the platform home by switching its validator's imports from finance's commands module to the kit, and consolidating `app/platform/command_validation.py` so shared receipt checks live in one place.
- **Hosted recovery and coverage validators stay platform-owned** and do not join the spec system. They validate different facts (backup state, coverage targets) and were not part of the drift problem. Revisit only if the pilot surfaces a concrete reason.
- **Spec representation: Python dataclasses in code** — type-checked and refactor-friendly, matching how the modules declare everything else today. No data files.

Target pilot notes (not yet implemented):

- The kit's envelope functions should raise a kit-owned `CommandIdentityError` (a `ValueError`) for malformed identities and concurrency inputs. Module validators already translate `ValueError` into their schema errors, so validation behaviour remains unchanged. Writer call sites that depend on a domain error type at the API boundary (finance's `FinanceValidationError` from `validate_command_concurrency`) can keep their existing import until their own migration, when the error mapping can be handled deliberately per module. The drift-critical surface — the audit spec — moves first in the pilot.
- Owner accounting's spec should mark all four actions with `noop_policy="allowed"` and `noop_events="unchanged_primary_snapshot"`, because its writer unconditionally writes an `owner_rent_report` audit event (with `after == before` when `effective == 0`) and its validator requires `len(report_events) == 1` for every retained receipt. The spec records the retained behaviour as it is, preserving Section 6 compatibility.
