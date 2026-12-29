# Admin Portal Operator Release Visibility Design

- **Status:** Design & Slices 1–2 Approved; Slice 3 Implemented (pending Slice 3 review) (2026-12-29)
- **Branch:** `feat/admin-operator-release-visibility`
- **Scope:** Hosted Admin API (`hosted_admin`), Host Reconciler (`host_agent` / `epm-ctl`), and Admin Web UI (`apps/web/src/admin/`). Standalone local/demo mode and Operator app UI are unaffected.
- **Owning & Related Documents:**
  - [Hosted Live Architecture](../hosting/ARCHITECTURE.md)
  - [`epm-ctl` Declarative Host Release & Configuration Reconciler Design](EPM_CTL_DECLARATIVE_HOST_RECONCILER_DESIGN.md)
  - [`epm-ctl` Operations & Cutover Runbook](../hosting/operations/epm-ctl-runbook.md)
  - [Database Schema Overview](../database/overview.md)

---

## 1. Audit Findings (Primary Codebase Evidence)

An end-to-end audit across `admin.sqlite` DDL, `hosted_admin`, `host_agent` (`epm-ctl`), and `apps/web/src/admin/` confirmed three concrete gaps that make it difficult to tell which release each hosted operator is running from the Admin portal:

| # | Area | Observed Code Evidence | Impact |
| --- | --- | --- | --- |
| **F1** | **Admin API omits human-readable release metadata and observed release state** | `component_deployments` ([`admin_0001_initial.py:249-294`](../../application/database/admin-migrations/versions/admin_0001_initial.py#L249-L294)) already stores both `desired_release_id` and `observed_release_id` (both FK to `qualified_releases.release_id`), `state`, and `observed_at`, while `qualified_releases` stores `artifact_ref` (e.g. `epm-h07-operator:h07-20261229-r5`) and `artifact_digest`. However, `_list_operators_with_revisions()` (called by `list_operators()`, [`admin_control.py:1778,1828`](../../application/apps/server/app/modules/hosted_admin/infrastructure/admin_control.py#L1828)) and `detail_operator_with_revision()` (called by `detail_operator()`, [`admin_control.py:1922,1948`](../../application/apps/server/app/modules/hosted_admin/infrastructure/admin_control.py#L1948)) select only `cd.desired_release_id` without joining `qualified_releases`, and `OperatorSummary` ([`ui_contracts.py:72`](../../application/apps/server/app/modules/hosted_admin/application/ui_contracts.py#L72)) exposes only `release_id: CanonicalId`. | Callers receive only a raw UUID (`desired_release_id`), with no `artifact_ref`, no `artifact_digest`, no `observed_release_id`, no `observed_at`, and no `deployment_state`. |
| **F2** | **`epm-ctl` does not update `component_deployments` when rolling or rolling back an Operator container** | `HostReconciler._roll_operator_slug()` ([`reconciler.py:797-809`](../../application/apps/server/app/modules/host_agent/infrastructure/reconciler.py#L797-L809)) calls `roll_operator_container()` and waits for `/health/ready`, and `_activate_pointers_and_catalog()` ([`reconciler.py:811-843`](../../application/apps/server/app/modules/host_agent/infrastructure/reconciler.py#L811-L843)) registers the new operator image in `qualified_releases` via `register_qualified_release()` (discarding the returned `release_id`), but nothing updates `component_deployments` (`desired_release_id`, `observed_release_id`, `state`, `observation_ref`, `observed_at`, `revision`) for rolled or already-`in_sync` operators. | After an `epm-ctl apply` or `epm-ctl rollback`, `admin.sqlite` (and therefore the Admin portal) continues showing the *original provisioning release* instead of the release the operator container is actually running. |
| **F3** | **Admin UI shows only a raw UUID on the detail card and no release column in the Operators table** | The Operators list table ([`AdminWorkspace.tsx:1500-1595`](../../application/apps/web/src/admin/AdminWorkspace.tsx#L1500-L1595)) has no Release column. The Operator detail card ([`AdminWorkspace.tsx:832`](../../application/apps/web/src/admin/AdminWorkspace.tsx#L832)) renders only `<strong>Release:</strong> <code>{op.release_id}</code>`. | An admin cannot scan release versions across operators in the list view or read a human-readable tag/digest or deployment status on the detail card without SSH or `epm-ctl inspect`. |

---

## 2. Goals & Explicit Non-Goals

### Goals
1. **Zero SQLite schema changes:** Reuse existing `component_deployments` (`desired_release_id`, `observed_release_id`, `state`, `observation_ref`, `observed_at`, `revision`) and `qualified_releases` (`artifact_ref`, `artifact_digest`) columns in `admin.sqlite`.
2. **Backward-compatible API contract:** Preserve `OperatorSummary.release_id` (required by `POST /api/admin/operators/{id}/repair-runtime` and existing clients) while adding explicit desired/observed release fields and `deployment_state`.
3. **Accurate post-rollout, post-rollback, and catch-up tracking:** Update `component_deployments` atomically (with `PRAGMA foreign_keys = ON`, `qualified_releases.state = 'qualified'` validation, active-provisioning protection, `ck_applied` compliance, and `65532:65532` `0600` ownership preservation) whenever `epm-ctl apply` or `epm-ctl rollback` rolls an operator container or catches up an already-`in_sync` healthy operator.
4. **Clear, scannable Admin UI:** Surface the human-readable release tag (`artifact_ref`), short digest, and running-vs-target / deployment status in both the Operators table and Operator detail card without cluttering the layout.

### Explicit Non-Goals
- **No SQLite schema migrations** to `admin.sqlite` or any other hosted store.
- **No per-operator upgrade/rollback trigger in the Admin UI** (per-operator release scheduling remains H10; host rollouts remain owned by `epm-ctl`).
- **No live Docker daemon polling from the Admin container** (Admin stays isolated from `/run/docker.sock`; host-side `epm-ctl` writes verified rollout state into `admin.sqlite`).
- **No changes to `POST /api/admin/operators/{id}/repair-runtime` request shape** (`releaseId` continues to send `op.release_id`).

---

## 3. Ordered Implementation Slices

### Slice 1 — Admin Backend Release Read Model (`hosted_admin`)

- **Target Files:**
  - `application/apps/server/app/modules/hosted_admin/application/ui_contracts.py`
  - `application/apps/server/app/modules/hosted_admin/infrastructure/admin_control.py`
  - `application/apps/server/app/modules/hosted_admin/tests/test_admin_control.py`
- **Deliverables:**
  1. Add optional, additive fields to `OperatorSummary` in `ui_contracts.py` (importing `EpochMillis` from `app.platform.hosted_contracts.values`):
     - `release_artifact_ref: StrictStr | None = None`
     - `release_artifact_digest: StrictStr | None = None`
     - `observed_release_id: CanonicalId | None = None`
     - `observed_release_artifact_ref: StrictStr | None = None`
     - `observed_release_artifact_digest: StrictStr | None = None`
     - `release_observed_at: EpochMillis | None = None`
     - `deployment_state: Literal["pending", "applying", "applied", "needs_attention", "unknown"] | None = None`
  2. Update `_list_operators_with_revisions()` (called by `list_operators()`) and `detail_operator_with_revision()` (called by `detail_operator()`) SQL queries in `admin_control.py` to select `cd.observed_release_id`, `cd.observed_at AS deployment_observed_at`, `dqr.artifact_ref AS desired_release_artifact_ref`, `dqr.artifact_digest AS desired_release_artifact_digest`, `oqr.artifact_ref AS observed_release_artifact_ref`, `oqr.artifact_digest AS observed_release_artifact_digest` via two O(1) primary-key `LEFT JOIN main.qualified_releases` joins (`dqr` on `cd.desired_release_id`, `oqr` on `cd.observed_release_id`).
  3. Populate the new `OperatorSummary` fields in `_summary_from_row()`, preserving `release_id=row["desired_release_id"]`.
  4. Verify `npm run contracts:check` stays green and add focused tests in `test_admin_control.py` covering:
     - `applied` operator (`observed_release_id == desired_release_id`, both refs & digests populated, `release_observed_at` set, `deployment_state == "applied"`);
     - `pending` / `preparing` operator (`observed_release_id is None`, desired ref populated, observed fields `None`, `deployment_state == "pending"`);
     - mismatched desired vs. observed release (e.g. `applying` or `needs_attention` during an in-flight rollout).
- **Acceptance Criteria:**
  - `GET /api/admin/operators` and `GET /api/admin/operators/{id}` return desired + observed release `artifact_ref`, `artifact_digest`, `observed_release_id`, `release_observed_at`, and `deployment_state` in the same single SQL query (0 extra queries per operator).
  - Existing `release_id` field and `repair-runtime` contract remain unchanged.
  - Focused `hosted_admin` pytest suite, `ruff check`, `ruff format --check`, and `scripts/check_module_complexity.py` pass with 0 findings.

### Slice 2 — `epm-ctl` Sync of `component_deployments` on Operator Rollout, Rollback & Catch-Up (`host_agent`)

- **Target Files:**
  - `application/apps/server/app/modules/host_agent/infrastructure/reconciler_contracts.py`
  - `application/apps/server/app/modules/host_agent/infrastructure/reconciler_ops.py`
  - `application/apps/server/app/modules/host_agent/infrastructure/reconciler.py`
  - `application/apps/server/app/modules/host_agent/tests/test_reconciler.py`
- **Deliverables:**
  1. Add two methods to `HostOperations` protocol and `SystemHostOperations` in `reconciler_ops.py`:
     - **Read-only catalog drift inspection:** `find_operator_catalog_drift_slugs(admin_db, running_in_sync_slugs, target_digest) -> tuple[str, ...]`
       - Returns `()` if `admin_db` is absent, `target_digest` is empty/None, or `running_in_sync_slugs` is empty.
       - Opens `admin_db` read-only and returns sorted slugs from `running_in_sync_slugs` whose active operator row (`desired_access != 'retired' AND setup_state NOT IN ('retired', 'pending', 'preparing')` and no non-terminal `provisioning_jobs` row `state NOT IN ('succeeded', 'failed')`) has a `component_deployments` (`component = 'operator'`) row that is **not** `state = 'applied'` with both `desired_release_id` and `observed_release_id` pointing to a `qualified_releases` row matching `target_digest.removeprefix("sha256:")`.
     - **Transactional catalog update:** `record_operator_deployment_release(admin_db, slug, release_id, release_tag, image_digest) -> bool`
       - Returns `False` immediately if `not admin_db.is_file()` or `not release_id`.
       - Executes `PRAGMA foreign_keys = ON` **before** `BEGIN IMMEDIATE` (and runs `_restore_central_sqlite_ownership(admin_db)` in `finally` when `os.geteuid() == 0`).
       - Verifies `release_id` exists in `qualified_releases` with `component = 'operator' AND state = 'qualified'`; raises `HostOperationError` (after `ROLLBACK`) if absent or withdrawn.
       - Looks up the operator row by `workspace_slug` with `desired_access != 'retired' AND setup_state NOT IN ('retired', 'pending', 'preparing')` and no active `provisioning_jobs` row (`state NOT IN ('succeeded', 'failed')`); returns `False` if not eligible (missing, retired, or mid-provisioning — never stranding an in-flight provisioning job or prematurely passing readiness gates).
       - **Idempotency:** If `desired_release_id == release_id`, `observed_release_id == release_id`, and `state == 'applied'`, commits and returns `False` without bumping `revision`.
       - Normalizes `digest12 = image_digest.removeprefix("sha256:")[:12]` and sets `observation_ref = f"epm-ctl:{release_tag}:{digest12}"` (satisfying `ck_observation_ref`).
       - Updates `desired_release_id = :rel_id`, `observed_release_id = :rel_id`, `state = 'applied'`, `observation_ref = :obs_ref`, `observed_at = :now_ms`, `revision = revision + 1` (satisfying `ck_applied` and composite FK to `qualified_releases`), commits, and returns `True`.
  2. Extend `ReconcilePlan` in `reconciler_contracts.py` with `catalog_sync_slugs: tuple[str, ...] = ()` (strictly separate from `canary_slug` and `cohort_slugs`, so catalog-only catch-up does **not** trigger container restarts, operator backup gates, or `_preflight_smoke_state_if_needed()` refusals).
     - In `_compute_plan()` (`reconciler.py`), when `mode == "rollout"` and `release.operator_image is not None`, populate `catalog_sync_slugs` from `find_operator_catalog_drift_slugs()` across running `in_sync` operator containers. Include `bool(catalog_sync_slugs)` in `zero_changes` so `_handle_apply()` does not short-circuit when catalog drift exists, and becomes `zero_changes = True` once converged.
  3. Wire `HostReconciler` (`reconciler.py`):
     - Return `operator_release_id: str | None` from `_activate_pointers_and_catalog()` (captured from `register_qualified_release()`; if `None` because `admin_db` is absent or `operator_image is None`, skip catalog writes cleanly).
     - In `_roll_operator_slug()`: accept `operator_release_id: str | None` and `release_tag: str`, and call `record_operator_deployment_release()` **only after** `roll_operator_container()` succeeds and passes loopback `check_container_health_ready()` (never before or on failure).
     - Add `_sync_in_sync_operator_catalogs()` called in `_handle_apply()` (during `mode == "rollout"`, on `phase in ("canary", "all")` — or when `plan.catalog_sync_slugs` is non-empty and no container restarts are pending — skipping `mode == "redeploy-zero-op"`) and in `_handle_rollback()` (for any already-`in_sync` operator containers on the rollback target digest):
       - For each slug in `catalog_sync_slugs` (and when `operator_release_id` is not `None`), verify `check_container_health_ready(f"epm-op-{slug}")` first; only if healthy, call `record_operator_deployment_release()` and append `f"catalog:{slug}"` to `changed_items` when it returns `True`.
  4. Add focused tests in `test_reconciler.py` (including real `admin_0001_initial` SQLite schema tests) covering:
     - `_handle_apply()` rolling canary/cohort updates `component_deployments` (`desired_release_id`, `observed_release_id`, `state='applied'`, `observation_ref` without `"sha256:"`, `observed_at`, `revision + 1`);
     - `_handle_apply()` catch-up on already-`in_sync` healthy operators (when `catalog_sync_slugs` is non-empty, `plan.zero_changes` is `False`, no container restart/smoke gate triggered, catalog updated, and subsequent `plan` has `zero_changes = True`);
     - `_handle_rollback()` updates `component_deployments` back to the prior `release_id` for both rolled and already-`in_sync` healthy operators;
     - idempotent repeat call returns `False` and leaves `revision` unchanged;
     - failed `roll_operator_container` or unhealthy `in_sync` container leaves `component_deployments` untouched;
     - `PRAGMA foreign_keys = ON` + `state = 'qualified'` rejects unknown or `'withdrawn'` `release_id` with clean rollback;
     - missing `admin_db`, retired slug, `setup_state IN ('pending', 'preparing')`, or active `provisioning_jobs` row safely returns `False` without modifying `component_deployments`.
- **Acceptance Criteria:**
  - After `epm-ctl apply` or `epm-ctl rollback`, `admin.sqlite` `component_deployments` matches the live healthy container's `qualified_releases.release_id` and satisfies `ck_applied`.
  - In-flight provisioning jobs (`pending`/`preparing` or non-terminal `provisioning_jobs`) are never touched by `epm-ctl`.
  - Failed container rolls or unhealthy containers never advance `component_deployments`.
  - `test_reconciler.py`, `test_pilot0_shared_verify.py`, `ruff check`, `ruff format --check`, and `scripts/check_module_complexity.py` pass with 0 findings.

### Slice 3 — Admin Portal UI Release Visibility (`apps/web/src/admin/`)

- **Target Files:**
  - `application/apps/web/src/admin/admin-api.ts`
  - `application/apps/web/src/admin/AdminWorkspace.tsx`
  - `application/apps/web/component-tests/admin-lite.spec.ts`
- **Deliverables:**
  1. Extend `OperatorSummary` TypeScript interface in `admin-api.ts` with the 7 optional release fields from Slice 1.
  2. Add a pure formatting helper `formatOperatorRelease(op)` that accounts for **both** `deployment_state` and `observed_release_id` vs `release_id`:
     - Extract concise release label (`artifact_ref`, falling back to `release_id.slice(0, 8)` when ref is unavailable) and short digest (first 12 hex chars after stripping any `"sha256:"` prefix).
     - Status differentiation:
       - **Attention / Unknown (`deployment_state === "needs_attention"` or `"unknown"`):** surface explicit status label (`Needs attention` / `Status unknown`) alongside the running release (if `observed_release_id` is set) and target release (`Target: <desired_ref>`).
       - **Applying (`deployment_state === "applying"`):** surface `Updating` (or `Applying`) alongside running release (if any) and `Target: <desired_ref>`.
       - **Pending / not yet observed (`deployment_state === "pending"` or `observed_release_id == null` when `deployment_state` is absent/non-applied):** show `Pending` + `Target: <desired_ref>` (with clean fallback for legacy mocks that omit both `deployment_state` and `observed_release_id`: show `Target: <desired_ref>` or short `release_id`).
       - **Mismatch (`observed_release_id != null && observed_release_id !== release_id`):** show `Running: <observed_ref>` + `Target: <desired_ref>`.
       - **Applied & matching (`observed_release_id === release_id` and `deployment_state` is `"applied"` or omitted):** show running release ref + short digest.
  3. Add a **Release** column to the Operators table in `AdminWorkspace.tsx` rendering the concise status/release label from `formatOperatorRelease(item)` (with a subtle muted secondary line for short digest or `Target: ...`).
  4. Update the Operator detail card (`AdminWorkspace.tsx:832`) to render:
     - **Running release:** human-readable `observed_release_artifact_ref` + short digest (and `formatTimestamp(op.release_observed_at)` when present), or `Not yet observed` when `observed_release_id` is null.
     - **Deployment state:** shown when `op.deployment_state` is present and not `"applied"` (e.g. `needs attention`, `applying`, `pending`, `unknown`).
     - **Target release:** shown when `observed_release_id !== op.release_id` or `deployment_state !== "applied"`, with the full `release_id` UUID retained in muted `<code>` for copy/troubleshooting.
  5. Extend `application/apps/web/component-tests/admin-lite.spec.ts` with Playwright tests verifying:
     - Operators table renders the **Release** column with `artifact_ref` + short digest for an applied operator;
     - Detail card renders human-readable running release, short digest, observed timestamp, and non-applied / mismatch states (`pending`, `applying`, `needs_attention`, `observed !== desired`), while existing legacy mocks without the new fields continue passing cleanly.
- **Acceptance Criteria:**
  - Operators list and detail card display human-readable release tags, short digests, and accurate deployment status without breaking existing actions (`repair-runtime`, `add operator`, filters, or table responsiveness).
  - `npm run lint`, `npm run format:check`, `npm run typecheck`, `npm run build:admin`, and focused `npx playwright test --config playwright.components.config.ts apps/web/component-tests/admin-lite.spec.ts` all pass.

---

## 4. Validation Test Matrix

| Validation Area | Coverage Across Slices 1–3 |
| --- | --- |
| **Happy paths** | `_list_operators_with_revisions()` / `detail_operator_with_revision()` return desired + observed `artifact_ref`, `artifact_digest`, `release_observed_at`, `deployment_state`; `epm-ctl apply` & `rollback` (plus healthy `in_sync` catch-up) update `component_deployments`; Admin UI table & detail card render human-readable tags, short digests, and deployment status. |
| **Invalid combinations** | Missing `admin_db`, retired slug, `setup_state IN ('pending', 'preparing')`, or active `provisioning_jobs` row returns `False` without modifying `component_deployments`; unknown or `'withdrawn'` `release_id` rejected under `PRAGMA foreign_keys = ON` + `state = 'qualified'` check; missing `artifact_ref` gracefully falls back to short `release_id` in UI. |
| **Idempotency & retry behavior** | Repeating `record_operator_deployment_release()` for the same `release_id` when already `applied` is a no-op (`False`, no `revision` bump); after catch-up convergence, re-running `epm-ctl plan` / `apply` produces `zero_changes: True`. |
| **Transaction rollback** | `record_operator_deployment_release()` wraps writes in `PRAGMA foreign_keys = ON` + `BEGIN IMMEDIATE` with explicit `ROLLBACK` on exception; failed `roll_operator_container()` or unhealthy container leaves `component_deployments` unchanged. |
| **Persistence / schema validation** | Real `admin_0001_initial` schema test verifies `ck_applied`, `ck_observation_ref` (with `"sha256:"` stripped), and composite FK constraints on `component_deployments` plus `65532:65532` `0600` ownership preservation helper; zero schema migrations added. |
| **Backup / restore** | Existing `epm-ctl` pre-restart Admin and Operator backup gates remain untouched; catalog-only catch-up (`catalog_sync_slugs`) does not trigger spurious restarts or bypass backup gates; `admin.sqlite` updates are standard `component_deployments` rows included in normal Admin control backups. |
| **Query-budget / N+1** | `_list_operators_with_revisions()` and `detail_operator_with_revision()` use two primary-key `LEFT JOIN qualified_releases` joins in the existing single query — 0 additional queries per operator row. |

---

## 5. Operator Workspace Data Auditing Impact

This design introduces **zero changes** to any SQLite database schema or workspace validation rule across all 6 hosted stores (`admin`, `admin-recovery`, `host-inventory`, `business`, `hosted-access`, `recovery`). Therefore no `app.workspace_audit` validator changes are required.

---

## 6. Slice Progress & Checkpoints

- **Design Review:** Approved (`0 open, 0 regressed`; 2026-12-29, `fa88d9f3`)
- **Slice 1 (`hosted_admin` read model):** Approved (`0 open, 0 regressed`; 2026-12-29, `c3fbc132`)
- **Slice 2 (`epm-ctl` `component_deployments` sync):** Approved (`0 open, 0 regressed`; 2026-12-29, `c2946390`)
- **Slice 3 (Admin UI release visibility):** Implemented & locally verified (`14/14` Playwright `admin-lite.spec.ts`, `lint`, `format:check`, `typecheck`, `build:admin` clean); sent for Review
