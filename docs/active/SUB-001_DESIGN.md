# SUB-001 — Policy authority and Pilot adoption

Slices 1–3 implemented and verified locally (2026-12-22) · hosted qualification pending · depends on H04–H07 and STORAGE-001. [Subscription contract and acceptance matrix](../hosting/design/mvp/workspace-subscriptions.md) · [Backlog](../FEATURE_BACKLOG.md#workspace-subscriptions) · [Hosted implementation contracts](../hosting/design/mvp/implementation-contracts.md)

## 1. Establish the contract — Done (2026-12-22)

Replace the Free-only catalog constraint and storage-specific name in the Admin baseline. Keep immutable policy identity and a unique plan/version pair. Seed reviewed definitions idempotently. Reject conflicting reseeds, invalid unlimited combinations, invalid dates and duplicated assignments. Prices stay outside enforcement. Keep test commercial policies disabled in production. Store the desired assignment, operation key, binding, expected revision, effective snapshot and receipt separately from provider accounting.

Extend the access baseline, typed provision and apply_policy messages, status responses and retained validators together. Treat omitted max_units differently from explicit null. Provision fresh Pilot workspaces directly with unlimited Pilot v1 (`plan_code = pilot`, `policy_version = 1`, explicit `max_units = null`). Require the current contract throughout provisioning. Do not implement runtime DDL. Update the store dictionaries and shared validator registry during implementation. Validate cross-store assignment consistency in hosted checks, with explicit skips for unavailable stores. Business workspace audit must stay usable standalone.

**Slice 1 checkpoint (2026-12-22):** Generalized `storage_policies` to `workspace_policies` and added `workspace_subscriptions` plus `operations.kind = 'apply_policy'` in `application/database/admin-migrations/versions/admin_0001_initial.py`; extended `access_meta` in `application/database/hosted-access-migrations/versions/access_0001_initial.py` (`plan_code`, `policy_version`, `max_units`, `storage_mode`, `subscription_lifecycle`, `subscription_effective_at`, `subscription_expires_at`, removing `unit_limited` as a storage mode); updated `policy_bootstrap.py` with idempotent Pilot v1 and test-only commercial catalog seeding and production test-policy gating (removing legacy Free transition helpers and Free aliases); updated `source_contracts.py` (`AdmittedWorkspacePolicy`, `ApplyPolicy`, `AppliedPolicySnapshot`, `SourceResult`, `SourceObservation`) and outer provisioning contracts (`Assignment`, `ProvisioningIntent`) so explicit subscription terms are required end-to-end and omitted `max_units` fails validation distinctly from explicit `None`; wired `source_lifecycle.py`, `claim_grant.py`, `local_claim.py`, `free_sizing_actor.py`, `usage_accounting.py`, `operator_settings.py`, `admin_control.py`, `reviewed_admission.py`, `provisioning_admission.py`, `provision_worker.py`, `manual_provision.py`, `assignment_workspace.py`, `schema_validation.py`, and `workspace_audit.py` (standalone business audit preserved plus optional read-only hosted cross-store assignment consistency checks requiring `workspace_subscriptions` for provisioned operators and emitting explicit skips only for unavailable stores); updated `docs/database/` dictionaries (`overview.md`, `schema-resources.md`, `admin-registry.md`, `admin-operations.md`, `operator-access.md`).

## 2. Deliver and verify — Done (2026-12-22)

Add a durable Admin dispatch path to the existing Hosted Access operation. Bind the payload to current identity, resource generation and access epoch. Keep assignment revision monotonic independently of catalog version. Use a shared crash-released workspace guard for policy changes and expose it to SUB-003. Reject unavailable guard support. Test multiprocess ordering before enabling finite assignments.

Provision before granting business access. Show effective policy and pending, confirmed, rejected or checking status in Admin detail. Support original-receipt lookup after response loss. Resolve repeated operation IDs before revision comparisons, reject changed payloads and never replace a newer revision. Defer during maintenance. Do not change session generation for policy-only operations. Give standalone composition a dedicated unlimited implementation, never a fallback from failed hosted validation.

**Slice 2 checkpoint (2026-12-22)**

Manual and automatic provisioning confirm the initial Pilot assignment at revision 1 in the Ready transaction. The 2026-12-22 follow-up requires both a confirmed effective revision and a ready-for-claim or active Operator before admitting a new policy change. Existing operations still replay first. The provisioning and handoff regression checks passed. Admin detail shows the confirmed snapshot alongside the desired assignment and delivery status. The shared identity service scans unfinished Pilot operations on startup and periodically during normal operation. It checks original receipts before retrying uncertain deliveries. Recovery mode does not start this worker. Finite production plans remain disabled.

Hosted Access checks the requested binding, resource generation, access epoch and revision under the shared workspace guard. Maintenance defers delivery. A policy update leaves sessions unchanged. Admin confirms only matching operation receipts and complete policy snapshots. Conditional updates protect newer assignments and terminal results from stale workers.

Standalone uses `StandaloneUnlimitedPolicy`. Managed Operator composition exposes the shared guard for SUB-003 and reads current entitlements through `hosted_access/infrastructure/entitlement_policy.py`. Missing or invalid hosted data fails closed. The retired hosted entry point still refuses startup.

See the [Slice 2 review response](../pending_code_review_comments/SUB-001_a0eed64c_REVIEW_RESPONSE.txt) for implementation references and focused validation.

## 3. Verify fresh Pilot provisioning — Local checks passed (2026-12-22)

The next deployment starts from a fully reset greenfield host. Initialize the current Admin and Access schemas, seed Pilot v1 idempotently and provision each workspace directly. Verify that Admin and Access agree on the assignment and that SUB-002 can collect initial observations. Remove the Free transition helper, transition-only tests and compatibility aliases after updating callers to the current Pilot names. Cover fresh provisioning and retries without legacy fixtures.

This reset applies only to the disposable greenfield host. Begin migration planning after AI triage delivery and before supporting existing pilot-user data. Preserve live data during future upgrades.

Test startup with missing fields, stale or mismatched assignments, interruption between local commit and Admin acknowledgment, disable/rebind races, reboot, older Admin recovery and safe rollback to a compatible release. Require restored proof plus unchanged access on two devices. Run SMOKE-01 through SMOKE-05 immediately after each hosted deployment and halt on failure under the canary policy.

### Slice 3 checkpoint (2026-12-22)

[Review follow-up](../pending_code_review_comments/SUB-001_45d1edc8_REVIEW_RESPONSE.txt) closed the original findings and re-review item 1a. After disable or rebind, private inspection can reconcile a lost acknowledgment against the current workspace without reopening access or repeating the write. Provisioned stores must retain the original initialization receipt even after later policy changes. Local Docker creates matching evidence at bootstrap. When the original receipt is absent, a newer access epoch and matching prior confirmed assignment allow rejection of the undelivered change. This frees the workspace for a current correction. Missing or conflicting proof keeps delivery unresolved. The re-review passed 38 focused tests. The original 138 focused tests passed, including metadata-only restore rejection and Unix relay checks.

Manual provisioning and local Docker startup now initialize the business workspace with the assigned UUID. The previous manual path generated an unrelated ID, which the restored snapshot audit caught. Local fixture startup rechecks the pinned Pilot assignment on retained volumes. The Free transition helper was already absent. The remaining internal quota aliases and Free v1 bootstrap test names were removed. The public Settings contract remains unchanged until SUB-002.

Protected source inspection returns the applied terms and latest policy operation ID. The worker checks the binding, generation, epoch and previously confirmed receipt and terms before delivery. When an older Admin snapshot already contains the exact pending operation committed at the source, the worker reconciles its original receipt. A different source assignment leaves the change checking without issuing a write. Restore the matching Admin evidence and reconcile before resuming delivery.

Retained validation checks the latest policy receipt against Access and requires an effective assignment for ready and active Operators. The optional hosted workspace audit compares deployment, workspace, epoch, policy and receipt across snapshots. It reports unresolved delivery as requiring reconciliation. Standalone business validation and the database schemas are unchanged.

| Focused validation | Local result |
| --- | --- |
| Fresh empty and synthetic workspaces, catalog retry, manual and automatic provisioning | Passed. Reopening the stores preserved IDs, Pilot v1, explicit unlimited units and initial usage with a measurement time. Unit counting and reporting remain in SUB-002. |
| Interrupted delivery, rollback, stale assignments, missing column, changed binding and receipt mismatch | Passed. Invalid stores and unrelated receipts were refused. |
| Admin, Access and business SQLite backups | Passed at initial revision 1 and after correction to revision 2. Older Admin replay recovered matching proof and held conflicting changes. |
| Two authenticated devices, disable and rebind | Passed. Two independent test sessions retained their IDs after a policy update and reopening a restored Access snapshot. Commands prepared before disable or rebind were denied. |
| Compatible rollback and restart | Passed local manifest compatibility and store reopen tests. An incompatible source contract was rejected. No host reboot or image rollback was performed. |

**132 focused tests passed.** The provisioning, catalog, subscription, compatibility, identity persistence, usage and audit group passed 107 tests. Handoff and two-device business access passed 25 with local Unix sockets. Ruff check and format check passed on all 19 changed Python files. Module complexity and whitespace checks passed. No operator manual changes were needed.

**Next hosted qualification.** Use only the designated disposable greenfield host. Record the exact release and schema pins, verify fresh off-host recovery points before container restarts and confirm the rollback release accepts the current contracts. Run SMOKE-01 through SMOKE-05 immediately after every deployment, including rollback, and halt on failure. Verify real reboot, backup restoration, compatible image rollback and two-device access before closing hosted qualification. No host, live assignment or mail settings changed during this slice.
