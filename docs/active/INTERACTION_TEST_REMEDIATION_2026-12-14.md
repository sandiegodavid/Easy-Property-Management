# UI Interaction Test Remediation Plan — 2026-12-14

**Findings Report:** [Live UI Interaction Test Results — 2026-12-14](../ui/interaction-test-results-2026-12-14.md)  
**Test Plan:** [Comprehensive UI Interaction Test Plan](../ui/interaction-test-plan.md)

This plan prioritizes every confirmed defect, workspace-wide blocker, uncaught JS error, hosted UX/auth gap, and test-plan discrepancy discovered during the 2026-12-14 full browser pass against `http://localhost:18802/`.

---

## Summary of Open Findings by Priority

| Batch | Focus | Defects Covered | Severity | Status |
| --- | --- | --- | --- | --- |
| **Batch 1 (`P0`)** | Space-status integrity, coverage conflict crash & archived owner visibility | `L-03-D1`, `MT-02-B1` (**Verified Fixed 2026-12-15**), `P-08-D1`, `O-01-D1` | **Critical / High** | **Implemented (2026-12-15)** |
| **Batch 2 (`P1`)** | Hosted session/recovery step-up & non-ready gate UX | `G-09-D1`, `S-06-D1..D7`, `G-07-D1` | **High** | **Implemented (2026-12-15)** |
| **Batch 3 (`P1`)** | Core navigation, directory filters, search/home prioritization & inspection layout | `P-03-D1`, `P-03-D2`, `P-01-D1..D2`, `P-02-D1..D2`, `G-02` (`409`/href), `H-02-D1..D2`, `L-08-D1..D2`, `P2-TK-03-D1` | **High / Medium** | **Implemented (2026-12-15)** |
| **Batch 4 (`P2`)** | Money workflows, forms/labels, `<History>` sort order & test/doc sync | `M-02-D1`, `M-03-D1..D2`, `M-06-D1`, `M-07-D1`, `M-10-D1`, `MT-05-D1..D5`, `PR-02-D1..D3`, `PR-03-D1..D3`, `PR-04-D1`, `T-02-D1`, `T-05-D1..D2`, `G-01`/`G-03`/`G-05`/`G-06`, `P2-TK-01`/`05`/`CF-01` | **Medium / Low** | **Implemented (2026-12-15)** |

---

## Batch 1 (`P0`) — Data Integrity, Uncaught Crash & Blocked Workflows

### Slice 1.1 — Preserve Space Status on `lease.correct_start_date` (`L-03-D1` / `MT-02-B1` / `M-01` / `M-04`) — **Verified Fixed (2026-12-15)**
- **Problem:** Moving a same-day executed lease's start/occupancy date forward (`lease.correct_start_date`) leaves the unit (`Suite 102`) without a space status record (`GET /api/spaces/:id/status` -> `HTTP 500`; `GET /api/properties/:id` and `GET /api/properties?pageSize=100&status=active` -> `HTTP 400 "Space status records are missing"`), which breaks `/properties/:id/units`, unfiltered `finance.expense.create`, and **all** `maintenance.issue.create` (`MT-02`..`MT-04`) workspace-wide.
- **Verification (2026-12-15):** Confirmed repaired `Suite 102` (`ef3da813`) and fresh forward start-date correction (`7cc4ad7f`: `2026-12-15` -> `2026-12-16`) both return `200 OK` across `/api/spaces/:id/status`, `/api/properties/:id`, and `/api/properties?status=active&pageSize=100`; downstream **`M-01`**, **`M-04`**, **`M-11`**, **`communication.create`**, **`MT-02`**, **`MT-03`**, and **`MT-04`** all executed end-to-end and passed (`0` console errors, `0` unexpected `400`/`500`s). See [test results](../ui/interaction-test-results-2026-12-14.md#mt-02-mt-03--mt-04--issues-lifecycle-quotesassignments--maintenance-work).

### Slice 1.2 — Fix Coverage `evidenceRevision` Conflict State Reset (`P-08-D1`) & Archived Owner Listing (`O-01-D1`)
- **Problem:**
  1. `P-08-D1`: Clicking `Use displayed evidence revision` after a stale `evidenceRevision` conflict on `/coverage/:kind/:id/:area` leaves the form controller in `"Saving paused"` and throws `Uncaught Error: Resolve the current attempt or conflict before editing.` upon re-submitting `Record review`.
  2. `O-01-D1`: `GET /api/operator/owners?archiveState=archived|all&relationshipScope=all&propertyState=all` returns `items: []` for archived owners (like `[UI-TEST] B5 Disposal Owner`), making archived owners invisible in `/owners`.
- **Acceptance Criteria:**
  - `Use displayed evidence revision` clears the conflict lock so `Record review` submits cleanly with `0` uncaught exceptions, and `MaintenanceIssuesPreview` reflects current count accurately.
  - `/owners?state=archived&relationshipScope=all&propertyState=all` and `?state=all` list archived owners and link to `/owners/:id/overview` & `/owners/:id/details`.

---

## Batch 2 (`P1`) — Hosted Session, Recovery & Gate UX

### Slice 2.1 — Hosted Session Renewal & Security Panel (`G-09-D1`)
- **Problem:** Clicking `Renew sign-in` renders `Check sign-out status` (whose `POST /api/hosted/session/logout/check` returns `HTTP 500`) even when no sign-out occurred, fires `POST /api/hosted/session/logout` (`500`) if clicked after revoking another device, and leaves a **duplicate `<main>` element** in the DOM plus disabled `Sign out` buttons after clicking `Continue to workspace`.
- **Acceptance Criteria:**
  - `Renew sign-in` clears any stale sign-out state, never shows `Check sign-out status` unless a logout attempt actually entered an unknown state, unmounts the pause overlay cleanly on `Continue to workspace` (exactly `1` `<main>` in DOM), and keeps `Sign out` controls interactive.

### Slice 2.2 — Hosted Self-Service Recovery & Local-Test Step-Up (`S-06-D1..D7`)
- **Problem:**
  - Empty backup catalog returns `HTTP 500` on `GET /api/hosted/recovery/status`, hiding `Reconstruct catalog from off-host backup` (`S-06-D5`).
  - Incompatible (`eligible: false`) recovery points render as `"· compatible"` with `disabled: false` and can be pre-selected by `selected_point_id` (`S-06-D6`).
  - Switching recovery points does not clear the verification token field (`S-06-D7`); invalid step-up tokens display `"Recovery request could not be completed (signed_out)."` (`S-06-D4`).
  - `local-test` `/auth/start` ignores `recent_challenge`/`return_to` (`S-06-D2`), popup fails (`S-06-D1`), and `GET /__local__/step-up` returns `HTTP 500` (`S-06-D3`).
- **Acceptance Criteria:**
  - Empty catalog returns valid JSON status (`200`) so `Reconstruct catalog from off-host backup` renders and functions.
  - `eligible: false` points render disabled and clearly labeled `incompatible`, never pre-selected.
  - Point switching clears preview, checkbox, AND token input; step-up `401` renders a step-up-specific validation message rather than `(signed_out)`.
  - `local-test` `/__local__/step-up` (and `/auth/start?recent_challenge=...` in local test mode) mints a valid `RecentAuthGrant` cleanly (`200`/redirect) so `Confirm restore` + `Accept restored workspace` can execute end-to-end.

### Slice 2.3 — Hosted Workspace Gates (`G-07-D1`) & Local-Test Observability Extensions
- **Problem:** Non-ready workspace gates (`workspace_missing`, `workspace_busy`, `workspace_invalid`, `workspace_migration_required`) render local-CLI (`localWorkspacePath`) instructions and `recoveryActions: []` (no `Retry workspace check` button) in hosted mode.
- **Acceptance Criteria:**
  - Hosted non-ready gates display hosted guidance and expose `Retry workspace check`; add local-test controls/coverage if needed for `degradedModules` (`workspace-degraded-banner`) and `BlockedNavigation`.

---

## Batch 3 (`P1`) — Routing, Directory Filters, Search/Home & Inspection/Task UX

### Slice 3.1 — Property/Lease Routing, Search & Filter Hygiene (`P-03-D1..D2`, `P-01-D1..D2`, `P-02-D1..D2`, `G-02`)
- **Fixes:**
  - Redirect `/leases` -> `/leasing` cleanly instead of `HTTP 404` (`P-03-D1`).
  - Enforce `fromOn > throughOn` validation feedback on Property `/money` (`P-03-D2`).
  - Reset conflicting query params when switching `<PortfolioStatusSummary>` pills (`P-01-D1`) and wire `Find a property` input/Enter submission (`P-01-D2`).
  - Make `Create another property` on `portfolio.property.create` completion reset form state cleanly (`P-02-D1`), and keep client share `>100%` validation from triggering `PUT /api/operator/recovery/:id` `422` (`P-02-D2`).
  - In Global Search (`/search`), handle stale cursor revisions gracefully (`G-02` `409` reset banner) and avoid duplicating `sourceType`/`sourceId` in open drawer `href`s.

### Slice 3.2 — Home Urgent Task Sorting (`H-02-D1..D2`), Inspection Overlay (`L-08-D1..D2`) & Reminder Dismiss (`P2-TK-03-D1`)
- **Fixes:**
  - Include `Priority = Urgent` tasks due today (or overdue) in Home's prioritized `Urgent` callout and render `Urgent` badge (`H-02-D1`), and freeze the header item-count subtitle until `Show updated list` is clicked (`H-02-D2`).
  - Fix CSS positioning/layout of `"Save or cancel these edits before finalizing:"` `<aside>` on `/inspections/:id` so it never occludes Walkthrough inputs/buttons (`L-08-D1`), and humanize Acknowledgments role/timestamp (`L-08-D2`).
  - Allow dismissing `Acknowledged` task reminders (or allow deletion once acknowledged/resolved cleanly) so `Acknowledge -> Dismiss -> Delete task` is not permanently deadlocked (`P2-TK-03-D1`).

---

## Batch 4 (`P2`) — Money Edge Cases, Form Labels, Sort Order & Docs Sync

### Slice 4.1 — Money Workflow Fixes (`M-02-D1`, `M-03-D1..D2`, `M-06-D1`, `M-07-D1`, `M-10-D1`)
- Verify whether applying overpayment credit to an earlier open period (`Nov 1-7` `409` in `M-02-D1`) is intentional period ordering or a bug; clarify UI messaging if intentional.
- Resolve UI entry point vs spec mismatch for manual late-fee creation (`finance.late_fee_assessment.create` -> `"Unsupported Money command"`) and `H-06` `View all N late fees` (`M-03-D1`), and invalidate/refresh `Fee payments` status immediately after `finance.late_fee_receipt.void` (`M-03-D2`).
- Redirect (or render `Back to settlement`) after `finance.deposit_deduction.delete` (`M-06-D1`), populate property & payer names on `/money?tab=checks&status=scheduled` (`M-07-D1`), and fix click handler on `View approved refunds awaiting payment` (`M-10-D1`).

### Slice 4.2 — Entity Form UX, Field Labels & `<History>` Sort Order
- Fix `<History>` sort order to match `"Recorded changes, newest first."` (`PR-03-D2`, `PR-04-D1`).
- Preserve `?history=true` on post-submit `Back to provider` (`PR-03-D1`), avoid `404 GET /api/providers/:id` on `provider.designate` (`PR-02-D1`), deduplicate `"Preference"` `aria-label` (`PR-02-D3`), hide `Source name` initially when `Source kind` is `"Choose…"` (`PR-03-D3`), fix Official ID field validation labels (`PR-02-D2`, `T-02-D1`), and humanize raw `*_at_utc` / `_id` / `Task review token` / generic conflict-diff fields (`T-03`, `MT-05-D1..D5`, `P2-TK-01`, `P2-TK-05`, `P2-CF-01`).
- Fix `party.create` post-submit back link (`"Back to tenant"` -> `/parties?identity=:id`, `T-05-D1`) and add pre-submit role blocker on `party.archive` (`T-05-D2`).
- Align `G-01`/`G-03`/`G-05`/`G-06` polish (`Unfinished forms` numeric count badge, remove unused desktop `more-destinations` wording/duplicate node where sidebar replaces top nav, update 404 HTML `<title>` from `Easy Property Management` to `Stedana`).

### Slice 4.3 — Test Plan (`interaction-test-plan.md`) & Local-Test Sync
- Update [docs/ui/interaction-test-plan.md](../ui/interaction-test-plan.md) for verified structural updates (System appearance default + auto-save, Money 4 primary tabs + sub-tabs, Owner 7th `Details` tab, `View all openings`, `Property status`, `Remove follow-up date`, fixed client validation vs `outcome_unknown` fault trigger, and `pageSizeOverrides`).

---

## Validation Test Matrix (Across All Batches)

| Area | Verification Scope |
| --- | --- |
| **Happy paths** | All 76 `interaction-test-plan.md` IDs execute without `Blocked` routes (`MT-02..04` unblocked), including `Confirm restore` + `Accept restored workspace` (`S-06`). |
| **Invalid combinations** | Share `>100%`, `fromOn > throughOn`, empty Official ID labels, `eligible: false` recovery point disabled, invalid step-up token, `party.archive` with active roles, older-period rent credit application. |
| **Idempotency & retry** | `G-08` `reconcile`/`replay`/`Fix`/`Discard`, `S-01` `drop_after_commit` retry, `S-06` preview/point-switch token reset, `P-08` `evidenceRevision` conflict recovery without uncaught errors. |
| **Transaction rollback** | `lease.correct_start_date` retains atomic space status; rejected `party.archive`, `deposit_deduction.delete`, and `renew sign-in` leave consistent state and clean single `<main>` DOM. |
| **Persistence & schema validation** | `M-11` carry-over survives container restart; `?history=true` / `Unfinished forms` / `Fee payments` / `/owners?state=archived` query results persist across reloads with `0` unexpected `400`/`404`/`500` responses. |
| **Backup & restore** | `/api/hosted/recovery/status` empty-catalog catalog reconstruction + real/incompatible backup radio states + step-up restore on `local-test`. |
| **Query budget & pagination** | Zero `N+1` regressions or broken cursor `409` loops on `pageSizeOverrides` across Home collections, Search, Properties, Owners, Tenants, Leases, Maintenance, and Providers. |

---

## Implementation Checkpoint — 2026-12-15

All four remediation batches (Slices 1.1–4.3) are implemented and verified by focused backend tests, `ruff check` / `ruff format --check`, `scripts/check_module_complexity.py` (`Module findings {}`), and frontend `npm run lint` / `npm run format:check` / `npm run typecheck` (268 source files):

- **Batch 1 (`P0`):**
  - **Slice 1.1 (`L-03-D1`):** Restored superseded occupancy periods on forward `lease.correct_start_date`, allowed reversible/turnover predecessor adjustments in `leases/application/service.py`, added a Portfolio `effective_on` coverage invariant in `portfolio/application/source_timeline.py`, and fixed the pre-existing month-end date-dependent test in `test_leases.py` (`4` lease tests + `140` portfolio tests passing).
  - **Slice 1.2 (`P-08-D1`, `O-01-D1`):** Added `RecoveryController.reviewEvidenceRevision()` and `coverage-maintenance-issues` invalidation in `coverage.tsx`/`recovery.ts`; updated `SQLiteOwnerContextReader.owners` for `relationship_scope == "all"` so same-day replaced archived owners appear (`29` operator tests passing).
- **Batch 2 (`P1`):**
  - **Slice 2.1 (`G-09-D1`):** Cleared stale `other`-device sign-out state on renew/resume and restricted `<Page>` to `!active` in `managed-security.tsx` (eliminating duplicate `<main>` and disabled `Sign out` buttons).
  - **Slice 2.2 (`S-06-D1..D7`):** Fixed empty-catalog `ActionState` reason (`200 OK`), `eligible: false` selection/labeling, `step_up_invalid` `401` handling, radio-switch state reset, `local-test` `/auth/start?recent_challenge=...` routing, and `source_recent_challenges` query in `local_recovery.py` (`22` recovery/local-test tests passing).
  - **Slice 2.3 (`G-07-D1`):** Added hosted non-ready gate copy and `Retry workspace check` in `workspace-gate.tsx`, plus `recoveryActions` and `degradedModules` support in `local-test/test_controls.py`.
- **Batch 3 (`P1`):**
  - **Slice 3.1:** Added `"/leases"` to `ROOT_ROUTES`, immediate `fromOn > throughOn` validation on Property `/money`, competing status-pill reset and `Enter`-submit search in Properties, `resetCommand` remount on `Create another property`, recovery-draft `sharePercent` sanitization, and Search `409` reset banner + deduplicated space drawer `href`.
  - **Slice 3.2:** Added `"urgent"` task prioritization in `home_registry.py` & `tasks/infrastructure/attention_reader.py`, shared `useLiveAttentionHold` between `<DayHeading>` and `<LiveAttention>`, replaced bare `<aside>` with `.inspection-unsaved-banner` + humanized Acknowledgments, and enabled dismissing `acknowledged` task reminders to unlock deletion (`125` tasks tests + `67` Home tests passing).
- **Batch 4 (`P2`):**
  - **Slice 4.1:** Verified `M-02-D1` domain guards, invalidated `late-fee-assessment-detail` after `finance.late_fee_receipt.void`, added `Back to settlement` post-delete state for `finance.deposit_deduction.delete`, added loading labels on `ScheduledCheckQueue`, and fixed deposit account-view drill-down navigation.
  - **Slice 4.2:** Sorted `<History>` newest-first, preserved `?history=true` on `Back to provider`, avoided `404 GET /api/providers/:id`, deduplicated `"Provider preference"`, hid `sourceName` until `sourceKind === "other"`, humanized Official ID & `*_at_utc` labels, hid `taskReviewToken`, scoped conflict-diff `<Facts>`, fixed `owner_concern.*` / `party.create` back links, added `party.archive` role blocker, added `Unfinished forms` count badge, and updated 404 `<title>` to `Stedana` (`63` web-delivery/platform tests passing).
  - **Slice 4.3:** Synced [docs/ui/interaction-test-plan.md](../ui/interaction-test-plan.md) with all verified structural updates.
- **Live Container Re-Verification (`2026-12-15` Passes 1–4 against `http://localhost:18802/`):**
  - **Resolved (Verified Live — Pass 1):**
    - **`L-03-D1` / `MT-02-B1` / `M-01` / `M-04` / `M-11` / `MT-02..MT-04`:** Re-tested end-to-end across both deploys (`200 OK` on `/api/properties?status=active&pageSize=100` & `/api/spaces/:id/status`, zero `400`/`500` errors, all `MT-02..MT-04` workflows passed).
    - **`P-08-D1` & `O-01-D1`:** Coverage `Use displayed evidence revision` -> `Record review` succeeded (`200 OK`, `0` uncaught errors); `/owners?state=archived&relationshipScope=all&propertyState=all` returned 3 archived owners.
    - **`G-09-D1` & `G-07-D1` (`degradedModules`):** `Renew sign-in` omits `Check sign-out status` and returns to a clean single-`<main>` layout with enabled `Sign out` buttons; `workspace_missing` shows hosted guidance + `Retry workspace check` and `degradedModules` renders `div.workspace-degraded-banner`.
    - **`S-06-D1..D7`:** Empty-catalog `/api/hosted/recovery/status` (`200 OK`) + `Reconstruct catalog from off-host backup` (`200 OK`, 5 points imported), disabled `eligible: false` `"· incompatible schema"` point, point-switch clearing checkbox & token, step-up `401` message copy, and step-up minting (`Start fresh verification`, `/auth/start?recent_challenge=...`, `/__local__/step-up` -> `200 OK` & token auto-fill) all passed.
    - **`P-03-D1..D2`, `P-01-D1..D2`, `P-02-D1`, `G-06`, `H-02-D1..D2`, `PR-04-D1`:** `/leases` -> `/leasing`, Property `/money` reversed-date validation, status-pill reset & `Enter` search, `Create another property` reset, `<title>Page unavailable · Stedana</title>`, `Urgent` task prioritization & steady hold header count, and `<History>` newest-first all verified resolved.
  - **Resolved (Verified Live — Passes 2–4 Targeted Spot-Checks):**
    - **`S-06-D8..D10` (End-to-End `Confirm restore` -> `Sign in` -> Real DB Rollback -> `Accept restored workspace` — Pass 4):** Captured fresh backup `d2838bf5-a740-404e-82f2-57b35da1e26e` (`200 OK`, `captured_at: 2026-12-15T22:34:46.224Z`), created canary task `[UI-TEST-S06-P4] E2E Rollback Canary` (`208684a5-5acf-4707-aa4b-166a9c28bd13`, `POST /api/tasks -> 201`), ran `Preview restore` -> `Start fresh verification` -> **`Confirm restore`** (`POST /api/hosted/recovery/confirm -> 200 OK`, `operation_id: 307fcab2...`, `phase: "restored"`), reloaded `/settings` and completed `Sign in` -> `Continue to workspace` (`GET /api/hosted/session -> 200`, `GET /api/hosted/recovery/status -> 200`, `GET /api/hosted/recovery/operations/307fcab2... -> 200`, `phase: "switched"`, `targetBusinessRef: "incarnation-4"`), verified canary `208684a5` rolled back on `/tasks` (`0` matches before/after reload; `GET /api/tasks/208684a5... -> 404`: `"Current record unavailable: Task was not found."`), and clicked **`Accept restored workspace`** (`POST /api/hosted/recovery/accept -> 200 OK`, returning `/settings` to `✓ Protected`).
    - **`T-05` Pre-Submit Breadcrumb (Pass 4):** `/parties?workflow=party.create` (`200 OK`) top breadcrumb renders exact **`← Back to Contacts`** (`/parties`).
    - **`T-02-D1`, `PR-02-D2`, `M-10-D1` Hitbox (Pass 4):** Empty `tenant.create` and `provider.create` (`Add official ID`) `[role="alert"]` messages unwrap `party` and render `"Choose or enter display name."`, `"Choose or enter Official ID 1: document type."`, `"Choose or enter Official ID 1: last 4 characters."` (drafts discarded); clicking exact bounding-box center `(556, 557.390625)` of `View approved refunds awaiting payment` navigates directly to `accountView=refund_due`.
    - **`M-03-D2`, `L-08`, `MT-03` (Pass 3):** Voiding `USD 1.00` late-fee receipt `b629edbb` (`200`) and returning via **`← Back to Money`** without reload immediately updated BOTH `Remaining balance` (`USD 6.00`) AND `Fee payments` row to **`"Voided"`**; `"Before finalizing"` checklist on `bf1378a7` renders `"Sam Patel (Demo) · Co tenant"` and `"Alex Morgan (Demo) · Primary tenant"`; `Add another provider` (`c68708c5`) and `Create another task` (`1677169a`) both reset cleanly.
    - **`P2-TK-03-D1`, `G-03-D1`, `G-01` badge, `G-02`, `P-02-D2`, `M-06-D1`, `M-07-D1`, `MT-05-D1..D5`, `PR-02-D1`/`D3`, `PR-03-D1..D3`, `T-05-D1..D2` (Pass 2):** All verified live (`0` forms in `/settings/recovery` after Pass 4 cleanup).
  - **Remaining Open Findings:** None in this remediation plan (all targeted Batch 1–4 items and end-to-end `S-06` restore + acceptance verified fixed live across Passes 1–4; see [the updated 2026-12-14/15 report](../ui/interaction-test-results-2026-12-14.md)).
