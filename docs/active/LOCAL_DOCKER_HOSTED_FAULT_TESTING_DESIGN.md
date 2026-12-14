# Local Docker Hosted Fault & State Testing Harness Design

- **Status:** Implemented (Slices 1–3 complete, 2026-12-14)
- **Date:** 2026-12-14
- **Owner:** Local Hosted Test Environment (`application/deploy/hosted-mvp/local-test/`)
- **Related Documents:**
  - [UI Interaction Test Plan](../ui/interaction-test-plan.md) (`G-07`, `G-10`, `G-11`, `S-01`, `S-05`, `S-06`)
  - [UI Interaction Test Results Summary (2026-12-13)](../ui/interaction-test-results-2026-12-13-summary.md#L197)
  - [UI Interaction Test Follow-Up Plan (2026-12-13)](INTERACTION_TEST_FOLLOW_UP_2026-12-13.md)
  - [Hosted Live Architecture](../hosting/ARCHITECTURE.md)
  - [Hosted MVP Design](../hosting/design/HOSTED_MVP_DESIGN.md)

---

## 1. Problem & Goal

During the live browser interaction pass against the local Docker hosted stack (`application/deploy/hosted-mvp/local-test/`), five test groups from [`docs/ui/interaction-test-plan.md`](../ui/interaction-test-plan.md) were `BLOCKED` or only partially exercisable because `local-test/operator_server.py` currently hardcodes healthy defaults (`readiness=lambda: True`, `maintenance_active=lambda: False`, `recovery_service=None`, `recovery_mode=False`, static `_synthetic_protection_section`) and has no fault-injection hook:

1. **`G-07`** — Workspace gate non-ready states (`workspace_missing`, `workspace_busy`, `workspace_invalid`, `workspace_migration_required`, `503 maintenance_in_progress`, `503 recovery_mode_active`) and transient `/api/operator/bootstrap` refetch error while a form is mounted.
2. **`G-10`** — Hosted maintenance banners (`announced` & `in_progress`), `/api/operator/changes` runtime/workspace epoch change & poll-error stale banner, and two-session hosted edit-authority lock (`Continue editing` / `Review saved changes` / `Take over editing`).
3. **`G-11`** — Read-only workspace (`!scope.canWrite`) and `preferencesState !== "available"`.
4. **`S-05` / `S-06`** — Hosted Plan & Storage card (`>= 90%` storage warning, `Degraded`/`Unavailable` protection, maintenance notice) and Hosted Self-Service Recovery (embedded `<HostedRecovery>` in `/settings` and full-page `503 recovery_mode_active`, catalog reconstruction, point selection, preview, step-up verification, restore confirmation, status polling, and workspace acceptance).
5. **`S-01`** — Preference save unknown-outcome retry (`Retry save` after a post-commit transport failure while preserving the original `idempotencyKey`).
6. **Low-volume pagination & load-more (`H-07`, `P-01`, `O-01`, `T-01`, `L-01`, `L-04` older notes, `MT-01`, `PR-01`)** — Seeded datasets have fewer records than default page sizes (`20`–`50`), so `Next` / `Previous` / `Load older notes` controls never appear without creating dozens of dummy records.

### Goal

Add an **opt-in, strictly local-test-only** state and fault-injection control surface inside `application/deploy/hosted-mvp/local-test/` so a developer or automated browser run can deterministically trigger, verify, and cleanly reset all five scenarios on `http://localhost:18802/` **without modifying any production entrypoint, route, or security check**.

### Non-Goals & Production Safety Boundary

- **Zero production footprint:** No fault-injection routes, flags, or hooks are added to `application/apps/server/app/` production entrypoints (`operator_entry.py`, `shared_identity_entry.py`, `pilot0_backup.py`). All control endpoints live exclusively in `application/deploy/hosted-mvp/local-test/` (`common.py` and `operator_server.py`).
- **Explicit opt-in gate:** Control endpoints (`/__local__/test/*`) are **disabled by default** and only mounted when `EPM_LOCAL_TEST_CONTROLS=1` is set in `local-test/compose.yaml` (or container env).
- **Loopback / local-test only:** `local-test/compose.yaml` binds ports strictly to `127.0.0.1:18802:8000` (already the case) and uses ephemeral Docker volumes.
- **No bypass of real server contracts:** Whenever the real server module already supports a state (maintenance notice file, `HostedWorkspaceRecoveryService` with `LocalDirectoryObjectStore` + `LocalAesKmsProvider`, `RecentAuthGrant` Ed25519 signature verification, two real sessions in `hosted-access.sqlite`), the harness exercises the **real production code path** rather than mocking JSON responses.

---

## 2. Feasibility Matrix (Local Docker vs. Out-of-Scope)

All five groups in Line 197 **are testable in local Docker**. Only external cloud/edge infrastructure behaviors remain out of scope for local Docker.

| Test ID | Scenario | Testable in Local Docker? | Mechanism in `local-test/` | Remaining Out-of-Scope (Staging / Pilot 0 Only) |
| --- | --- | --- | --- | --- |
| `G-07` | Non-ready workspace gates (`workspace_missing`, `workspace_busy`, `workspace_invalid`, `workspace_migration_required`) | **Yes** | Override `readiness` / bootstrap gate state in local test state controller | Real OS-level SQLite corruption / container startup crash loops |
| `G-07` | `503 maintenance_in_progress` & `503 recovery_mode_active` | **Yes** | Real `maintenance-notice.json` + `is_maintenance_in_progress`; dynamic `recovery_mode` flag in `LocalBrowserBridge` / `DestinationHTTP` | Host-guardian process restart & Caddy maintenance page |
| `G-07` | Transient `/api/operator/bootstrap` refetch error while form is mounted | **Yes** | One-shot armed HTTP fault rule on `GET /api/operator/bootstrap` returning `503` | — |
| `G-10` | Maintenance banners (`announced`, `in_progress`) | **Yes** | Write real `/data/control/maintenance-notice.json` via control endpoint (`read_maintenance_notice` is already wired!) | — |
| `G-10` | `/api/operator/changes` epoch change & poll-error stale banner | **Yes** | Bump `runtimeEpoch` / `restore_generation` (or one-shot fault on `GET /api/operator/changes`) | Real container restart / restore-driven epoch roll |
| `G-10` | Hosted edit-authority lock (`Continue editing` / `Review saved changes` / `Take over editing`) | **Yes** (already works today) | Two browser contexts (normal + incognito) each minting a distinct session via `/__local__/sign-in` | — |
| `G-11` | Read-only workspace (`!scope.canWrite`) | **Yes** | Toggle local test state to set `canWrite=false` (via `WorkspaceRuntime` / bootstrap gate override) | Real host-level read-only filesystem mount |
| `G-11` | `preferencesState !== "available"` | **Yes** | Toggle local test state to force `preferencesState: "unavailable"` on `/api/operator/bootstrap` | — |
| `S-05` | Plan & Storage card (`>= 90%` warning, `Degraded` / `Unavailable` protection, maintenance notice) | **Yes** | Configurable local overrides for `usage_reader` (`logicalBytes`/`usableBytes` ratio) and `protection_reader` (or real `HostedWorkspaceRecoveryService.protection_section()` + dirty/failure trigger) | Real Cloudflare R2 / backup-proxy network outage |
| `S-06` | Embedded `<HostedRecovery>` & full-page `503 recovery_mode_active` (catalog, point list, incompatible schema, preview, step-up, confirm, poll, accept) | **Yes** | Wire real `HostedWorkspaceRecoveryService` backed by `LocalDirectoryObjectStore` (`/data/control/local-r2/`) + `LocalAesKmsProvider` + local `/__local__/step-up` endpoint minting real signed `RecentAuthGrant` | Real Firebase interactive re-authentication popup & real R2/KMS/host-guardian |
| `S-01` | Preference save unknown-outcome retry (`Retry save` preserving `idempotencyKey`) | **Yes** | One-shot `drop_after_commit` ASGI fault on `PUT /api/operator/preferences` (awaits `inner_app` so commit succeeds, then returns `502`/`504` instead of `200`) | Real TCP mid-flight reset over WAN |
| `H-07`, `P-01`, `O-01`, `T-01`, `L-01`, `L-04`, `MT-01`, `PR-01` | Multi-page cursor pagination & `Load older notes` on small seeded datasets | **Yes** | Path-scoped `pageSizeOverrides` in `LocalBrowserBridge` clamping `limit` / `pageSize` query params (e.g. `5`, or `2`–`3` on smaller tables) before forwarding to `inner_app` | — |

> **Relationship to existing Playwright component tests:** `application/apps/web/component-tests/` (`hosted-recovery.spec.ts`, `hosted-settings.spec.ts`, `hosted-session.spec.ts`) and `hosted-status-tests/unavailable.spec.ts` already cover UI rendering with mocked HTTP routes. The local Docker harness complements them by exercising the **real compiled SPA + real FastAPI/SQLAlchemy server + real SQLite stores + real `HostedWorkspaceRecoveryService` + real session cookies** end-to-end in Chrome.

---

## 3. Architecture

### 3.1 Control Surface Overview

All local-test controls live in `application/deploy/hosted-mvp/local-test/`:

1. **`LocalTestState` (new helper module `local-test/test_controls.py`)**
   - In-memory (thread-safe `threading.RLock`) controller initialized only when `EPM_LOCAL_TEST_CONTROLS=1`.
   - Holds:
     - **Workspace & gate overrides:**
       - `workspace_gate_state`: `"ready"` (default) | `"workspace_missing"` | `"workspace_busy"` | `"workspace_invalid"` | `"workspace_migration_required"`
       - `can_write`: `bool | None` (`None` = use real runtime value; `False` = simulate read-only workspace)
       - `preferences_unavailable`: `bool` (default `False`)
       - `recovery_mode`: `bool` (default `False`)
     - **Hosted settings overrides (when not using live values):**
       - `storage_usage_override`: `dict | None` (e.g., `{"usedPercent": 92}` or explicit `logicalBytes` / `usableBytes` to test `>= 90%` warning without uploading 500 MiB of dummy files)
       - `protection_override`: `dict | None` (e.g., `{"status": "degraded", "reason": "unprotected_changes_after_restart"}` or `{"status": "unavailable"}`; when `None`, delegates to the real `HostedWorkspaceRecoveryService.protection_section()`)
     - **Runtime epoch offset:**
       - `runtime_epoch_bump`: `int` (default `0`, incremented on demand to trigger `/api/operator/changes` epoch mismatch)
     - **Path-scoped page-size overrides:**
       - `page_size_overrides`: `dict[str, int]` (default `{}`; keys are exact `/api/...` paths, wildcard path patterns such as `/api/leases/*/operating-notes`, or query-scoped patterns such as `/api/operator/home/items?collection=needs_action`; values are positive integers `>= 1`). When a `GET` request matches both the path pattern and all required query key/value constraints in the key, `LocalBrowserBridge` clamps existing `limit` or `pageSize` query parameters down to `min(requested, override)` (or injects the override if omitted and the route accepts it) before forwarding to `inner_app`, and increments a per-rule `triggeredCount` exposed via `GET /__local__/test/state`. Scoping by path (and query parameters for shared endpoints like `/api/operator/home/items` and `/api/operator/search`) prevents accidentally starving internal dropdown pickers or duplicate-check lookups that request `limit=100`.
     - **Armed HTTP fault rules (FIFO/ordered list):**
       - Each rule matches `(method, path)` and supports:
         - `mode`: `"status"` (short-circuit with given HTTP status + JSON body, e.g., `503`), `"drop_after_commit"` (forward request to `inner_app`, let it commit, discard its response, and return `502` JSON error so the frontend enters `outcomeUnknown`), or `"mutate_json"` (for controlled response overrides like `preferencesState: "unavailable"` or `canWrite: false` if needed).
         - `remaining`: `int | None` (`1` for one-shot, `None` for sticky until reset).
         - `triggeredCount`: `int` (observable via `GET /__local__/test/state` for test assertions).

2. **Control HTTP Endpoints on `LocalBrowserBridge` (`common.py`)**
   Only registered when `EPM_LOCAL_TEST_CONTROLS=1`:
   - `GET /__local__/test/state` — Returns current overrides, armed fault rules, triggered counts, maintenance notice status, and local backup catalog summary.
   - `POST /__local__/test/state` — Partially updates overrides (`workspaceGateState`, `canWrite`, `preferencesUnavailable`, `recoveryMode`, `storageUsageOverride`, `protectionOverride`, `bumpRuntimeEpoch`, `pageSizeOverrides`). Validates every field against an allowlist and returns `400` on invalid values.
   - `POST /__local__/test/maintenance` — Writes or clears `/data/control/maintenance-notice.json` (`{"state": "announced" | "in_progress" | "clear", "startsAtOffsetSec": ..., "endsAtOffsetSec": ..., "message": ...}`). Because `operator_server.py` already wires `read_maintenance_notice(maintenance_path, clock=now_ms)` and will wire `maintenance_active=lambda: is_maintenance_in_progress(maintenance_path, clock=now_ms)`, this drives **both** the UI banners and real `503 maintenance_in_progress` gating through production code.
   - `POST /__local__/test/faults` — Arms one or more HTTP fault rules (e.g., one-shot `503` on `GET /api/operator/bootstrap`, one-shot `503` on `GET /api/operator/changes`, or one-shot `drop_after_commit` on `PUT /api/operator/preferences`).
   - `POST /__local__/test/backups/capture` — Runs a real backup capture via `HostedWorkspaceRecoveryService` into `/data/control/local-r2/`, optionally with `incompatibleSchema: true` (inserts a synthetic catalog point with a future schema version so `S-06` can verify incompatible points are disabled in the radio list) or `clearCatalog: true` (truncates local catalog rows to test `"Reconstruct catalog from off-host backup"`).
   - `GET /__local__/step-up` (and/or intercepting `/auth/step-up`) — Local-test stand-in for central step-up verification: verifies the caller's active operator session cookie in `hosted-access.sqlite`, reads `challenge_id` & `request_hash` (from query params or active challenge in `recovery.sqlite`), signs a real `RecentAuthGrant` with the local `central_signer` Ed25519 key, and either:
     - renders a minimal HTML page that delivers `{ grant, challengeId }` via `#recent_auth_grant=...&challenge_id=...` (matching `hosted-step-up.ts` popup/direct flow), or
     - returns `{"grant": "...", "challengeId": "..."}` when `Accept: application/json` is sent.
   - `POST /__local__/test/reset` — Atomically clears all overrides, disarms all fault rules, clears `/data/control/maintenance-notice.json`, disables `recoveryMode`, and restores normal `ready` operation.

### 3.2 Wiring Real `HostedWorkspaceRecoveryService` in `local-test/operator_server.py`

Currently `local-test/operator_server.py:374-377` passes:
```python
protection_reader=_synthetic_protection_section,
maintenance_reader=lambda: read_maintenance_notice(maintenance_path, clock=now_ms),
recovery_service=None,
recovery_mode=False,
```

Under this design, `local-test/operator_server.py` will:
1. Initialize `/data/control/recovery.sqlite` using `initialize_store(HostedStore.RECOVERY, ...)` (the exact same helper used in `test_h05_backup_runner_and_alerting.py`) and seed `recovery_meta` + `backup_state` for the local workspace (`DEPLOYMENT_ID`, `OPERATOR_ID`, `WORKSPACE_ID`).
2. Instantiate the existing `LocalDirectoryObjectStore(control_root / "local-r2")` and `LocalAesKmsProvider(...)` with a fixed local-test KEK stored in `/data/control/local-test-kek.bin` (persisted across restarts of the same volume).
3. Wire a real `HostedWorkspaceRecoveryService` into `OperatorIdentityInputs(recovery_service=..., protection_reader=...)`, keeping a real `central_signer` Ed25519 keypair whose public key is returned by `central_key` so `RecentAuthGrant` cryptographic verification runs unmodified.
4. Wire `maintenance_active=lambda: is_maintenance_in_progress(maintenance_path, clock=now_ms)` so `in_progress` maintenance notices trigger real `503 maintenance_in_progress` responses on business APIs.
5. Support dynamic `recovery_mode` switching in `LocalBrowserBridge` (when `test_state.recovery_mode` is `True`, business `/api/*` routes return `503 {"code": "recovery_mode_active", "message": "Workspace is in recovery mode."}` with `API_SECURITY_HEADERS`, while `/api/operator/recovery/*`, `/api/operator/settings`, `/auth/*`, `/settings`, and SPA assets continue through to `inner_app` — matching `DestinationHTTP` lines 218–228).
6. Capture one initial verified backup point on first boot (if the local catalog is empty and `EPM_LOCAL_TEST_CONTROLS=1`), so `/settings` immediately shows a live `Protected` state and a real restorable point without extra setup.

### 3.3 Exact Mapping for Every Line-197 Scenario

#### A. `G-07` — Workspace Gate & Transient Bootstrap Refetch
1. **Non-ready workspace states:** `POST /__local__/test/state {"workspaceGateState": "workspace_missing" | "workspace_busy" | "workspace_invalid" | "workspace_migration_required"}` → `LocalBrowserBridge` intercepts `GET /api/operator/bootstrap` (or returns the server's non-ready payload shape for that state) → reload `/` and verify the gate screen and `Retry` button; reset state and click `Retry` to confirm clean recovery.
2. **`503 maintenance_in_progress`:** `POST /__local__/test/maintenance {"state": "in_progress"}` → reload `/` or trigger API call → verify maintenance gate renders without silent data loss; clear maintenance and `Retry`.
3. **`503 recovery_mode_active`:** `POST /__local__/test/state {"recoveryMode": true}` → reload `/` → verify full-page `<HostedRecovery>` renders; reset `recoveryMode: false` and `Retry`.
4. **Transient `/api/operator/bootstrap` refetch error while form is mounted:** Open a create/edit form (e.g. `Add property`), enter unsaved text, arm `POST /__local__/test/faults {"method": "GET", "path": "/api/operator/bootstrap", "mode": "status", "status": 503, "once": true}`, trigger a bootstrap refetch (e.g., focus/retry), and verify the mounted form state is preserved rather than wiped.

#### B. `G-10` — Maintenance Banners, Epoch Change & Hosted Edit Lock
1. **Maintenance banners:**
   - `POST /__local__/test/maintenance {"state": "announced", "startsAtOffsetSec": 1800, "endsAtOffsetSec": 3600}` → verify announced maintenance banner appears in shell and `/settings`.
   - `POST /__local__/test/maintenance {"state": "in_progress", "endsAtOffsetSec": 1800}` → verify in-progress banner / `503` write block.
   - `POST /__local__/test/maintenance {"state": "clear"}` → verify banner clears.
2. **Runtime/workspace epoch change & poll error:**
   - Poll error: Arm `POST /__local__/test/faults {"method": "GET", "path": "/api/operator/changes", "mode": "status", "status": 503, "once": true}` → trigger window focus → verify `"Updates could not be checked. Displayed data may be stale; no changes are queued offline."` appears, then clears on the next healthy poll.
   - Epoch change: `POST /__local__/test/state {"bumpRuntimeEpoch": true}` → `LocalBrowserBridge` increments `runtimeEpoch` in `/api/operator/changes` → trigger window focus → verify `HostedChanges` dispatches `epm-runtime-changed` and pauses the session with `"Workspace runtime changed. Sign in explicitly to reopen current data."`
3. **Hosted edit-authority lock:**
   - Open `http://localhost:18802/` in Browser Context A (Session 1) and Browser Context B / Incognito (Session 2, which auto-mints a second distinct session via `/__local__/sign-in`).
   - Start editing in Context A, then acquire/contend from Context B → verify `Continue editing`, `Review saved changes`, and `Take over editing` flows against the real `HostedWriterLock` and `access_sessions`.

#### C. `G-11` — Read-Only Workspace & Unavailable Preferences
1. **Read-only (`!scope.canWrite`):** `POST /__local__/test/state {"canWrite": false}` → reload `/` → verify read-only banner appears and write actions (create/edit/archive buttons, Settings save) are disabled.
2. **Unavailable preferences (`preferencesState !== "available"`):** `POST /__local__/test/state {"preferencesUnavailable": true}` → reload `/` → verify unavailable-preferences notice renders in the shell and Settings save is disabled without crashing the UI.

#### D. `S-05` / `S-06` — Hosted Plan/Storage & Self-Service Recovery
1. **`S-05` Storage & Protection states:**
   - `POST /__local__/test/state {"storageUsageOverride": {"usedPercent": 93}}` → reload `/settings` → verify `>= 90%` warning banner renders alongside breakdown and `Refresh storage usage`.
   - `POST /__local__/test/state {"protectionOverride": {"status": "degraded"}}` and `{"status": "unavailable"}` → verify both protection badges and copy render accurately.
   - `POST /__local__/test/maintenance {"state": "announced"}` → verify maintenance notice appears inside `<HostedSettings>`.
2. **`S-06` Embedded & Full-Page Recovery:**
   - Capture 2 real points (`POST /__local__/test/backups/capture` twice, mutating a `[UI-TEST]` record in between) plus 1 incompatible-schema point (`{"incompatibleSchema": true}`).
   - Test **empty-catalog reconstruction:** `POST /__local__/test/backups/capture {"clearCatalog": true}` → reload `/settings` → click `Reconstruct catalog from off-host backup` → verify points reappear from `/data/control/local-r2/`.
   - Test **point selection & preview:** Verify incompatible-schema point radio is disabled; select a valid point, click `Preview restore`, switch to another point and verify preview/checkbox/token clear.
   - Test **step-up verification & confirm restore:** Re-preview, click `Start fresh verification` (or `Open verification page directly`), confirm `/__local__/step-up` mints and delivers a real signed `RecentAuthGrant`, check acknowledgement, click `Confirm restore`, poll `Check restore status`, and click `Accept restored workspace` when `phase === "switched" && !acceptedAt`.
   - Test **full-page `503 recovery_mode_active`:** `POST /__local__/test/state {"recoveryMode": true}` → reload `/` → verify full-page `<HostedRecovery>` renders and completes the same flow cleanly.

#### E. `S-01` — Preference Unknown-Outcome Retry
1. Open `/settings/appearance` (or `/settings/navigation`) and make a preference change.
2. Arm `POST /__local__/test/faults {"method": "PUT", "path": "/api/operator/preferences", "mode": "drop_after_commit", "once": true}`.
3. Click `Save preferences`:
   - `LocalBrowserBridge` forwards `PUT /api/operator/preferences` to `inner_app`, awaits completion (so the SQLite commit and idempotency record succeed), discards the `200` response, and returns `502 {"code": "local_test_dropped_after_commit"}`.
   - The frontend enters `outcomeUnknown` and displays `"Save outcome unknown. Retry the same request before making more changes."` with `Retry save` enabled and `attempt` (`idempotencyKey`) preserved.
4. Click `Retry save`:
   - The fault rule was one-shot and is now disarmed.
   - The frontend resends the **exact same `idempotencyKey` and `expectedRevision`**.
   - The server replays the committed idempotency receipt and returns `200` (not `409`), confirming idempotent retry works end-to-end!

#### F. Low-Volume Pagination (`H-07`, `P-01`, `O-01`, `T-01`, `L-01`, `L-04`, `MT-01`, `PR-01`)
1. Configure path- and query-scoped small page sizes matching the actual directory read endpoints:
   ```json
   POST /__local__/test/state
   {
     "pageSizeOverrides": {
       "/api/operator/tenants": 5,
       "/api/operator/search?group=tenants": 5,
       "/api/operator/properties": 2,
       "/api/operator/owners": 2,
       "/api/leases/directory": 2,
       "/api/leases/*/operating-notes": 2,
       "/api/maintenance-issues": 2,
       "/api/providers": 2,
       "/api/operator/home/items?collection=needs_action": 5
     }
   }
   ```
2. Navigate to each directory/view on a fixture with at least `override + 1` matching records, assert via `GET /__local__/test/state` that each rule's `triggeredCount >= 1` and the response returned a non-null continuation (`nextCursor`), and exercise `Next` / `Previous` / `Back to first page` / `Load older notes`.
3. Call `POST /__local__/test/reset` (or set `"pageSizeOverrides": {}`) to restore default page sizes.

---

## 4. Implementation Slices

| Slice | Scope | Files | Status | Acceptance Criteria |
| --- | --- | --- | --- | --- |
| **Slice 1** | `LocalTestState` & `LocalBrowserBridge` opt-in control routes + fault middleware | `application/deploy/hosted-mvp/local-test/test_controls.py`, `application/deploy/hosted-mvp/local-test/common.py`, `application/deploy/hosted-mvp/local-test/compose.yaml` | **Done (2026-12-14)** | `EPM_LOCAL_TEST_CONTROLS=1` exposes `/__local__/test/{state,maintenance,faults,reset}`; disabled returns `404`; `drop_after_commit`, one-shot `503`, `workspaceGateState`, `canWrite`, `preferencesUnavailable`, `recoveryMode`, `bumpRuntimeEpoch`, and path-/query-scoped `pageSizeOverrides` all work and reset cleanly. |
| **Slice 2** | Real local `HostedWorkspaceRecoveryService`, `maintenance_active`, storage/protection overrides, and `/__local__/step-up` | `application/deploy/hosted-mvp/local-test/local_recovery.py`, `application/deploy/hosted-mvp/local-test/operator_server.py` | **Done (2026-12-14)** | `/settings` renders live `Protected` status and `<HostedRecovery>` with local R2 + KMS; `POST /__local__/test/backups/capture` creates real points, incompatible-schema test points, and empty-catalog state; `/__local__/step-up` mints valid signed `RecentAuthGrant`; `in_progress` maintenance returns real `503 maintenance_in_progress`. |
| **Slice 3** | Focused automated tests + `local-test/README.md` + `interaction-test-plan.md` local Docker notes | `application/scripts/tests/test_local_docker_fault_controls.py`, `application/deploy/hosted-mvp/local-test/README.md`, `docs/ui/interaction-test-plan.md` | **Done (2026-12-14)** | Automated tests verify all control endpoints, safety gate (`EPM_LOCAL_TEST_CONTROLS=0`), `drop_after_commit` idempotency replay, path-/query-scoped `pageSizeOverrides`, and real local recovery flow; `docs/ui/interaction-test-plan.md` and `local-test/README.md` document the local Docker commands and narrow external-infra boundaries. |

### Implementation Checkpoints

- **Checkpoint — 2026-12-14 — Slices 1–3 Complete:**
  - Implemented `LocalTestController` (`test_controls.py`), `LocalBrowserBridge` opt-in `/__local__/test/*` + `/__local__/step-up` hooks (`common.py`), and `EPM_LOCAL_TEST_CONTROLS` env wiring (`compose.yaml`).
  - Implemented real local `HostedWorkspaceRecoveryService` over `LocalDirectoryObjectStore` + `LocalAesKmsProvider`, `apply_storage_override`, `apply_protection_override`, `capture_local_backup` (real capture, `incompatibleSchema`, `clearCatalog`), and `mint_local_step_up_grant` (`local_recovery.py`, `operator_server.py`).
  - Added 6 focused tests in `application/scripts/tests/test_local_docker_fault_controls.py`, `curl` recipes in `application/deploy/hosted-mvp/local-test/README.md`, and updated `docs/ui/interaction-test-plan.md`.
  - Validation: `ruff check` (`All checks passed!`), `ruff format --check` (`5 files already formatted`), and `pytest scripts/tests/test_local_docker_fault_controls.py -v` (`6 passed`). Live Docker rebuild (`docker compose up --build -d`) and browser pass remain ready to run.

---

## 5. Validation Test Matrix

| Validation Area | Test Cases |
| --- | --- |
| **Happy paths** | Trigger and verify `G-07` (all 6 non-ready/503 gates + transient bootstrap error), `G-10` (`announced`/`in_progress` banners, `/api/operator/changes` poll error & epoch bump, two-session edit lock), `G-11` (`canWrite=false`, `preferencesUnavailable=true`), `S-05` (`>=90%` storage, `Degraded`/`Unavailable` protection, maintenance notice), `S-06` (catalog reconstruct, incompatible-schema disabled radio, preview, step-up, confirm, poll, accept in both embedded and `503 recovery_mode_active`), `S-01` (`drop_after_commit` → `Retry save` idempotent replay), and path-/query-scoped `pageSizeOverrides` asserting `triggeredCount >= 1` and non-null `nextCursor` continuation across `T-01`, `P-01`, `O-01`, `L-01`, `L-04`, `MT-01`, `PR-01`, and `H-07` on a populated fixture. |
| **Invalid combinations** | Control endpoints return `404` when `EPM_LOCAL_TEST_CONTROLS` is unset or `0`. Unknown `workspaceGateState`, invalid HTTP method/status, non-positive or non-`/api/` `pageSizeOverrides`, or malformed fault payloads return `400` without mutating state. `/__local__/step-up` rejects requests without a valid active operator session cookie (`401`). |
| **Idempotency & retry behavior** | `S-01`: `PUT /api/operator/preferences` with `drop_after_commit` commits once in SQLite; subsequent `Retry save` with identical `idempotencyKey` replays the saved result (`200`) without incrementing revision twice or raising `409`. `POST /__local__/test/reset` is idempotent when called repeatedly. |
| **Transaction rollback / state reset** | `POST /__local__/test/reset` clears all overrides, armed faults, maintenance notice file, and `recoveryMode`, returning `/api/operator/bootstrap` and `/api/operator/changes` to normal `200 ready` state. Fault rules that throw inside `inner_app` still decrement `remaining` cleanly without leaving locks held. |
| **Persistence / schema validation** | Local `/data/control/recovery.sqlite` is initialized via canonical `initialize_store(HostedStore.RECOVERY, ...)` DDL (zero ad-hoc schema). Incompatible-schema test point uses a valid catalog row with a higher schema version so real server compatibility checks disable it. |
| **Backup / restore** | Real `HostedWorkspaceRecoveryService` captures business DB + retained files into `/data/control/local-r2/` encrypted with `LocalAesKmsProvider`, reconstructs catalog after catalog clear, previews restore, executes restore after valid `RecentAuthGrant`, switches incarnation, and completes `Accept restored workspace` with data integrity verified. |
| **Query-budget / resource bounds** | Armed fault list capped (e.g., max 16 rules) to prevent unbounded memory growth; `LocalDirectoryObjectStore` cleanup/reset bounds local backup snapshot count; `GET /__local__/test/state` performs zero business DB queries. |

---

## 6. Open Questions for Review

1. Should `EPM_LOCAL_TEST_CONTROLS=1` be enabled by default in `application/deploy/hosted-mvp/local-test/compose.yaml`, or opt-in via an env override (e.g. `EPM_LOCAL_TEST_CONTROLS=1 docker compose up`)?
   - **Recommendation:** Enable `EPM_LOCAL_TEST_CONTROLS: "1"` in `local-test/compose.yaml` (since that compose file is strictly the local Docker test harness, never deployed) while defaulting the Python code itself to `"0"` (fail-closed if ever run outside `local-test/compose.yaml`).
2. Should we also expose a tiny shell helper (e.g., `application/deploy/hosted-mvp/local-test/fault.sh` or `curl` recipes in `local-test/README.md`) so running `G-07`/`G-10`/`G-11`/`S-05`/`S-06`/`S-01` during manual or automated browser passes is one command per scenario?
   - **Recommendation:** Yes — add concise `curl` recipes in `local-test/README.md` (and link them from `docs/ui/interaction-test-plan.md`).
