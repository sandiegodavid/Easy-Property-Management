# SUB-003 — Transactional capacity and recovery

Planned · depends on SUB-002. [Subscription contract and acceptance matrix](../hosting/design/mvp/workspace-subscriptions.md) · [Backlog](../FEATURE_BACKLOG.md#workspace-subscriptions) · [Hosted implementation contracts](../hosting/design/mvp/implementation-contracts.md)

## 1. Centralize evaluation

Define one typed decision for current usage, limit, resulting count, excess and rejection reason. Keep authentication, domain validation and subscription-access checks separate. Preview with the same counting rules as commit. Confirmed capacity conflicts use HTTP 409 with a stable unit_limit_exceeded reason and safe current/required/available values. Distinguish unavailable policy and unknown submission. Avoid definitive rejection when commit status is unknown.

## 2. Guard all writers

Inventory property and Space create, activation, property reactivation, replacement, archive, seed and import paths. Restrict hosted seeds to authorized commands. Require future bulk and approved assistant paths to enter the same boundary. Lock order is maintenance coordination, shared workspace guard, then business write transaction. Avoid recursive acquisition. Read effective access under guard, verify replay, count and stage changes, assert final count before commit. Roll back the complete command on failure. Hold the guard through policy count validation and access commit too. Unrelated existing-unit writes need no counting query.

## 3. Preserve work

Add contextual capacity preview, at-limit explanation, draft return and affected reactivation controls. Keep draft editing and discard available. Show confirmed cross-device conflicts without sending users to unknown-result recovery. Gate View plans on commercial availability. Verify original receipts remain recoverable. Follow parent overage timers and keep ordinary work available. Restore under the existing recovery fence, reconcile access independently and publish a fresh measurement.

## 4. Qualify before enablement

Use separate connections and processes to race last-slot creation and downgrade. Inject policy outage, transaction rollback, interrupted delivery, older restored grants, restart and replay after downgrade. Test real plan edges and synthetic limits, unbounded Pilot, net-neutral edits, restore overage and no extra query on unrelated commands. Verify negative UI paths preserve all data. Keep commercial enforcement fixtures isolated until B. Prove existing Pilot workflows remain unrestricted.
