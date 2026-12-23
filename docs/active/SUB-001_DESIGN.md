# SUB-001 — Policy authority and Pilot adoption

In progress · Slices 1–2 complete (2026-12-22); Slice 3 planned · depends on H04–H07 and STORAGE-001. [Subscription contract and acceptance matrix](../hosting/design/mvp/workspace-subscriptions.md) · [Backlog](../FEATURE_BACKLOG.md#workspace-subscriptions) · [Hosted implementation contracts](../hosting/design/mvp/implementation-contracts.md)

## 1. Establish the contract — Done (2026-12-22)

Replace the Free-only catalog constraint and storage-specific name in the Admin baseline. Keep immutable policy identity and a unique plan/version pair. Seed reviewed definitions idempotently. Reject conflicting reseeds, invalid unlimited combinations, invalid dates and duplicated assignments. Prices stay outside enforcement. Keep test commercial policies disabled in production. Store the desired assignment, operation key, binding, expected revision, effective snapshot and receipt separately from provider accounting.

Extend the access baseline, typed provision and apply_policy messages, status responses and retained validators together. Treat omitted max_units differently from explicit null. Provision fresh Pilot workspaces directly with unlimited Pilot v1 (`plan_code = pilot`, `policy_version = 1`, explicit `max_units = null`). Require the current contract throughout provisioning. Do not implement runtime DDL. Update the store dictionaries and shared validator registry during implementation. Validate cross-store assignment consistency in hosted checks, with explicit skips for unavailable stores. Business workspace audit must stay usable standalone.

**Slice 1 checkpoint (2026-12-22):** Generalized `storage_policies` to `workspace_policies` and added `workspace_subscriptions` plus `operations.kind = 'apply_policy'` in `application/database/admin-migrations/versions/admin_0001_initial.py`; extended `access_meta` in `application/database/hosted-access-migrations/versions/access_0001_initial.py` (`plan_code`, `policy_version`, `max_units`, `storage_mode`, `subscription_lifecycle`, `subscription_effective_at`, `subscription_expires_at`, removing `unit_limited` as a storage mode); updated `policy_bootstrap.py` with idempotent Pilot v1 and test-only commercial catalog seeding and production test-policy gating (removing legacy Free transition helpers and Free aliases); updated `source_contracts.py` (`AdmittedWorkspacePolicy`, `ApplyPolicy`, `AppliedPolicySnapshot`, `SourceResult`, `SourceObservation`) and outer provisioning contracts (`Assignment`, `ProvisioningIntent`) so explicit subscription terms are required end-to-end and omitted `max_units` fails validation distinctly from explicit `None`; wired `source_lifecycle.py`, `claim_grant.py`, `local_claim.py`, `free_sizing_actor.py`, `usage_accounting.py`, `operator_settings.py`, `admin_control.py`, `reviewed_admission.py`, `provisioning_admission.py`, `provision_worker.py`, `manual_provision.py`, `assignment_workspace.py`, `schema_validation.py`, and `workspace_audit.py` (standalone business audit preserved plus optional read-only hosted cross-store assignment consistency checks requiring `workspace_subscriptions` for provisioned operators and emitting explicit skips only for unavailable stores); updated `docs/database/` dictionaries (`overview.md`, `schema-resources.md`, `admin-registry.md`, `admin-operations.md`, `operator-access.md`).

## 2. Deliver and verify — Done (2026-12-22)

Add a durable Admin dispatch path to the existing Hosted Access operation. Bind the payload to current identity, resource generation and access epoch. Keep assignment revision monotonic independently of catalog version. Use a shared crash-released workspace guard for policy changes and expose it to SUB-003. Reject unavailable guard support. Test multiprocess ordering before enabling finite assignments.

Provision before granting business access. Show effective policy and pending, confirmed, rejected or checking status in Admin detail. Support original-receipt lookup after response loss. Resolve repeated operation IDs before revision comparisons, reject changed payloads and never replace a newer revision. Defer during maintenance. Do not change session generation for policy-only operations. Give standalone composition a dedicated unlimited implementation, never a fallback from failed hosted validation.

**Slice 2 checkpoint (2026-12-22)**

Manual and automatic provisioning confirm the initial Pilot assignment at revision 1 in the Ready transaction. Admin detail shows the confirmed snapshot alongside the desired assignment and delivery status. The shared identity service scans unfinished Pilot operations on startup and periodically during normal operation. It checks original receipts before retrying uncertain deliveries. Recovery mode does not start this worker. Finite production plans remain disabled.

Hosted Access checks the requested binding, resource generation, access epoch and revision under the shared workspace guard. Maintenance defers delivery. A policy update leaves sessions unchanged. Admin confirms only matching operation receipts and complete policy snapshots. Conditional updates protect newer assignments and terminal results from stale workers.

Standalone uses `StandaloneUnlimitedPolicy`. Managed Operator composition exposes the shared guard for SUB-003 and reads current entitlements through `hosted_access/infrastructure/entitlement_policy.py`. Missing or invalid hosted data fails closed. The retired hosted entry point still refuses startup.

See the [Slice 2 review response](../pending_code_review_comments/SUB-001_a0eed64c_REVIEW_RESPONSE.txt) for implementation references and focused validation.

## 3. Verify fresh Pilot provisioning

The next deployment starts from a fully reset greenfield host. Initialize the current Admin and Access schemas, seed Pilot v1 idempotently and provision each workspace directly. Verify that Admin and Access agree on the assignment and that SUB-002 can collect initial observations. Remove the Free transition helper, transition-only tests and compatibility aliases after updating callers to the current Pilot names. Cover fresh provisioning and retries without legacy fixtures.

This reset applies only to the disposable greenfield host. Begin migration planning after AI triage delivery and before supporting existing pilot-user data. Preserve live data during future upgrades.

Test startup with missing fields, stale or mismatched assignments, interruption between local commit and Admin acknowledgment, disable/rebind races, reboot, older Admin recovery and safe rollback to a compatible release. Require restored proof plus unchanged access on two devices. Run SMOKE-01 through SMOKE-05 immediately after each hosted deployment and halt on failure under the canary policy.
