# SUB-001 — Policy authority and Pilot adoption

Planned · depends on H04–H07 and STORAGE-001. [Subscription contract and acceptance matrix](../hosting/design/mvp/workspace-subscriptions.md) · [Backlog](../FEATURE_BACKLOG.md#workspace-subscriptions) · [Hosted implementation contracts](../hosting/design/mvp/implementation-contracts.md)

## 1. Establish the contract

Replace the Free-only catalog constraint and storage-specific name in the Admin baseline. Keep immutable policy identity and a unique plan/version pair. Seed reviewed definitions idempotently. Reject conflicting reseeds, invalid unlimited combinations, invalid dates and duplicated assignments. Prices stay outside enforcement. Keep test commercial policies disabled in production. Store the desired assignment, operation key, binding, expected revision, effective snapshot and receipt separately from provider accounting.

Extend the access baseline, typed provision and apply_policy messages, status responses and retained validators together. Treat omitted max_units differently from explicit null. Bind legacy free assignments to the unlimited Pilot policy only through a verified transition. Do not implement runtime DDL. Update the store dictionaries and shared validator registry during implementation. Validate cross-store assignment consistency in hosted checks, with explicit skips for unavailable stores. Business workspace audit must stay usable standalone.

## 2. Deliver and verify

Add a durable Admin dispatch path to the existing Hosted Access operation. Bind the payload to current identity, resource generation and access epoch. Keep assignment revision monotonic independently of catalog version. Use a shared crash-released workspace guard for policy changes and expose it to SUB-003. Reject unavailable guard support. Test multiprocess ordering before enabling finite assignments.

Provision before granting business access. Show effective policy and pending, confirmed, rejected or checking status in Admin detail. Support original-receipt lookup after response loss. Resolve repeated operation IDs before revision comparisons, reject changed payloads and never replace a newer revision. Defer during maintenance. Do not change session generation for policy-only operations. Give standalone composition a dedicated unlimited implementation, never a fallback from failed hosted validation.

## 3. Adopt current workspaces

Inventory existing bindings, revisions, active jobs and release compatibility. Rehearse on a consistent restored copy. Verify fresh off-host Operator and Admin protection before changes. Preserve workspace IDs, customer records and authentication bindings. Apply the current approved schema transition under maintenance and confirm each unlimited entitlement. Block rollout if no qualified transition exists. Never reset or reprovision live data. SUB-002 then backfills observations.

Test startup with missing fields, stale or mismatched assignments, interruption between local commit and Admin acknowledgment, disable/rebind races, reboot, older Admin recovery and safe rollback to a compatible release. Require restored proof plus unchanged access on two devices. Run SMOKE-01 through SMOKE-05 immediately after each hosted deployment and halt on failure under the canary policy.
