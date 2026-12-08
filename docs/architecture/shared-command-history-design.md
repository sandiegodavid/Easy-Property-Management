# Shared Command-History Design

Status: draft, December 8, 2026. Open questions resolved by David's direction on December 8, 2026 (section 9 records the decisions); implementation started the same day with the kit and the owner-accounting pilot. This document proposes a common pattern and shared code for command receipts, audit expectations, and retained-history validation across the server modules. It grows out of the December 8, 2026 hardening audit; the reasoning is preserved alongside the conclusions so a future reader can see why each decision was taken.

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

- `action`: the command action name as stored in receipts (for example `record_expense`, `carry_over_deposit`, `archive_link`).
- `scope_kind` and `target_kind`: how the command's target is identified.
- `primary_event`: the (entity_type, action) pair the command emits when effective.
- `child_events`: additional permitted correlated events, each with its own (entity_type, action) and a predicate or cardinality rule where the set is data-dependent (deposit settlement children are the known case).
- `noop_policy`: one of `never` (a no-change success is a writer error), `allowed` (an ineffective receipt with zero business events is legal), or `derived` (effectiveness is computed from recorded audits, maintenance-style).
- `proof`: an optional reference to the module's domain proof function for result reconstruction (section 4.4).

The invariant that makes the design work: **the writer's command runner consumes the spec too.** A spec that only the validator reads is just a third copy of the fact. The runner uses the spec to know which primary event to record, what the marker event contains, and whether a no-change completion is legal; the validator uses the same spec to know what to expect.

### 4.2 Shared envelope

One implementation, housed in a platform-level commands module (the natural home is beside finance's existing commands module, which owner accounting already imports):

- Canonical JSON encoding and fingerprinting.
- Idempotency: key canonicalisation, replay detection, changed-payload conflict.
- Revision arithmetic: result revision equals expected revision plus effectiveness; chain continuity checks.
- The marker/operation event: one event per receipt, exact snapshot shape, written by the runner and checked by the validator.
- Receipt writing and reading against a minimal storage protocol, so modules keep their own tables where they already have them.

### 4.3 Generic chain validator

One validator driven by a module's spec table:

- Loads receipts in revision order per aggregate and checks chain continuity (first command is the create, each expected revision matches the previous result, prior state is in a status that permits a successor).
- For each receipt, checks the correlated audit group against the spec: exactly the primary event when effective, no business events when ineffective and the no-op policy allows it, child events within the declared set.
- Checks snapshot chaining: each event's before equals the previous after; the final after equals current state.
- Rejects orphan audits: any business audit in the module's entity types whose correlation is not a known receipt.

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

1. Build the kit (spec, envelope, generic chain validator, proof-hook interface) beside the existing finance commands module. No module changes yet.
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

- **Kit home: a new platform package**, `app/platform/command_history/`. Modules importing shared command plumbing from finance reads as a dependency in the wrong direction for non-finance domains; the pilot (owner accounting) proves the platform home by switching its validator's imports from finance's commands module to the kit.
- **Hosted recovery and coverage validators stay platform-owned** and do not join the spec system. They validate different facts (backup state, coverage targets) and were not part of the drift problem. Revisit only if the pilot surfaces a concrete reason.
- **Spec representation: Python dataclasses in code** — type-checked and refactor-friendly, matching how the modules declare everything else today. No data files.

Implementation notes from the pilot:

- The kit's envelope functions raise a kit-owned `CommandIdentityError` (a ValueError) for malformed identities and concurrency inputs. Module validators already translate ValueError into their schema errors, so validation behaviour is unchanged. Writer call sites that depend on a domain error type at the API boundary (finance's `FinanceValidationError` from `validate_command_concurrency`) keep their existing import until their own migration, when the error mapping can be handled deliberately per module. The drift-critical surface — the audit spec — is what the pilot moves first.
- Owner accounting's spec marks all four actions with the allowed no-op policy, because its writer derives effectiveness from a persisted-state comparison for every action and its validator already accepts an ineffective receipt for any action when the after-state equals the before-state. The spec records the behaviour as it is, not as it might ideally be.
