# UI Interaction Test Remediation Plan — 2026-12-26

**Source Findings Report:** [Live UI Interaction Test Results — 2026-12-26](../ui/live-interaction-test-results-2026-12-26.md)  
**Prior Remediation Plan:** [UI Interaction Test Remediation Plan (2026-12-22)](INTERACTION_TEST_REMEDIATION_2026-12-22.md)  
**Target Tested:** `https://demo-a.epmdemo.xyz/` (Live Hosted Operator Workspace)  
**Plan Executed:** [Comprehensive UI Interaction Test Plan](../ui/interaction-test-plan.md)  
**Status:** Open — ready for prioritization and implementation.

---

## Executive Summary

All live-compatible sections of `docs/ui/interaction-test-plan.md` were re-executed end-to-end against `https://demo-a.epmdemo.xyz/` on `2026-12-26` (covering `G-01`–`G-06`, `G-09`, `S-01`–`S-06`, `SUB-01`–`SUB-02`, `H-01`–`H-07`, `PR-01`–`PR-04`, `T-01`–`T-05`, `P-01`–`P-08`, `O-01`–`O-03`, `L-01`–`L-09`, `M-01`–`M-10`, `MT-01`–`MT-05`, `P2-TK-01`–`P2-TK-05`, `P2-FL-01`–`P2-FL-03`, and `P2-CF-01`).

**Key validation outcome:** Nearly every `2026-12-22` High/Medium/Low defect is now **verified fixed** live — including CSP `blob:` photo preview / `206` audio / print previews (`L-08-D1`), autosave submit races (`T-03-D1`, `MT-05-D1`), settlement deletion return link (`M-06-D1`), owner rent report USD/picker forms (`M-08-D1`), `security-deposit` `404` (`L-02-D1`), late-fee recovery flash/links (`M-03-D1`–`D4`), reporting preset reset (`M-10-D1`), empty-draft upload resume (`P2-FL-03-D1`), and self-linking Back breadcrumbs.

This plan tracks the **remaining open / newly discovered defects** (1 Medium, 9 Low/minor, plus follow-up notes and test-plan updates) in 3 cohesive batches.

---

## Batch 1 — Medium Functional Fix & Residual Avoidable `404`s

| Slice | Finding ID(s) | Scope & Fix | Acceptance Criteria |
| --- | --- | --- | --- |
| 1.1 | `PR-03-D1` | **Clear `sourceName` when editing a reputation link away from `Other`** — in the reputation-link edit payload builder, explicitly send `sourceName: null` whenever `sourceKind !== "other"` (instead of omitting the field). | Editing an `Other` reputation link (`sourceName` previously populated) to `Google` sends `sourceName: null`, returns HTTP `200`, and persists no `sourceName`. |
| 1.2 | `T-05-D1` *(Still Open)* | **Stop avoidable `GET /api/tenants/:id -> 404` on `tenant.designate`** — skip fetching existing tenant profile state when opening `Add tenant role` (`tenant.designate`) for a party lacking the tenant role. | Opening `Add tenant role` from `/parties?identity=<owner-id>` emits zero `404` requests. |
| 1.3 | `L-02-D2` | **Stop avoidable `GET /api/leases/:id/rent-coverage -> 404` on voided drafts** — gate the `rent-coverage` query on non-voided / executed leases (matching the `security-deposit` query fix from `L-02-D1`). | Opening a voided draft lease detail page emits zero `404` requests. |

---

## Batch 2 — Routing Safety & Layout Polish

| Slice | Finding ID(s) | Scope & Fix | Acceptance Criteria |
| --- | --- | --- | --- |
| 2.1 | `L-09-D1` | **Guard unknown workflow query keys against crashing React Router** — handle unrecognized `?workflow=` keys (e.g., `/leasing?workflow=inspection.template.archive&target=...`) with a graceful `Page unavailable` / invalid-workflow fallback instead of dereferencing `undefined.sourceKind`. | Direct navigation to an invalid `?workflow=` value renders a safe fallback with a working back link and zero uncaught exceptions. |
| 2.2 | `PR-03-D2` | **Resolve `/providers/:id/work-history` hang** — either render the `Work history` section, redirect to `/providers/:id/details`, or return HTTP `404` `Page unavailable · Stedana` instead of leaving the SPA shell stuck on `"Loading page…"`. | Direct navigation to `/providers/:id/work-history` settles cleanly (redirect, render, or `404`). |
| 2.3 | `G-05-D1` | **Keep sidebar footer links within viewport at tablet widths** — adjust sidebar vertical flex/sticky/compact spacing at `768px–1024px` so `Settings`, `Send feedback`, and `Request invite` stay reachable inside `768px–1024px` heights (both collapsed rail and expanded drawer). | At `768x1024`, `817x835`, and `1024x768`, all 3 footer links fit within viewport height (`bottom <= innerHeight`) or scroll cleanly inside a dedicated sidebar scroll container without pushing below the fold. |
| 2.4 | `P2-TK-05-D1` *(post-supersede)* | **Navigate or show completion card after `intake.source.supersede`** — after successful supersede, show a completion card linking to the replacement source (or navigate to it) instead of remaining on the form with `"This source cannot accept new operator changes. Its original attempt can still be recovered."`. | Submitting `intake.source.supersede` presents a clear completion state with a direct link to the replacement source. |

---

## Batch 3 — Copy, Dropdown Hygiene & Test Plan Updates

| Slice | Finding ID(s) | Scope & Fix | Acceptance Criteria |
| --- | --- | --- | --- |
| 3.1 | `M-06-D2` | **Fix `Delete settlement deduction` confirmation & draft card copy** — replace `"Confirm removal of this Lease participant."` with deduction-specific confirmation copy; capitalize `"Category: Cleaning"` and drop trailing `"· ."` on `"Missing evidence"`. | Deletion dialog and draft deduction card accurately describe a settlement deduction with clean formatting. |
| 3.2 | `M-07-D1` *(Partially Open)* | **Remove 7 blank `<option>` elements in `Scheduled checks` `Payer` `<select>`** — filter out unnamed/empty payer options before rendering the filter dropdown. | Every `<option>` in the `Payer` filter `<select>` renders a non-empty readable name (plus the default `All payers` option). |
| 3.3 | `M-08-D2` | **Hide and clear `Payment method details` (`otherPaymentMethodNote`) on `owner_rent_report.create` when leaving `Other`** — preserve `maskedReference` while hiding/clearing `otherPaymentMethodNote` whenever `paymentMethodKind !== "other"`. | Switching `Payment method` from `Other` to `Check` preserves `Masked reference`, hides `Payment method details`, and omits/clears `otherPaymentMethodNote`. |
| 3.4 | `P2-TK-04-D1` *(Still Open)*, `P2-TK-05-D1` | **Standardize `"SMS"` casing & Retained Source chip copy** — render `"SMS"` (not `"Sms"`) in Conversations `Channel` filter, cards, detail badge, and `SourceDetail`; render `"Retained source"` (not `"Retained source ( intake source )"`) on prefill chip. | `"SMS"` casing and `"Retained source"` labels are consistent across Conversations and Retained Sources. |
| 3.5 | Minor notes & `interaction-test-plan.md` | Review non-defect notes (`G-03-N1` brief resume-lock flicker, `S-02-N1` `Money`/`Maintenance` moving into `More` on customization, `S-06` `minlength` attribute, `H-02` passive live-update hold behavior, `/conversations` `<main>` Back link, `L-08-N1` brief stale notes/`Unfinished forms (1)` after patch, `M-02` completion labels `"Nsf returned"`/`"Nsf fee"`, `M-03-N1` `Waive late fees at lease level` visibility on `Lease A`, `MT-01-N1` `Test Plaza` `spaceId` reveal) and update [interaction-test-plan.md](../ui/interaction-test-plan.md) for `UI-MOBILE-01` bottom bar + `More` modal (replacing `<details class="narrow-nav">`), `SUB-002` `Measured <timestamp>` copy, and inline `Work history` on `/providers/:id/details`. | Minor notes triaged and test plan reflects current shipped UI. |

---

## Validation Test Matrix

| Validation Area | Covered Slices | Verification Approach |
| --- | --- | --- |
| Happy paths | `1.1`, `2.2`, `2.3`, `2.4`, `3.1`, `3.2`, `3.3`, `3.4` | Focused Vitest/Playwright tests + live hosted verification confirming reputation link update (`200`), sidebar footer bounds across `768`/`817`/`1024`/`1280`, post-supersede completion screen, clean payer dropdown, and `"SMS"` casing. |
| Invalid combinations | `1.1`, `2.1`, `3.3` | Unit/E2E verifying `Other` → `Google` clears `sourceName`, `Other` → `Check` hides/clears `otherPaymentMethodNote`, and unknown `?workflow=` falls back safely without crashing. |
| Idempotency & retry behavior | `1.1`, `2.4` | Verify repeated/recovered `PATCH` on reputation links and `intake.source.supersede` submit cleanly once (also retain recovery coverage seen in `OPS-N1`). |
| Transaction rollback | `1.1` | Verify rejected reputation link `PATCH` leaves stored `sourceKind`/`sourceName` unchanged. |
| Persistence / schema validation | `1.1`, `3.3` | Confirm zero DDL changes required; persisted `sourceName` and `otherPaymentMethodNote` clear to `null` as expected. |
| Backup / restore | `M-11` | Existing carry-over (`d0987289-...`) created cleanly; run container restart & restore verification in local Docker / staging maintenance window. |
| Query-budget / N+1 constraints | `1.2`, `1.3` | Confirm zero avoidable `404` fetches when opening `tenant.designate` and voided draft leases. |

---

## Uncovered / Skipped Checks (Out of Scope for Live Pilot 0)

- **`G-07`, `G-08` (`outcome_unknown`), `G-10` (maintenance/epoch), `G-11`, `S-01` (`drop_after_commit`), `S-05` (26-file batch & `503`/`429` deferrals), `P2-FL-01` (direct-API `413`/`415`/`422`, `429`/`503`, uncertain inspection upload), `P2-FL-02` (`503`/`409` outage/quarantine & `>1 MiB` R2 `Range` telemetry):** Require `EPM_LOCAL_TEST_CONTROLS=1` fault injection / local Docker stack (skipped per user confirmation).
- **`S-06` destructive confirm restore & `G-09` destructive sign-out:** Skipped per user confirmation to preserve live environment/session.
- **`S-07` (`[Admin Hosted]`):** Out of scope per user confirmation.
- **`M-11` container restart:** Carry-over fixture created (`d0987289-...`); restart skipped on live hosted environment.
- **`MT-03` Official ID gate / `avoidOverrideReason` & `H-06`/`M-03` synthetic late-fee payment/combined receipt:** Dataset had no `avoid`/ID-missing provider and seeded `Spruce House` was kept unmutated (`Lease E` Ended returned `400` on rent preview).
- **`SUB-01` standalone comparison & `SUB-03`–`SUB-13`:** Not applicable / planned on hosted Pilot workspace (`SUB-01` hosted Pilot and `SUB-02` verified live).
