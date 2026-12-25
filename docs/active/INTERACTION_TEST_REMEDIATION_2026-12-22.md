# UI Interaction Test Remediation Plan — 2026-12-22

**Source Findings Report:** [Live UI Interaction Test Results — 2026-12-22](../ui/live-interaction-test-results-2026-12-22.md)  
**Target Tested:** `https://demo-a.epmdemo.xyz/` (Live Hosted Operator Workspace)  
**Plan Executed:** [Comprehensive UI Interaction Test Plan](../ui/interaction-test-plan.md)  
**Status:** Code & test-plan fixes implemented in `e7ae0391` — awaiting live hosted revalidation on `https://demo-a.stedana.com/` before closing.

---

## Executive Summary

All live-compatible sections of `docs/ui/interaction-test-plan.md` were executed end-to-end against `https://demo-a.epmdemo.xyz/` (`G-01`–`G-09`, `S-01`–`S-06`, `H-01`–`H-07`, `PR-01`–`PR-04`, `T-01`–`T-05`, `P-01`–`P-08`, `O-01`–`O-03`, `L-01`–`L-09`, `M-01`–`M-11`, `MT-01`–`MT-05`, `P2-TK-01`–`P2-TK-05`, `P2-FL-01`–`P2-FL-03`, `P2-CF-01`). Core domain workflows, hosted recovery preview, Home vs. Reporting parity, and two-tab stale revision conflicts passed cleanly.

This plan prioritizes the **confirmed defects, product gaps, routing bugs, copy/formatting issues, and test-plan updates** into 4 cohesive batches.

---

## Batch 1 — High-Severity Functional, Security Header & Autosave Race Fixes

| Slice | Finding ID(s) | Scope & Fix | Acceptance Criteria |
| --- | --- | --- | --- |
| 1.1 | `L-08-D1` | **Fix hosted CSP header for evidence previews & media streaming** — allow `blob:` in `img-src` (`img-src 'self' data: blob:`) and add `media-src 'self'` so `InlineInspectionEvidence` photo previews, `InspectionPrint` photo previews, and audio/video `Range` playback work under the hosted CSP. | `Preview photo`, `InspectionPrint` `Include photo previews`, and `Play audio` / `Play video` render cleanly on `https://demo-a.epmdemo.xyz` with zero CSP console violations. |
| 1.2 | `T-03-D1`, `MT-05-D1` | **Eliminate autosave submit race (`"Workspace writes are unavailable."`)** — serialize or await the active draft-save/lease request in the shared saved-item/recovery hook (`saved-item-*.js`) before submitting, and keep latest field values instead of persisting stale input. | Rapidly editing + submitting on `party.contact.update`, `party.contact.archive`, and duplicate `owner_concern.create` while `"Unsaved changes"` / `"Saving unfinished form…"` is active succeeds with zero uncaught errors and saves the latest edited value. |
| 1.3 | `M-06-D1` | **Fix `"Back to settlement"` link after `finance.deposit_deduction.delete`** — pass `settlementId` rather than `depositAccountId` into the confirmation return link (`/money?record=settlement&id=<settlementId>`). | Clicking `"Back to settlement"` on `"Deduction removed"` loads the active draft settlement (HTTP `200`), never `"Settlement was not found."`. |
| 1.4 | `M-08-D1` | **Replace raw technical fields on `owner_rent_report.create` & `owner_rent_report.verify`** — replace `Amount minor` (cents) and raw UUID/idempotency inputs with USD currency input, entity pickers (owner, lease, expectation, receipt), add a page heading to `owner_rent_report.verify`, and allow `owner_rent_report.patch` to clear `Masked reference`. | Both workflows are usable without copying UUIDs or computing minor units; `owner_rent_report.verify` has an accessible heading; clearing `Masked reference` persists empty. |

---

## Batch 2 — Medium-Severity Logic, Routing & Recovery Bugs

| Slice | Finding ID(s) | Scope & Fix | Acceptance Criteria |
| --- | --- | --- | --- |
| 2.1 | `L-03-D1` | **Historical subsequent-lease signing after an ended lease** — allow signing a back-dated lease whose `occupancyStartsOn >= priorLease.firstVacantDay` (or provide an explicit review/override confirmation) when the prior vacancy is owned by an ended lease. | Signing a lease with `2026-11-22` after an ended lease (`firstVacantDay = 2026-11-17`) succeeds without forcing `occupancyStartsOn` to today. |
| 2.2 | `L-08-D2` | **Reconcile `earlyMoveOutOn` vs. Post-move-out `finalization-readiness`** — either treat `earlyMoveOutOn` as a valid move-out boundary or change the blocker text and link from `"Record actual move-out before finalizing."` (`#move-out`) to clearly instruct completing termination. | Users with `earlyMoveOutOn` recorded are never sent to a dead-end `"Record actual move-out"` link. |
| 2.3 | `M-03-D1` | **Stop spurious `"unknown outcome"` flash after HTTP `201` on late-fee writes** — clear/commit pending operation recovery state atomically before invalidating/refetching assessment queries on `POST /late-fee-policies` and `POST /late-fee-receipts`. | Saving a policy or late-fee receipt transitions directly to saved state without flashing `"Check committed outcome"`. |
| 2.4 | `M-03-D2` | **Fix allocation link on `record=late_fee_receipt`** — point `"Recorded receipt for this allocation"` to `record=late_fee_receipt&id=<id>` instead of `record=receipt&id=<id>`. | Clicking the link keeps the user on the late-fee receipt record view. |
| 2.5 | `P2-FL-03-D1` | **Fix resuming empty-file `file.upload` draft** — ensure selecting a valid file after resuming a draft saved with no file populates `Original name`/`Media type`/`Size bytes`/`Content sha256` and enables submission. | Empty-draft resume accepts a newly chosen valid PDF and submits cleanly. |
| 2.6 | `G-02-D1` | **Investigate HTTP `409` on Global Search cursor pagination** — reset/discard stale cursor parameters cleanly when `q` or `includeArchived` changes so paging does not trigger unexpected `409` responses. | Changing query / `includeArchived` and paging `Next`/`First` returns HTTP `200` with zero `409` errors. |
| 2.7 | `T-05-D1`, `L-02-D1` | **Eliminate avoidable HTTP `404` fetches** — stop calling `GET /api/tenants/:id` when opening `tenant.designate` for a non-tenant party, and gate `GET /api/leases/:id/security-deposit` on voided/no-deposit leases. | Zero `404` network requests when opening `Add tenant role`, voided leases, or pre-deposit signed leases. |
| 2.8 | `M-10-D1` | **Reset `throughOn` when switching Reporting `Period` away from reversed `Custom` dates** — switching to `This month to date` resets both `fromOn` and `throughOn` to the preset bounds. | Selecting `This month to date` after reversed `Custom` dates yields `2026-12-01`–`2026-12-22` and stays on `This month to date`. |
| 2.9 | `MT-02-D1`, `P2-TK-01-D1`, `H-03-D2` | **Fix self-linking Back breadcrumbs & dropped appointment hash** — fix `← Back to Maintenance` on `/maintenance/issues/:id` → `/maintenance`, `← Back to Tasks` on `/tasks/:id` → `/tasks`, and preserve `#appointment-<id>` when navigating from Home. | Both Back links return to their directory routes; Home appointment drill-down preserves `#appointment-<id>`. |

---

## Batch 3 — Low-Severity UX, Accessibility, Copy & Formatting Fixes

| Slice | Finding ID(s) | Scope & Fix |
| --- | --- | --- |
| 3.1 | `H-03-D1`, `T-03-D2`, `P-04-D1`, `M-03-D3` | Deduplicate `← Back to ...` links rendered on Home drill-downs (`/maintenance`, `/money`), `party.archive`, `tenant.profile.patch`, `Add suite`, `Correct occupancy`, `Edit name and identity`, `Remove contact details`, and `/money?tab=late_fees&leaseId=...`. |
| 3.2 | `L-06-D1`, `L-06-D2`, `G-08-D1`, `L-08-D3`, `T-03-D3` | Fix `Record rescission` confirmation heading (`"Termination request withdrawn"`), auto-open collapsed `Early termination requests (N)` `<details>` on `#lease-termination`, keep user on `/settings/recovery` with inline status when discarding a committed `Submission needs checking` card, resolve participant name in correction `Before finalizing` checklist, and refresh contact list immediately after archive. |
| 3.3 | `O-03-D1`, `M-04-D1`, `M-04-D2`, `MT-02-D2`, `P2-TK-01-D2`, `P2-TK-03-D2`, `M-09` | Fix `"Loading saved contact details details…"`, `"Deposit refunded · USD 0.00"` on Expense saved screen, `"Loading propertys…"`, empty `id=` href during issue load, empty `Requested change` fieldset on `task.start`, reminder URL param clarity (`reminderId` vs `target`), and premature `"Unsaved changes"` badge on `Edit expense category`. |
| 3.4 | `M-02-D1`, `M-05-D1`, `M-06-D2`, `M-07-D1`, `M-08-D2`, `M-10-D2`, `L-08-D4`, `MT-04-D1`, `P2-TK-04-D1`, `P2-TK-05-D1`, `G-02`, `H-07` | Humanize all raw enum strings (`Bank_transfer`, `Nsf fee`, `Returned ( n s f)`, `Needs_cleaning`, `Possible_tenant_damage`, `operator estimate`, `work_completed`, `scheduled`/`deposited`/`eligible`, `Sms`, `unprocessed`, `local_operator`, `missing pre move in inspection`); remove 7 trailing blank `<option>`s in Scheduled Checks `Payer` dropdown; filter `Previous cost record` by `Context kind`; fix pluralization (`1 matches`, `1 matching leasing openings`, `1 records`); display masked reference on approved refund cards. |
| 3.5 | `M-02-D2`, `M-03-D4`, `MT-02-D3`, `P2-TK-01-D3`, `P2-TK-03-D1`, `L-08`/`L-09` | Fix missing horizontal spacing / label border overlaps across Money, Maintenance, Tasks, Reminders, Inspections, Leasing, and Template Notes (`<label>` association); remove empty `<h1/>` placeholder inside `<main>`. |

---

## Batch 4 — Test Plan & Documentation Updates

- Update [docs/ui/interaction-test-plan.md](../ui/interaction-test-plan.md) with all plan deviations and newly discovered sub-components cataloged in the findings report (`Use system appearance` default, `Rental units`/`Conversations`/`Maintenance issues` labels, distinct discard confirm dialogs, `/coverage/owner/:id/maintenance` removal, `More items` Home pagination, combined `tenant.profile.patch`, `Remove follow-up date` button, browser-local `Appearance`/`Automatic refresh` vs. server-persisted `Navigation`, empty-draft `file.upload` resume, and `Submission needs checking` recovery group).

---

## Validation Test Matrix

| Validation Area | Covered Slices | Verification Approach |
| --- | --- | --- |
| Happy paths | `1.1`, `1.3`, `1.4`, `2.1`, `2.4`, `2.8`, `2.9` | Focused Playwright E2E + live hosted smoke verifying CSP media preview, deletion return link, owner report UI, back-dated lease signing, reporting preset reset, and Back links. |
| Invalid combinations | `1.4`, `2.2`, `2.5`, `3.4` | Unit + E2E for empty-file draft resume, `earlyMoveOutOn` blocker messaging, same-kind cost context filtering, and clearing `Masked reference`. |
| Idempotency & retry behavior | `1.2`, `2.3`, `3.2` | Focused Vitest/Playwright testing rapid submit during autosave, HTTP `201` late-fee state transition without spurious `"unknown outcome"`, and `Submission needs checking` discard. |
| Transaction rollback | `2.1`, `2.3` | Pytest verifying failed historical signing / late-fee write leaves DB unchanged. |
| Persistence / schema validation | `1.4`, `2.5` | Verify no DDL changes required; confirm persisted `purpose`, `maskedReference`, and `owner_rent_report` fields match contract. |
| Backup / restore | `M-11` | Confirm live deposit carry-over (`Lease A` ↔ `Lease A-Renewal`) continues passing reopen/backup/restore checks (already verified incidentally post-`502` on `2026-12-22`). |
| Query-budget / N+1 constraints | `2.6`, `2.7` | Confirm eliminating avoidable `404` fetches (`tenant.designate`, `security-deposit`) reduces request count and cursor resets avoid failed `409` retries. |

---

## Uncovered / Skipped Checks (Out of Scope for Live Pilot 0)

- **`G-07`, `G-08` (`outcome_unknown`), `G-10` (maintenance/epoch), `G-11`, `S-05` (26-file batch & `503`/`429` deferrals), `S-06` (destructive restore), `P2-FL-01` (server `413`/`415`/`422`/`429`/`503`/uncertain inspection upload), `P2-FL-02` (`503`/`409`/bounded R2 `Range` telemetry):** Require `EPM_LOCAL_TEST_CONTROLS=1` fault injection / local Docker stack (see [local-docker-test-stack.md](../hosting/operations/local-docker-test-stack.md)).
- **`S-07`:** Admin UI out of scope for this Operator-only pass.
- **`MT-03` Official ID gate & `avoidOverrideReason`:** Not triggered because all 21 active providers have Official IDs and none have `selectionStatus === "avoid"`.
- **`G-09` destructive sign-out:** Skipped to preserve live session (`Cancel` dialogs verified).
