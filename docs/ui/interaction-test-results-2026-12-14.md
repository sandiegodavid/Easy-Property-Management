# Live UI Interaction Test Results — 2026-12-14

**Target:** `http://localhost:18802/` (local Docker hosted demo environment with `EPM_LOCAL_TEST_CONTROLS=1`)  
**Plan:** [Comprehensive UI Interaction Test Plan](interaction-test-plan.md)  
**Remediation Plan:** [UI Interaction Test Remediation Plan (2026-12-14)](../active/INTERACTION_TEST_REMEDIATION_2026-12-14.md)

## Environment, Baseline & Observability

- **Run Date:** 2026-12-14
- **Mode:** Local Docker Hosted (`Demo workspace connected. Backups are managed by the administrator.`)
- **Baseline Observations:**
  - Redirects `/` -> `/home?horizonDays=7&fromOn=2026-12-01&throughOn=2026-12-14`.
  - Appearance defaults to `Use system appearance` (`data-theme="light"`).
  - Home baseline (`2026-12-14`): `Needs action` = `55 items` (`2 urgent`, `2 undated tasks needing review`), `Calendar and appointments` = `3 items`, `Information review` = `21 items`, `Money snapshot` = Operating receipts `USD 25,405.01` (`USD 25,325.01 rent · USD 80.00 late fees`), Net expenses `USD 13,958.75`, Security deposit obligations `USD 18,750.00`, `Inventory` = `Vacant rental units 7`, `Unknown occupancy 0`.
  - `/settings/recovery` started with **2 pre-existing `Information review` drafts** (saved `Dec 14, 2026, 9:22 AM` and `9:23 AM`); these were left untouched during cleanup.

## Pass / Fail Matrix

| ID | Area / Interaction | Scope | Result | Defects / Deviations / Notes |
| --- | --- | --- | --- | --- |
| G-01 | Landing, Branding & Sidebar Footer | All | Pass | Stedana logo, 9 tabs, footer links, status block, & **2026-12-15 Retest:** `Unfinished forms` numeric count badge works (`"1 unfinished forms"` minor grammar note) |
| G-02 | Keyboard Shortcut & Global Search | All | Partial | Shortcuts (`Meta+k`/`Ctrl+k`), 1-char prompt, 8 groups, `Rental unit details` drawer, pagination, archive toggle, Back/Forward pass; initial run `HTTP 409` on `ownersCursor` reload & duplicate drawer `href` params (Batch 3 fix not spot-checked) |
| G-03 | Auto-Save & Unfinished Forms Recovery | All | Partial | Auto-save, no blocking dialog, Recovery resume, & Discard work on `tenant.create`; **2026-12-15 Regression (`G-03-D1`):** `Save and close` on `task.reminder.add` crashes `/settings/recovery` redirect with `TypeError` (`reading 'some'`), and `Discard changes` navigates away without deleting `ea07be73` |
| G-04 | Theme Persistence | All | Pass | `Use system appearance` default (differs from plan Section 1 `Light`), auto-saves without clicking `Save preferences`, persists `Dark`/`Light` across reload |
| G-05 | Responsive Narrow Nav & Desktop Overflow | All | Partial | `375x812` `narrow-nav` & 0 horizontal overflow pass; **Deviation:** desktop `<details class="more-destinations">More</details>` hidden at narrow widths (`960`–`768px`) because nav is a vertical sidebar |
| G-06 | Invalid Route & Capability Fallbacks | All | Pass | All 3 routes return HTTP `404` with `Page unavailable` and working `Return Home`; **2026-12-15 Retest:** `<title>` updated to `Page unavailable · Stedana` |
| G-07 | Workspace Gate & Refetch Preservation | All | Partial | All 4 non-ready gates + `503 maintenance_in_progress`; **2026-12-15 Retest (`G-07-D1` FIXED + `degradedModules`):** `workspace_missing` renders hosted copy (`"Your hosted workspace could not be found."`) & working `Retry workspace check`, plus `div.workspace-degraded-banner` (`read_only`) verified; mounted-form `/api/operator/bootstrap` refetch not triggered |
| G-08 | Generic Command Stale Revision & `outcome_unknown` | All | Pass | Two-tab stale revision conflict (`P2-CF-01`) and all `outcome_unknown` controls via `drop_after_commit` (`View submitted information`, `Check submission` reconcile, `Fix and continue` confirm, `Discard changes` confirm, idempotent `Retry same submission` -> `201`) pass |
| G-09 | Managed Hosted Session & Security Panel | `[Managed Hosted]` | Pass | Security toggle, `GET /api/hosted/sessions`, device revocation, Cancel dialogs & **2026-12-15 Retest (`G-09-D1` FIXED):** `Renew sign-in` omits `Check sign-out status` and returns cleanly to single `<main>` with enabled `Sign out` buttons |
| G-10 | Hosted Maintenance Banner, Runtime Epoch & Edit Lock | `[Hosted]` | Pass | Verified multi-tab `<RecoveryNavigation>` edit lock, `announced` maintenance banner (`in_progress` blocks bootstrap `503`), `/api/operator/changes` `503` stale-data banner + recovery clear, and `bumpRuntimeEpoch` paused-editing gate |
| G-11 | Read-Only Workspace & Preferences Unavailable Banners | `[Hosted]` | Pass | Verified both banners and disabled/hidden write controls across `/home`, `/properties`, `/tenants`, `/settings`, `/settings/recovery`; minor inconsistency noted |
| H-01 | Home Filters & URL Sync | All | Pass | Property, horizon (`7`/`30`/`90`), `Money period from`/`through`, `Filters (N)` badge, and `Clear filters` all sync cleanly |
| H-02 | Manual Refresh & Live-Update Hold | All | Pass | **2026-12-15 Retest (`H-02-D1..D2` FIXED):** `Urgent` task due today sorts to top with `Urgent` + `Due Today` badges; header count stays frozen during `Refresh` hold |
| H-03 | Work Queue Sub-tabs, Keyboard Nav & Urgent Split | All | Partial | Mouse & keyboard (`ArrowLeft`/`ArrowRight`/`Home`/`End`), `Urgent` issues, `Needs review` jump, concern `View follow-up task`, `Conversations`/`Tasks`, filter preservation pass; **Deviations:** rows are whole-card links (no `"Review issue"`/`"Record payment"`/`"View"` sub-links); duplicate `← Back to Home` links on `/maintenance` & `/money` |
| H-04 | Full Collection Drill-downs & 409 Continuation | All | Pass | All 5 collections, filters, page size (`5`), cursor pagination, and `409` continuation recovery (`Refresh collection`, not `Restart collection`) pass |
| H-05 | Money Snapshot & Inventory Links | All | Pass | All 3 Money Snapshot tiles (with rent/late-fee breakdown), `View reports`, and all 4 Inventory links pass |
| H-06 | Unpaid Late-Fee Action Rows | All | Partial | `Overdue rent`, `Unpaid late fees`, `Total due`, `Review late fee · ...`, and partial `USD 25` receipt -> live Home balance update + void pass; `View all N late fees` (`#rent-period-late-fees`) untested (no multi-fee period in demo data) |
| H-07 | Home Inventory Sub-views | All | Pass | All 4 `occupancy` modes (`vacant`/`unknown`/`scheduled`/`opening`), `Show all properties`, `Next inventory page` + `Restart inventory` (tested with `pageSize=2`), `#rental-:spaceId` deep links, and contextual back link (`← Back to Properties` vs `Return Home`) pass |
| P-01 | Portfolio Status Pills, Filters & Pagination | All | Pass | **2026-12-15 Retest (`P-01-D1..D2` FIXED):** competing pills reset old params & `Find a property` + `Enter` filters cleanly; `<CoveragePreview>`, `About availability`, `Load more properties`, `Next/Previous page`, `View all openings` pass |
| P-02 | Create Property — Single-Unit & Multi-Suite | All | Partial | Type switching, suites, time zone, `OwnershipFields`, & **2026-12-15 Retest (`P-02-D1` FIXED):** `Create another property` resets form cleanly (`P-02-D2` `>100%` `422` not re-spotchecked) |
| P-03 | Property Workspace Sub-tabs (all 6) | All | Pass | **2026-12-15 Retest (`P-03-D1..D2` FIXED):** `/leases` redirects to `/leasing` (`200`), Property `/money` displays `"Money from must be on or before Money through."` |
| P-04 | Suites / Units CRUD & Archive Blockers | All | Pass | Add/Edit/Archive/Restore suite, last-active-suite blocker (`Suite 101`), and leased-unit blocker all pass |
| P-05 | Occupancy & Availability Lifecycle + Scheduled Transitions | All | Pass | `Set occupancy`, `Update`/`Correct`, live `"After saving:..."` preview, latest-only scheduled edit/cancel, lease-owned guard pass; minor label `View rental` vs `Back to property` |
| P-06 | Property Edit, Ownership Replacement & Scheduled Ownership | All | Pass | `Edit property`, `Keep my edits`/`Use owners recorded for this date` diff prompt, `Reschedule`/`Cancel` scheduled ownership pass |
| P-07 | Property Archive Blockers & Restore | All | Pass | Active-lease blocker on `Maple House`, owner-concern blocker + dismiss, archive, `/properties?state=archived`, restore & re-archive pass |
| P-08 | Information Review / Coverage Editor | All | Partial | **2026-12-15 Retest (`P-08-D1` FIXED):** `Use displayed evidence revision` -> `Record review` returns `200 OK` with `0` console errors; `Tab` autofill, presets, `Earlier reviews (N)` pass (`P-08-D2` not re-spotchecked) |
| O-01 | Owner Directory Filters, Auto-Scope Switch & Links | All | Pass | **2026-12-15 Retest (`O-01-D1` FIXED):** `/owners?state=archived&relationshipScope=all&propertyState=all` lists 3 archived owners; labels `Status`/`Property status`, `Next/Previous page` pass |
| O-02 | Owner Workspace Sub-tabs | All | Pass | Verified **7 tabs** (`overview`, `properties`, `leases`, `money`, `maintenance`, `conversations`, **`details`** — `details` renders `<OwnerDetails>`, does NOT redirect to `overview`); minor: no separate `Ownership history` heading |
| O-03 | Owner Contacts, Identity Edit & Archive Blocker | All | Pass | Identity edit, `<ContactList>` add/edit/primary-guard (`409`)/make-primary/remove/restore, `<section aria-label="Owner archive status">` (not `<details>`), archived-property current-owner blocker, archive/restore pass |
| T-01 | Tenant Default Roster, Search & Pagination | All | Pass | Roster (12 seeded + 4 pre-existing), 1-char prompt, `>=2` char (`Ma`), `Include archived tenants`, `Clear filters` pass (total 16 <= 20/page; pagination checked in low-volume sweep) |
| T-02 | Create Tenant & Duplicate Confirmation | All | Partial | Empty validation, duplicate gate (`Alex Morgan`), creation (`[UI-TEST] Jordan Avery B4`) pass; **Defect (`T-02-D1`):** Official ID validation leaks raw tokens (`official ids 1 · document type`, `official ids 1 · last four`) |
| T-03 | Edit Tenant, Official IDs & Contacts | All | Partial | Name edit, `<ContactList>` add/edit/make-primary/primary-guard (`409`)/archive/restore, profile/Official ID patch, quick links, archived edit-hide pass; minor label (`Preferred contact method id`) & combined `tenant.profile.patch` workflow |
| T-04 | Tenant Archive Blocker & Restore | All | Pass | Active-lease blocker on `Alex Morgan (Demo)` (disabled submit + link); unlinked `[UI-TEST]` archive/hide/show-archived/restore pass |
| T-05 | Shared Parties Multi-Role Reuse (`/parties`) | All | Partial | `/parties`->`/tenants`, `GET /api/tenants/:id` zero `404`s, `party.create` + Tenant/Provider designation + shared contact reuse pass; **Defects (`T-05-D1..D2`):** post-submit `party.create` shows wrong `"Back to tenant"` -> `/tenants`; `party.archive` lacks pre-submit role blocker and returns unguarded `409` |
| L-01 | Lease Directory, Grouping, Filters & 409 Continuation | All | Pass | Grouping (`Drafts`/`Signed`/`Past & void`), all 5 `status` grids, `spaceId` multi-unit guard, `LeaseNamePicker`, `due=yes`, empty states, `25/page` pagination (`Showing 26-26`), and `/leasing?inspectionWork=yes` pass (`More properties` hidden at `18 < 25` properties) |
| L-02 | Draft Lease Lifecycle, Signing Readiness & Utilities | All | Pass | Hidden signed-only sections, `endsOn < startsOn`, rent/deposit/interest terms, `utilities` reload persistence, participant add/edit/remove, Official ID/Business blockers, `DraftRentalReview` overlap warning pass |
| L-03 | Lease Signing, Historical Signing & Start-Date Correction / Void | All | Pass | Signing, `historicalSigning`, `lease.void`, replacement lease, `Voided successors` & **2026-12-15 Retest:** `L-03-D1` **FIXED** (`Suite 102` / `ef3da813` repaired + fresh forward `lease.correct_start_date` `7cc4ad7f` keeps `/api/spaces/:id/status` `200`, `/api/properties/:id` `200`, and voids cleanly) |
| L-04 | Signed Lease Operating Notes, Rent Schedule, Credits & Statement | All | Pass | Operating note + supersede, `Set up rent schedule` + `Update rent schedule` hidden, deposit receipt, `LeaseRentStatement`, `LeaseLevelWaiverPanel`, `Corrections & voiding` blockers, all 9 sub-routes (`200`), header quick links pass |
| L-05 | Renewal Options, Renewal Draft & Deposit Carry-Over | All | Pass | `#lease-renewals`, Add/Edit/Decide/Correct decision, `Create renewal draft`, `Renewal occupancy review`, sign successor, `RenewalMoneyReview`, `RenewalDepositCarryOver` (`USD 1,000.00` carried over) pass |
| L-06 | Move-Out, Early Termination Cases & Hash Anchors | All | Pass | Hash auto-open (`#move-out`/`#lease-renewals`/`#condition-reports`), Case decline collapse, accept->replacement->withdraw->rescind, `Complete termination`, `Correct move-out`, `LeaseExitRentReview`, `Record early move-out`, `Record lease end` pass |
| L-07 | Lease Documents & Condition Report Creation | All | Pass | Upload, download, metadata/history, pre/post condition report start/`"Resume…"`/`"View finalized…"`, `/leasing?inspectionWork=yes` pass |
| L-08 | Inspection Walkthrough, Observations, Corrections & Comparison | All | Partial | Areas/filters/`sessionStorage`, two-tab `409` field conflict, evidence attach/archive, acknowledge, finalize + `timingExceptionReason`, Print/Handoff, corrections + Abandon, comparison review pass; **Defects (`L-08-D1..D2`):** inline edit `"Save or cancel..."` `<aside>` occludes Walkthrough inputs/buttons (`ELEMENT_OCCLUDED`); Acknowledgments prints raw `Primary_tenant` & ISO timestamp |
| L-09 | Inspection Templates (`/leasing?templates=true`) | All | Pass | Search, `Applies to`, `Include archived`, Create, Duplicate (`&copy=`), Edit, Archive, Restore, `← Back to Leasing`, checklist preview pass |
| M-01 | `Rent` Tab, Grouped Lists & Payment Lookup | All | Pass | 4 primary tabs + Rent sub-tabs, `?tab=receipts` redirect, 5/page grouping, lookup, filters (`status=voided` disables timeliness), hygiene, `RentScheduleCheck` & **2026-12-15 Retest:** `[UI-TEST] B5 Office Suites` space picker loads `200 OK` (`L-03-D1` resolved) |
| M-02 | Rent Expectation, Receipts, Adjustments & NSF Return | All | Partial | Unallocated validation, partial/multi-period/overpayment credit (`LeaseRentCredit`), void & replace, NSF return, timeliness review, adjustment create/void, expectation void pass; **Finding (`M-02-D1`):** applying credit to older period (`Nov 1-7`) returns `409` while newer (`Nov 15-21`) returns `201` |
| M-03 | `Late fees` Tab — Policies, Assessments, Waivers & Combined Receipts | All | Partial | `useAutoLateFeeSync`, `NightlyLateFeeStatus` (unavailable), all 4 formulas/3 bases + void, breakdown, partial waive, assessment void, lease waiver/revoke, multi-fee & combined receipts pass; **Defects (`M-03-D1..D2`):** manual `finance.late_fee_assessment.create` (`"Unsupported Money command"`) & `H-06` `>=2` fee branch unattainable in UI; voided receipt `Fee payments` shows stale `"Applied"` until reload |
| M-04 | `Expenses` Tab, Duplicate Review, Refunds & Replacements | All | Pass | All filters, `leaseId` scope, empty validation, `openExpenseSetup` draft preservation, duplicate review, categoryChangeReason, refund/void/replace (`Void expense` hidden while active refund), upload + `?file=:id` (`FileMetadata`) + archive, task create, void/replace & **2026-12-15 Retest:** unfiltered `finance.expense.create` loads 17 active properties `200 OK` |
| M-05 | `Deposits` Tab, Account Creation, Receipts & NSF | All | Pass | `DepositQueue` filters/shortcuts, `DepositLeasePicker`, account create, receipt create/overage/void/replace, inline NSF, `DepositTimeline`, `Voided payment history (2)` pass |
| M-06 | Deposit Settlement Lifecycle, Interest Calculator, Notice/Dispute & Statement | All | Partial | `create`/`create_for_lease`, patch, deduction/source/evidence, `Deduct block approval`, Simple interest calculator + `Clear` + override reason, `approvalFingerprint`, partial/void/replace refunds, Delivery/Notice/Dispute, complete, `DepositStatement`, void/replace pass; **Defect (`M-06-D1`):** `deposit_deduction.delete` leaves error `"This child does not belong..."` instead of redirecting |
| M-07 | `Scheduled checks` Tab | All | Partial | All filters, create, Home `Upcoming` task + reminder -> `void` dismiss/cancel sync, `deposit` -> `return` -> `replace` lineage, `"Link existing receipt"` pass; **Defect (`M-07-D1`):** `status=scheduled` cards render `"Property name unavailable"` / `"Payer name unavailable"` |
| M-08 | `Owner reports` Tab & Verify Modes | All | Pass | Filters, paymentMethod preservation, patch, evidence blocker (`evidenceCount=0`), upload, Create-new vs Explicit-adopt modes (`409` non-replacement guard), reject + archive evidence + correction report pass |
| M-09 | `Expense categories` Tab | All | Pass | Create (`[UI-TEST] Testing Fees`), `record=category`, patch, archive, restore pass |
| M-10 | `Reports` Tab & Drill-Downs | All | Partial | MTD Home parity (`USD 25,905.01` / `14,091.75` / `19,920.00`), optgroups, presets/reversed-date validation, `propertyState`/`ownerId`/`leaseId`, `income`/`deposits`/`outstanding` drill-downs, `409` staleness banner (`Restart reporting...`) pass; **Defect (`M-10-D1`):** `View approved refunds awaiting payment` click is a no-op |
| M-11 | Deposit Carry-Over Restart Regression | All | Pass | Captured backup (`8f176e77...`), restarted `epm-local-operator`, workspace reopened `200 OK` (no `HostedConfigurationError`); `eab30744` & `9482c380` deposit carry-over balances match pre-restart (`USD 1,000.00` out / in); `/settings` shows `Protected`; **2026-12-15 Retest:** `eab30744` loads `200 OK` without incidental `400` |
| MT-01 | `Issues` Filters, Sorting & Pagination | All | Pass | All 4 statuses checked by default, `propertyId`/`spaceId`/`category`/`priority`/`sortBy`/`search`, `More filters` (`Load more contacts` 51->58), `Clear filters`, `pageSize=25` pass |
| MT-02 | Report Issue, Status Transitions & Reporter Correction | All | Pass | **2026-12-15 Retest (unblocked):** unfiltered & scoped `maintenance.issue.create` (`200 OK`), `categoryDetail` clear on switch (no `500`), `Show archived identities` + `historicalSelectionReason` on `maintenance.reporter.correct` (`409` non-backdated guard), `/maintenance?record=issue` & `/maintenance/issues/:id`, `Start work`/`Return to open`/`patch`/`resolve`/`reopen`/`cancel` all pass |
| MT-03 | Quotes, Provider Assignment, Official ID Gate & Avoided Override | All | Pass | **2026-12-15 Retest:** quotes create/withdraw/decline/replace (`409` provider change guard)/file attach, Official ID gate (`Add official ID` link), `avoidOverrideReason` (`409`/confirm), `Assign this quote`, `Reassign provider`, `End assignment` pass |
| MT-04 | Appointments, Cost Context, Linked Expenses & Work Journal | All | Pass | **2026-12-15 Retest:** appointments create/reschedule/Home sync/complete/cancel, cost context + variance, BOTH `Link existing expense` & `Record & link new payment` -> void/replace expense -> `"Review replacement link"` transfer, `work_journal` (`provider_report`/`work_completed`/`Correct`/terminal `historicalEntryConfirmed`), follow-up task, `communication.create`, `file.upload`/`link.archive` pass |
| MT-05 | `Owner concerns` Directory & Lifecycle | All | Partial | Directory filters, date-order guard, duplicate `409` (`Keep as a separate concern`), `patch`/`in_progress`/`open`/`follow_up`, `task_review_required` 2-tab review, `resolved`, `dismissed` + `"Correct dismissed concern context"`, `Link`/`UnlinkConcernConversation`, `file.upload`/`link.archive` pass; **Defects (`MT-05-D1..D5`):** raw `Task review token` input, raw `Resolved/Dismissed at utc` labels, wrong generic template rows in `Review latest concern`, predecessor back-link on replacement, `Back to task` on follow-up receipt |
| PR-01 | Provider Directory Filters & Pagination | All | Pass | Search, Preference (`Preferred`/`No preference`/`Avoid`), Category, `More filters (N)` (all fields), `Clear filters`, `Manage provider categories` pass (`25` <= 50/page; pagination checked in low-volume sweep) |
| PR-02 | Create, Edit, Duplicate Check, Official IDs & Archive/Restore | All | Partial | IdentityPicker, type/preference reason, duplicate gate, Official ID password input + mask/reveal, Follow-ups, `party.archive` restore guard (`"Restore this contact first."`) pass; **Defects (`PR-02-D1..D3`):** `404 GET /api/providers/:id` on `provider.designate`; raw Official ID validation tokens; duplicate `"Preference"` `aria-label` |
| PR-03 | Provider Categories & Sub-record Lifecycles | All | Partial | Category assign/remove/restore + archived catalog `Restore catalog category`, all 5 child sections CRUD/archive/restore, `Work history` pass; **Defects (`PR-03-D1..D3`):** post-submit `Back to provider` drops `?history=true`; `<History>` oldest-first; `Source name` visible on `"Choose…"` |
| PR-04 | Provider Categories Catalog | All | Pass | **2026-12-15 Retest (`PR-04-D1` FIXED):** `<History>` renders newest-first above `Created`; create, edit, provider-count links, archive/restore pass |
| S-01 | Appearance, Home Refresh & 409 Conflict | All | Pass | Appearance/refresh persistence, cross-tab sync, two-tab `409` (`Load current preferences`), and `drop_after_commit` `502` -> `Retry save` (`200` idempotent replay) all pass |
| S-02 | Navigation Order, Visibility & Restore Defaults | All | Pass | Reorder/hide (`More` menu), `Restore defaults` pass; minor note: 2 `details.more-destinations` in DOM |
| S-03 | AI Governance (`/settings/ai`) | `[Hosted]` | Pass | Verified static Pilot-disabled notice (`"AI connections are not enabled for the Free pilot. Contact the administrator."`) |
| S-04 | AI Draft Review (`/ai/review/:id`) | `[Hosted]` | Pass | Verified static Pilot-disabled notice (`"AI review is not enabled for the Free pilot."`) |
| S-05 | Hosted Plan & Storage Card (`/settings`) | `[Managed Hosted]` | Pass | Baseline (`Free pilot 50.00 MB`, `35%`, `Protected`), `93%` warning + `Degraded`, `Unavailable`, disclosures & refresh pass *(minor note: `<HostedRecovery>` ignores `protectionOverride`)* |
| S-06 | Hosted Self-Service Recovery (`/settings` & recovery mode) | `[Managed Hosted]` | Fail | **2026-12-15 Retest (`S-06-D1..D7` FIXED):** empty-catalog `200` + `Reconstruct catalog from off-host backup` (`200`, 5 points), incompatible disabled/`incompatible schema`, point-switch clears token, `step_up_invalid` message, `/auth/start` & `/__local__/step-up` & `Start fresh verification` minting pass; **New Blocker (`S-06-D8`):** `Confirm restore` returns `401` (`step_up_invalid`) on `local-test` tokens (`local_recovery.py:516` vs `source_sessions.py:370`), blocking restore + acceptance |
| P2-TK-01 | Tasks Directory, Quick Add, Timed Deadlines & DST | All | Partial | All-day/timed create, filters (`status`/`priority`/`due`/`followUps`/`TaskRelatedRecord`), DST `2026-03-08 02:30` rejection, lifecycle & delete guard pass; **Deviations:** `TaskSummaryBar` absent on `/tasks`; sole remaining status checkbox disables; `"Waiting cleared at utc"` raw label |
| P2-TK-02 | Waiting Context & Home `Waiting` Sync | All | Pass | `Set waiting context` <-> Home `Waiting` sync, `Remove follow-up date` (zero `422`), `Clear waiting context` pass; minor labels (`Remove follow-up date` vs `Clear follow up`, `"Follow-up not scheduled."` vs `"Not scheduled"`) |
| P2-TK-03 | Task Reminders (`#task-reminders`) | All | Partial | `Add task reminder`, `TaskDueReminders` sync, `?reminder=:id`, timezone, `Acknowledge`, `Dismiss` on Scheduled; **2026-12-15 Retest (`P2-TK-03-D1` STILL OPEN):** `Dismiss` button now renders on `Acknowledged` reminders in `History`, **but submit fails with `409 Conflict`**, keeping `Delete task` locked |
| P2-TK-04 | Conversations Draft -> Record -> Correct | All | Pass | Filters, scope banner, fixed empty-form validation (`"message / notes"`), Draft->Edit->Discard (`Confirm discard`), Draft->Record->Correct (preserved timestamp + version links), `Add follow-up task`, `Record owner concern` pass |
| P2-TK-05 | Retained Sources (`/conversations?intake=true`) | All | Pass | Filters, `Admit message`, `Import file` (0-byte/`#`/`%`/fileless all rejected cleanly), `Mark processed`, `Correct`/`Supersede`/`Dismiss`/`Reopen`, `Record conversation`, `ImportedEvidence`, `RetainedRevision`, `Operation history` pass; minor raw `"Received at utc"` label |
| P2-FL-01 | File Upload Validation, Recovery Replay & Archive | All | Partial | 0-byte/`#`/`%`/`>180`-byte checks, Expense & Deduction `file.link.archive` + `Back to record`, SHA-256 single-file mismatch reject & exact replay, and ordered-manifest mismatch inline reject & replay pass (`outcome_unknown` not triggered on mismatch because client rejects inline) |
| P2-CF-01 | Two-Tab Stale Revision Conflicts | All | Pass | Both `/settings` (`S-01`) and two-tab `task.edit` `409` conflict pass (`"Review current task"` -> `"Current source information"` -> `"Keep my edits with this reviewed revision"`); minor raw enums & generic provider fields in diff |

---

## Discovered Deviations, Missing Nested Branches, Test Cases & Sub-components

Updated as each batch completes and is verified against the UI and codebase:

1. **Plan Baseline — Theme Default (`Section 1` vs `G-04`):** `docs/ui/interaction-test-plan.md` Section 1 lists `Light` as the baseline theme, whereas the app (`app/theme.ts:7-13`, `app/preferences.tsx:250-264`) defaults to `Use system appearance` (`preferredAppearance() === "system"`, rendering `data-theme="light"` on light OS) and auto-saves Appearance changes immediately without clicking `Save preferences`. *(Verified in G-04.)*
2. **UI vs Plan Sub-component — Workspace Security & Header Utility Banners (`G-01`):** Layout adds a top `Workspace security` banner (`Security`, `Renew sign-in`) and workspace utility links (`Search (Ctrl/⌘ K)`, `Unfinished forms`), while Home header adds `Conversations` and `Tasks` links plus `Refresh`/`Filters`.
3. **Missing Numeric Badge on `Unfinished forms` (`G-01`, `G-03`):** The header `Unfinished forms` link shows no badge count when `/settings/recovery` has `2` or `3` drafts.
4. **Plan vs Implementation — Distinct Discard Confirmation Wording (`G-03`):** `/settings/recovery` list `Discard` prompts `"Discard this <title> form? A pending submission will be checked and safely closed first. Existing official records will not be deleted."`, whereas in-form `Discard changes` prompts `"Discard this saved form? This removes unfinished input, not an official record."` *(Plan expected identical text.)* Also discovered `"Saved form edit authority"` banner (`"You can edit this saved form here."` + `"Review saved changes"`).
5. **Plan vs Implementation — Desktop Overflow Navigation (`G-05`):** Primary nav is now a vertical sidebar (`.wide-nav > .sidebar-navigation`) that switches directly to `<details class="narrow-nav">` below `768px`, so `<details class="more-destinations">More</details>` never renders from narrow desktop viewport widths alone. (`S-02` confirmed hiding items in `/settings` renders `details.more-destinations`, though **2** `details.more-destinations` nodes exist in the DOM — desktop + mobile.)
6. **Legacy Title / Unstyled Fallback HTML (`G-06`):** Server-side `404` fallback pages (`/nonexistent-route`, `/properties/not-a-uuid/overview`, `/coverage/owner/...`) have `<title>Page unavailable · Easy Property Management</title>` instead of `Stedana` and render unstyled HTML without `<main>`.
7. **S-03/S-04 AI Routes Absence from Nav:** No AI link appears in primary navigation or Settings sub-navigation under Hosted Pilot 0; routes are reachable only by direct URL.
8. **S-06 Step-Up Verification Gap (`local-test` + UI error copy):** `Start fresh verification` fails to open a popup (`local-test` `/auth/start` redirects to `/home` without issuing a step-up grant), `/__local__/step-up` returns HTTP `500`, and an invalid step-up token on `POST /api/hosted/recovery/confirm` (`HTTP 401`) renders misleading copy `"Recovery request could not be completed (signed_out)."` while still signed in.
9. **Read-Only UI Consistency (`G-11` / `S-05`):** Under `canWrite: false`, `/properties` leaves `Create property` visible-but-disabled while `/tenants` hides `Create tenant`. In `/settings`, `Data and backup` (`<HostedRecovery>`) sources protection status independently of `/api/hosted/settings` `protectionOverride` (`Protected` vs `Degraded`) and keeps `Preview restore` enabled under `canWrite: false`.
10. **Hosted Non-Ready Workspace Gates (`G-07-D1`):** Under `workspace_missing`, `workspace_busy`, `workspace_invalid`, and `workspace_migration_required`, `/api/operator/bootstrap` returned `HTTP 200` with `recoveryActions: []`; the UI rendered local-server CLI instructions (`localWorkspacePath`, `"stop the local server"`, local restore/init commands) inside the hosted container and omitted `Retry workspace check`.
11. **Plan vs Implementation — Home Labels & Structure (`H-01`, `H-03`–`H-05`):**
    - Home money date inputs are labeled `Money period from` / `Money period through` (`Money from`/`through` are on Property/Owner Money tabs); `/money?tab=reporting` only reveals `From`/`Through` inputs when `Period = Custom` (though `Applied period` shows prefilled Home dates).
    - Home work queue rows are whole-card links rather than distinct `Review issue`, `Record payment`, or appointment `View` sub-links; `/maintenance?record=issue` and `/money?record=expectation` render duplicate `← Back to Home` links (top utility banner + record header).
    - `H-04` `409` continuation alert directs to the existing `Refresh collection` button rather than `"Restart collection"`.
12. **Urgent Task Prioritization Defect on Home (`H-02-D1`):** Creating a task with `Priority = Urgent` and `Due date = today` omits it from Home's `Urgent` section/callout (`"2 urgent items — prioritized at the top."` stays at 2 urgent issues) and renders it lower under `Due today` without an `Urgent` badge. Meanwhile, during live-update hold (`"New items need attention"`), the top header count (`"56 items need action."`) updates immediately while the list below stays frozen at `55`.
13. **Providers & Tenants Label / History / Workflow Findings (`PR-01`–`PR-04`, `T-01`–`T-05`):**
    - `PR-01` Preference filter options read `Preferred` / `No preference` / `Avoid` (plan wrote `neutral`). `PR-03`/`PR-04` `<History>` lists events **oldest-first** despite `"Recorded changes, newest first."`.
    - `PR-02` `provider.designate` triggers a `404 GET /api/providers/:id` for non-provider parties, and both `provider.create` and `tenant.create` (`T-02`) surface raw schema validation strings (`official ids 1 · document type`, `official ids 1 · last four`).
    - `PR-02` Follow-ups block on `/providers/:id` (`View provider tasks`, `View provider conversations`, `Record conversation`, `Add task`), `T-03` combined `tenant.profile.patch` (`"Preferred contact method id"`), and `T-05` `?workflow=party.create` (whose completion screen wrongly links `"Back to tenant"` -> `/tenants`) were verified in live UI.
14. **Properties & Owners Verified Deviations & Structural Discoveries (`P-01`–`P-08`, `O-01`–`O-03`):**
    - `P-01` uses `View all openings` (not `View upcoming leasing openings`). `P-03` `/leases` returns `HTTP 404` instead of redirecting to `/leasing`.
    - `P-08` `Not applicable` on deposit coverage renders only the `Review basis` dropdown (no additional conditional sub-field), and stale `evidenceRevision` conflict hits an uncaught JS error in `saved-item-72326cae.js`.
    - `O-01` filter labels are `Status` and `Property status` (not `State` / `Property state`), and archived owners are omitted from `/api/operator/owners?archiveState=archived|all` (`O-01-D1`).
    - `O-02` / `O-03`: Confirmed Owner workspace has **7 tabs** (`details` renders `<OwnerDetails>` and does NOT redirect to `overview`), `Archiving unavailable` is a `<section>` (not `<details>`), `Ownership history` has no separate heading on `/properties`, and an **archived** property with current ownership still blocks owner archival until replaced.
15. **Leasing & Inspections Verified Findings (`L-01`–`L-09`):**
    - Verified standalone `/leasing?inspectionWork=yes` (`InspectionWork`), all 9 lease sub-routes (`/leases/:id/{overview,participants,terms,renewals,termination,money,inspections,documents,history}` mounting unified `<LeaseRecord>`), `<LeaseLateFeesSection>` (`LeaseLevelWaiverPanel`), and `<VoidedSuccessors>` cleanly.
    - Confirmed **Critical domain defect (`L-03-D1`)**: `lease.correct_start_date` moving a same-day executed lease forward leaves its space without a status record (`500 /api/spaces/:id/status`, `400 /api/properties/:id` `"Space status records are missing"`).
    - Confirmed **High CSS occlusion defect (`L-08-D1`)**: inline edit `<aside>` (`"Save or cancel these edits before finalizing:"`) overlaps and blocks pointer clicks on `/inspections/:id` Walkthrough controls underneath, and Acknowledgments renders raw `"Primary_tenant"` + ISO timestamps (`L-08-D2`).
16. **Money Tab Structure, Blast Radius of `L-03-D1`, and UI Gaps (`M-01`–`M-10`):**
    - Money renders as **4 primary tabs** (`Rent`, `Expenses`, `Deposits`, `Reports`) with sub-tabs (`Rent periods`, `Late fees`, `Scheduled checks`, `Owner-reported rent`; `Expenses`, `Categories`), plus `?tab=receipts` -> `?tab=rent` redirect, `?file=:id` (`FileMetadata`), `NightlyLateFeeStatus` (`"Nightly assessment status is unavailable."` in local Docker mode), `finance.deposit_settlement.create_for_lease`, and `<select>` optgroups on Reporting.
    - Confirmed `L-03-D1` (`B5 Office Suites` `Suite 102` missing space status) cascades into Money: selecting `B5 Office Suites` in `Rent` shows `"Retry loading units"` (`400`), AND opening unfiltered `Record paid expense` (`GET /api/properties?status=active&pageSize=100` `400`) disables the Property selector globally until launched with `&propertyId=...`.
    - Confirmed `finance.late_fee_assessment.create` (`"Unsupported Money command"`) has no UI entry point (`useAutoLateFeeSync` creates <= 1 active assessment per rent period), leaving `H-06`'s `View all N late fees` (`>= 2`) unreachable in UI.
    - Confirmed UI defects: applying rent credit to older periods (`Nov 1-7` `409`), stale `"Applied"` text after voiding late-fee receipt (`M-03-D2`), post-delete error `"This child does not belong..."` on `deposit_deduction.delete` (`M-06-D1`), `"Property/Payer name unavailable"` on `status=scheduled` check cards (`M-07-D1`), and no-op click on `View approved refunds awaiting payment` (`M-10-D1`).
17. **Maintenance & Owner Concerns Findings (`M-11`, `MT-01`–`MT-05`):**
    - Confirmed `M-11` passes cleanly across real backup capture + `epm-local-operator` restart (`USD 1,000.00` deposit carry-over intact), while noting `/settings` Verified recovery points radio inputs have empty/null `value` attributes in DOM.
    - Confirmed `L-03-D1` (`B5 Office Suites` / `Suite 102` missing space status) **blocks `maintenance.issue.create` workspace-wide** (`GET /api/properties?pageSize=100&status=active` `400` -> `"Command context unavailable. Retry command context"`), preventing `MT-02`, `MT-03`, and `MT-04` execution even when scoped to healthy property `b72949ce` (`B5 Single Home`); it also breaks the `Property` dropdown on `communication.create` (`400 /api/properties?pageSize=50`).
    - Discovered 5 UI/UX defects in `MT-05`: raw `Task review token` text input in `owner_concern.{in_progress,open}`, raw `Resolved at utc` / `Dismissed at utc` labels, generic provider-template rows in `Review latest concern` (`Display name: Not recorded`), replacement concern top back link pointing to dismissed predecessor, and `owner_concern.follow_up` bottom button reading `Back to task` instead of `Back to owner concern`.
18. **Cross-Cutting Workflows (`P2-TK-01`–`P2-CF-01`):**
    - Confirmed two fixes vs 2026-12-13: `communication.create` now labels `"message / notes"` accurately in validation, `intake.source.import` now blocks empty-file submission (`"Select at least one file before importing."`), and ordered-manifest mismatch on recovery now rejects client-side immediately (`"Selected evidence does not match the saved attachment manifest."`).
    - Found `TaskSummaryBar` absent on `/tasks` (uses `TaskStatusFilters` + `TaskDueReminders`), `Remove follow-up date` / `"Follow-up not scheduled."` label changes (`P2-TK-02`), **`Acknowledged` reminders lacking a `Dismiss` action and permanently locking `Delete task`** (`P2-TK-03-D1`), raw `"Waiting cleared at utc"` / `"Received at utc"` labels, and `"Current source information"` displaying generic provider fields on Task conflict (`P2-CF-01`).
19. **Code-Audit Sub-Components & `local-test` Harness Coverage Gaps (Verified via Static Code Audit + Live Sweep):**
    - **`BlockedNavigation` & `degradedModules` (`shell.tsx`, `use-recoverable-form.tsx`):** Code contains a `div.workspace-degraded-banner` (`accessMode === "blocked"` vs read-only) and `<BlockedNavigation>` fallback (`Save and leave`, `Discard and leave`, `Keep editing` when `!isPristine` and `draft !== "saved"`); neither is exposed as a `local-test` state knob or `interaction-test-plan.md` test ID.
    - **Registered API-Only Workflows (`workflows.json`):** `portfolio.occupancy.replace` (`put /api/spaces/{space_id}/occupancy/scheduled/{period_id}/replace`) and `lease.terminate` (`post /api/leases/{lease_id}/terminate`) are registered in `command.tsx` / `workflows.json`, while the live UI instead links to `reschedule`/`cancel` and `lease.termination.{create,complete}`.
    - **Low-Volume Pagination (`pageSizeOverrides`):** Verified end-to-end with container overrides on `/tenants` (`5`: `Next tenants` / `Back to first page`, no `Previous tenants`), `/properties` (`2`: `Load more properties`, `Next/Previous page`), `/owners` (`2`: `Next/Previous page`), `/leasing` (`2`: `More properties`, `Next/Previous lease page`), `/maintenance` (`2`: `Load more properties`, `Next issues` / `Back to first page`), `/providers` (`2`: `Next/Previous providers`), and `/home/inventory?occupancy=vacant` (`2`: `Next inventory page` / `Restart inventory with current filters`).
20. **2026-12-15 Retest Observations (`L-03-D1` Fix & `MT-02`–`MT-04` Unblocked):**
    - **`L-03-D1` verified fixed:** Pre-existing `Suite 102` (`ef3da813`) and fresh same-day `lease.correct_start_date` forward (`7cc4ad7f`: `2026-12-15` -> `2026-12-16`) both returned `200 OK` on `/api/spaces/:id/status` and `/api/properties/:id`, and voided cleanly. Unblocked `M-01`, `M-04`, `communication.create` Property dropdown (`200 OK`), `MT-02`, `MT-03`, and `MT-04`.
    - **Discovered nested-branch behavior in `MT-02` & `MT-03`:** `maintenance.issue.create` filters `Owner`/`Tenant` reporter pickers to non-archived property-linked contacts, whereas `Show archived identities`, `Historical selection confirmed`, and `Historical selection reason` live on **`maintenance.reporter.correct`** (enforcing `409` on non-backdated issues: `"Archived reporter selection is only available for a backdated issue."`). Also confirmed `Replace declined quote` (`&replacesQuoteId`) restricts replacement to the same provider (`409` on provider switch).
    - **Verified `IssueRecordAndLinkExpense` (`MT-04`):** Both `Link existing expense` (`IssueExpensePicker`) and default `Record & link new payment` (`USD 15.00` -> Finance void/replace -> `"Review replacement link"` transfer) pass cleanly.

---

## Detailed Test Results

### G-01 — Landing, Branding & Sidebar Footer

- **Result:** Partial
- **URLs:** `http://localhost:18802/` -> `http://localhost:18802/home?horizonDays=7&fromOn=2026-12-01&throughOn=2026-12-14`, `http://localhost:18802/settings/recovery`, `http://localhost:18802/settings`
- **HTTP Status / Console:** `200 OK`; `0` console errors or uncaught exceptions.
- **Observed Behavior:**
  - Branding renders `<img class="workspace-brand workspace-brand-light" alt="Stedana">` with document title `Home · Stedana`.
  - Primary navigation (`<nav aria-label="Primary navigation">`) lists 8 tabs (`Home`, `Properties`, `Owners`, `Tenants`, `Leasing`, `Money`, `Maintenance`, `Providers`); `.sidebar-footer` renders `Settings` (`/settings`), `Send feedback` (`target="_blank"`, `rel="noopener noreferrer"`), and `Request invite` (`target="_blank"`, `rel="noopener noreferrer"`), plus `div.sidebar-status[aria-label="Workspace and backup status"]` displaying `"Demo workspace connected."` and `"Backups are managed by the administrator."`.
  - Header banner adds `Workspace security` (`Security`, `Renew sign-in`) and `Search (Ctrl/⌘ K)` / `Unfinished forms`.
- **Deviations / Reproduction Steps:**
  1. **Pre-existing unfinished forms on baseline & missing numeric badge:**
     - **Steps to Reproduce:** (1) Open `http://localhost:18802/home`. (2) Inspect the `Unfinished forms` link in the header banner. (3) Navigate to `http://localhost:18802/settings/recovery`.
     - **Expected Result:** `0` unfinished forms on clean baseline, or a visible count on `Unfinished forms` when drafts exist.
     - **Actual Result:** `/settings/recovery` lists `2 forms` (`Information review` drafts from `Dec 14, 2026, 9:22 AM` and `9:23 AM`), while `Unfinished forms` shows no count badge.
     - **URL:** `http://localhost:18802/settings/recovery` | **HTTP/Console:** `200 OK`, `0` errors | **Cleanup:** Pre-existing 2 drafts preserved untouched.

### G-02 — Keyboard Shortcut & Global Search (`/search`)

- **Result:** Partial (`HTTP 409` on paginated `ownersCursor` and duplicate drawer query params)
- **URLs:** `/settings`, `/search`, `/search?q=Alder&includeArchived=false`, `/search?...&sourceType=space&sourceId=cc1013b6-97c7-4563-90c7-cfd168fb32cc#source-detail`, `/owners/3ff306eb-6899-40a8-a45e-9819499a5340/overview`, `/search?q=er&includeArchived=false`, `/search?q=er&includeArchived=true`
- **HTTP Status / Console:** `200 OK` on normal searches; `1` `HTTP 409 Conflict` on `GET /api/operator/search?q=er&includeArchived=false&group=owners&cursor=...&limit=10`; `0` console errors.
- **Observed Behavior:**
  - `Meta+k` from `/settings` opened `/search` and focused `Search records`. With focus outside on `/search`, both `Meta+k` and `Control+k` refocused `Search records` and kept `"Alder"`.
  - 1-char `"A"` showed `"Enter at least two characters."` plus scope hint `"Searches names and record details. Message text and file contents are not searched."`.
  - `"Alder"` rendered all 8 groups (`Properties: 1`, `Rental units: 1`, `Owners: 2`, and `0 matches` for `Tenants`, `Leases`, `Conversations`, `Maintenance issues`, `Tasks`).
  - Opening `Whole home` launched `#source-detail` dialog (`Rental unit details`, Status `Active`, Effective local date `2026-12-14`, Occupancy, Leases, Maintenance, Recent property context, `Close`). Opening `Morgan Chen (Demo)` navigated to `/owners/3ff306eb-6899-40a8-a45e-9819499a5340/overview`.
  - Broad `"er"` search populated >10 matches in `Rental units (11)`, `Owners (12)`, `Leases (11)`, `Conversations (11)`, and `Tasks (11)` (`10/page`); `Next owners results` and `First owners results` paginated cleanly. `Include archived records` toggled `includeArchived=true`/`false`. `← Back to Home` and browser Back/Forward preserved queries.
- **Defects / Reproduction Steps:**
  1. **Stale `ownersCursor` triggers `HTTP 409` on `/api/operator/search`:**
     - **Steps to Reproduce:** (1) On `http://localhost:18802/search?q=er&includeArchived=false`, click `Next owners results` (sets `ownersCursor` bound to snapshot `sourceRevision`). (2) Revisit or reload that URL after workspace changes.
     - **Expected Result:** Search refreshes cleanly or offers an inline pagination reset without a failing 409 loop.
     - **Actual Result:** `GET /api/operator/search?q=er&includeArchived=false&group=owners&cursor=...&limit=10` returns `HTTP 409 Conflict` (`{"detail":{"code":"[REDACTED]","message":"The workspace or recorded sources changed. Refresh this collection."}}`).
     - **URL:** `http://localhost:18802/search?q=er&includeArchived=false&ownersCursor=...` | **Console:** `0` errors | **Cleanup:** None required.
  2. **Open space drawer link `href` duplicates query parameters:**
     - **Steps to Reproduce:** Open `/search?q=Alder&includeArchived=false` and click `Whole home` to open the `Rental unit details` drawer, then inspect the `Whole home` link `href` in DOM.
     - **Actual Result:** `href` contains duplicate `sourceType=space&sourceId=...` pairs.

### G-03 — Auto-Save & Unfinished Forms Recovery (`/settings/recovery`)

- **Result:** Partial (Core auto-save, resume, and discard flows passed; header/sidebar badge absent; confirm wording differs from plan)
- **URLs:** `/tenants`, `/tenants?workflow=tenant.create`, `/home`, `/settings/recovery`, `/tenants?workflow=tenant.create&resume=73ad36b0-2862-4782-953f-bcf96429a0f3`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:**
  - Entering `[UI-TEST] Recovery Draft` in `Create tenant` auto-saved (`"Unfinished form saved · 7:23 PM"`) and rendered the `"Saved form edit authority"` region (`"You can edit this saved form here."`, `"Review saved changes"`).
  - Navigating to `Home` proceeded immediately without any blocking dialog.
  - `/settings/recovery` listed the draft under `Continue editing` (`3 forms` total). Clicking `Continue editing: Create tenant` restored `Display name`, `Add email`, and `Notes` verbatim.
  - Clicking `Discard changes` displayed `"Discard this saved form? This removes unfinished input, not an official record."` (Cancel preserved input; Accept cleared the draft back to `2 forms`).
  - Creating `[UI-TEST] Recovery Draft 2` and clicking `Discard` on `/settings/recovery` displayed `"Discard this create tenant form? A pending submission will be checked and safely closed first. Existing official records will not be deleted."`; accepting removed the draft cleanly (`2 forms` pre-existing baseline remaining).
- **Deviation:** Sidebar/header `Unfinished forms` link shows no badge count when drafts are added/removed.

### G-04 — Theme Persistence (`/settings`)

- **Result:** Pass (with baseline/auto-save note)
- **URLs:** `http://localhost:18802/settings`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** Baseline was `Use system appearance` (`html[data-theme]="light"`). Selecting `Dark` applied `data-theme="dark"` immediately without pressing `Save preferences` (`"Appearance is saved automatically for this browser."`) and persisted across reload. Tested `Light` and reload (`data-theme="light"`), then restored `Use system appearance` and verified persistence across reload.

### G-05 — Responsive Narrow Nav & Desktop Overflow

- **Result:** Partial (`375x812` mobile drawer & overflow passed; desktop `More` menu never renders from narrow widths alone)
- **URLs:** `/settings`, `/home?horizonDays=7&fromOn=2026-12-01&throughOn=2026-12-14`, `/properties`, `/money`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** At `375x812`, `<details class="narrow-nav">Navigation</details>` toggled open/closed, auto-closed on navigation to `Home`, `Properties`, and `Money`, and produced `0px` horizontal scroll (`scrollWidth === 375`) across all 4 routes. `Settings`, `Send feedback`, `Request invite`, and status remain visible in `<aside>` outside `narrow-nav`.
- **Deviation / Reproduction Steps:**
  1. **`<details class="more-destinations">More</details>` not rendered on narrow desktop widths:**
     - **Steps to Reproduce:** On `http://localhost:18802/settings`, resize viewport through `960x800`, `900x800`, `820x800`, and `768x800`.
     - **Expected Result:** Overflowing top nav items collapse into `<details class="more-destinations">More</details>`.
     - **Actual Result:** `details.more-destinations` count is `0` at every width; navigation uses a vertical left sidebar (`.wide-nav > .sidebar-navigation`) down to `768px`, switching directly to `details.narrow-nav` at `<=720px`. *(Hiding items in `Settings` is covered in `S-02`.)*
     - **Cleanup:** Viewport restored to `1280x800`.

### G-06 — Invalid Route & Capability Fallbacks

- **Result:** Pass (with minor legacy branding/styling note)
- **URLs:** `/nonexistent-route`, `/properties/not-a-uuid/overview`, `/coverage/owner/00000000-0000-4000-8000-000000000001/maintenance`
- **HTTP Status / Console:** Expected `HTTP 404 Not Found` on all 3 URLs; `0` console errors.
- **Observed Behavior:** All 3 routes rendered clean HTML (`<h1>Page unavailable</h1>`, `"This route or capability is not available in the current interface."`, and working `Return Home` link navigating to `/home?horizonDays=7&fromOn=2026-12-01&throughOn=2026-12-14`), with no raw JSON error or UI crash.
- **Minor Deviation:** Fallback HTML is unstyled (no `<main>` landmark or app stylesheet) and `<title>` still says `Page unavailable · Easy Property Management` instead of `Stedana`.

### G-07 — Workspace Gate & Transient Bootstrap Refetch

- **Result:** Partial / Confirmed Defect (`G-07-D1`)
- **URLs:** `http://localhost:18802/home`, `http://localhost:18802/settings`
- **HTTP Status / Console:** `GET /api/operator/bootstrap` -> `200` (`reasonCode` gates), `503` (`maintenance_in_progress`); `0` console errors.
- **Observed Behavior:**
  - **`503 maintenance_in_progress`:** Observed when reloading `/settings` while `maintenanceNotice: in_progress` was armed (`503` on `/api/operator/bootstrap` and `/api/operator/changes`). Rendered `"Updating your workspace. Unfinished drafts are preserved on this device; retry explicitly after the maintenance window finishes."` + `Retry connection`.
  - **`workspace_missing`:** `"Workspace not found. Locate your existing workspace or set one up explicitly."` (+ local-CLI instructions).
  - **`workspace_busy`:** `"Workspace is busy. Close the other local server before reopening this one."` (+ local-CLI instructions).
  - **`workspace_invalid`:** `"Workspace could not be validated. Restore a verified backup or check its configuration."` (+ local-CLI instructions).
  - **`workspace_migration_required`:** `"Workspace format is unsupported. Use a compatible application or a supported backup. No automatic migration is available."` (+ local-CLI instructions).
  - **Mounted-form refetch check:** Armed one-shot `503` on `/api/operator/bootstrap` while `tenant.create` was mounted; window focus, `/api/operator/changes` polling, `bumpRuntimeEpoch`, and `Continue to workspace` did not invoke `/api/operator/bootstrap`, leaving `[data-testid="workspace-refetch-banner"]` unverified on a live form.
- **Defect `G-07-D1` — Hosted workspace gates show local-server CLI instructions and omit `Retry workspace check`:**
  - **Steps to Reproduce:** (1) Set `workspaceGateState` to `workspace_missing` (or `workspace_busy` / `workspace_invalid` / `workspace_migration_required`) via `POST /__local__/test/state`. (2) Open `http://localhost:18802/home`.
  - **Expected Result:** Hosted workspace gate displays hosted support/recovery guidance and a `Retry workspace check` button.
  - **Actual Result:** `/api/operator/bootstrap` returns `recoveryActions: []`, no buttons render, and the body instructs the operator to stop the local server and edit `localWorkspacePath` / run local CLI commands.

### G-08 — Generic Command Stale Revision & `outcome_unknown` Engine

- **Result:** Pass
- **URLs:** `/settings/provider-categories`, `/providers?workflow=provider.category.create`, `/tasks?workflow=task.edit&target=8dc9cb56-bffb-4d27-a917-3dd2a4e7919d`
- **HTTP Status / Console:** `POST /api/provider-categories` -> `502` (injected `drop_after_commit`), `POST /api/operator/recovery/:id/reconcile` -> `200` (`status: "reconciled"`), retry `POST /api/provider-categories` -> `201 Created`; `PATCH /api/tasks/:id` -> `409` -> `200`; `0` unexpected console errors.
- **Observed Behavior:**
  - Triggered two `drop_after_commit` failures (`POST /api/provider-categories`, creating `[UI-TEST] G08 Outcome Cat 1` & `Cat 2`), landing on `"Submission needs checking"` / `"Check whether your submission completed"`:
    - `View submitted information`: expanded read-only view with all submitted fields preserved.
    - `Check submission`: reconciled against already-committed record (`reconcile` -> `200`), completing `"Provider category saved"` without duplication.
    - `Fix and continue` & `Discard changes`: verified native `confirm` dialogs cleanly (`"Return to editing?..."`, `"Discard this submission?..."`).
    - `Retry same submission`: replayed idempotently (`201 Created`) without duplicate creation. Both test categories were archived cleanly afterward.
  - Stale revision diff/recovery (`task.edit` two-tab `409`) verified in `P2-CF-01` (`"Review current task"` -> `"Current source information"` -> `"Keep my edits with this reviewed revision"`).

### G-10 — Hosted Maintenance Banner, Runtime Epoch & Edit Lock (`[Hosted]`)

- **Result:** Pass
- **URLs:** `/home`, `/settings`, `/tenants?workflow=tenant.create&resume=...`
- **HTTP Status / Console:** `GET /api/operator/changes` -> `503` (injected), `200` (recovery poll + epoch bump); `0` console errors.
- **Observed Behavior:**
  - **Maintenance (`announced`):** Rendered `[data-testid="hosted-maintenance-announced"]` banner (`"Scheduled maintenance window: Scheduled local test maintenance window. (...)"`) and `<HostedSettings>` notice. (`in_progress` returned `503` on `/api/operator/bootstrap`, verified under `G-07`.)
  - **Stale poll banner & recovery:** With `/api/operator/changes` `503`, rendered `"Updates could not be checked. Displayed data may be stale; no changes are queued offline."` while preserving mounted `[UI-TEST] Refetch Gate` input; subsequent `200` poll cleared the banner immediately.
  - **Runtime epoch bump (`bumpRuntimeEpoch`):** `/api/operator/changes` poll transitioned the mounted form to paused gate (`"Sign-in verified"`, `"Editing is paused. Your form stays open, and no changes will be submitted automatically."`, `Continue to workspace`). Clicking `Continue to workspace` + `Continue editing` restored the form with `[UI-TEST] Refetch Gate` intact.
  - **Edit lock (`<RecoveryNavigation>`):** Opening the same `?resume=...` URL in two tabs displayed `"Editing is unavailable here. Another tab or device may be using this form. Your input is retained."` with `Continue editing`, `Review saved changes`, and `Take over editing`. *(Draft discarded cleanly after check.)*

### G-09 — Managed Hosted Session & Security Panel

- **Result:** Partial / Confirmed Defect (`G-09-D1`)
- **URLs:** `http://localhost:18802/home`
- **HTTP Status / Console:** `GET /api/hosted/sessions` -> `200`; `POST /api/hosted/session/logout` -> `500` (after device sign-out + renew); `POST /api/hosted/session/logout/check` -> `500`.
- **Observed Behavior:** `Security` toggled `aria-expanded` cleanly, displayed sign-in expiration and 2 `Local Test Browser` sessions (`This device` + secondary device), confirmation `<dialog>` Cancel paths worked for `Sign out this device` / `Sign out all devices`, and revoking the secondary device succeeded.
- **Defect `G-09-D1` — `Renew sign-in` exposes spurious `Check sign-out status` (`500`) and leaves duplicate `<main>` + disabled buttons:**
  - **Steps to Reproduce:**
    1. Open `http://localhost:18802/home` cleanly and expand `Security` in `header.hosted-session-banner`.
    2. Click `Renew sign-in` (note: also tested right after revoking a non-current device, which fired `POST /api/hosted/session/logout` -> `500`).
    3. Inspect the full-page `"Sign-in verified"` pause overlay.
    4. Click `Check sign-out status`, then click `Continue to workspace`.
  - **Expected Result:** Renewal rotates expiration cleanly and clicking `Continue to workspace` resumes a clean single-`<main>` workspace without spurious sign-out status checks or disabled buttons.
  - **Actual Result:** `"Sign-in verified"` displays `Check sign-out status` even when no sign-out occurred; clicking it posts to `/api/hosted/session/logout/check` (`HTTP 500`) and shows `"Sign-out could not be confirmed. Check its status."`. Clicking `Continue to workspace` leaves **2 `<main>` elements** in the DOM across subsequent navigations and keeps all Security `Sign out` buttons disabled until a full reload.
  - **URL:** `http://localhost:18802/home` | **Cleanup:** Reloaded page.

### S-01 & P2-CF-01 (Settings) — Appearance, Home Refresh & 409 Conflict

- **Result:** Pass
- **URLs:** `http://localhost:18802/settings`
- **HTTP Status / Console:** `PUT /api/operator/preferences` -> `200` (Tab 1), `409` (Tab 2 stale revision), `502` (simulated `drop_after_commit`), `200` (idempotent `Retry save`); `0` console errors.
- **Observed Behavior:** Changed refresh interval (`"1"`) and Appearance (`Light`), persisted across reload, and verified immediate cross-tab `localStorage` sync in Tab 2. Saving in Tab 1 then submitting stale Tab 2 returned `409`, disabled `Save preferences`, preserved the unchecked `Maintenance` draft, and revealed `Load current preferences` which cleanly reconciled and re-enabled save. Under `drop_after_commit` (`502` `"Simulated post-commit transport failure."`), UI disabled Navigation/`Restore defaults`, replaced `Save preferences` with `Retry save`, showed `"Save outcome unknown. Retry the same request before making more changes."`, and clicking `Retry save` completed idempotently (`200`, matching original `updatedAt` timestamp, `"Preferences saved."`). `Providers` was restored to checked.

### S-02 — Navigation Order, Visibility & Restore Defaults

- **Result:** Pass (minor DOM duplicate note: 2 `details.more-destinations` nodes exist for desktop + mobile nav)
- **URLs:** `/settings`, `/providers`
- **HTTP Status / Console:** `PUT /api/operator/preferences` -> `200`; `0` console errors.
- **Observed Behavior:** Reordering destinations (`Owners` down, `Maintenance` up) and unchecking `Providers` updated `<nav>` order and exposed hidden links (`Maintenance`, `Money`, `Providers`) inside `More` (`details.more-destinations`); clicking `Providers` navigated to `/providers`. Clicking `Restore defaults` + `Save preferences` restored refresh to `5 min`, Appearance to `Use system appearance`, all 7 checkboxes checked, and default order (`hiddenNavCountAfterRestore: 0`).

### S-03 & S-04 — AI Governance & AI Draft Review (`[Hosted]`)

- **Result:** Pass
- **URLs:** `http://localhost:18802/settings/ai`, `http://localhost:18802/ai/review/00000000-0000-4000-8000-000000000001`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** `/settings/ai` displayed `"AI connections are not enabled for the Free pilot. Contact the administrator."` with `← Back to Settings`. `/ai/review/:id` displayed `"AI review is not enabled for the Free pilot."`. Confirmed no AI link appears in Hosted nav.

### G-11 — Read-Only Workspace & Preferences Unavailable Banners (`[Hosted]`)

- **Result:** Pass
- **URLs:** `/home`, `/properties`, `/properties/c8f5b8d3-ccfa-455a-8ea4-f1702084e8ad/overview`, `/tenants`, `/tenants?identity=d9d809ac-1cbd-4fc6-a6f4-1e77079a9ee3`, `/settings/recovery`, `/settings`
- **HTTP Status / Console:** `200 OK` on all routes; `0` console errors.
- **Observed Behavior:**
  - With `canWrite: false` and `preferencesUnavailable: true`, both banners rendered across all checked routes: `"Workspace writes are unavailable."` and `"Appearance and navigation preferences are unavailable. Using display defaults."`
  - `/properties`: `Create property` disabled (`disabled: true`); Property Overview replaced edit actions with `"Workspace writes are unavailable."`.
  - `/tenants`: `Create tenant` hidden and replaced by inline notice; Tenant detail hid all edit buttons.
  - `/settings/recovery`: `Discard` buttons disabled (`2` drafts), while `Continue editing` links remained active.
  - `/settings`: Displayed `"Preference editing requires available preferences and workspace write access."`, disabling `Navigation` checkboxes, `Up`/`Down`, `Save preferences`, and `Restore defaults` (browser-local `Appearance` and `Automatic refresh` remained enabled). *(Minor observation: `Preview restore` in `<HostedRecovery>` stayed enabled despite `canWrite: false`.)*

### S-05 — Hosted Plan & Storage Card (`/settings`)

- **Result:** Pass (all states verified; minor `<HostedRecovery>` divergence noted)
- **URLs:** `http://localhost:18802/settings`
- **HTTP Status / Console:** `GET /api/hosted/settings` -> `200`; `0` console errors.
- **Observed Behavior:**
  - **Baseline:** `Free pilot (50.00 MB logical storage)`, `17.63 MB of 50.00 MB used (35%) — 32.37 MB remaining.` (`Database: 17.63 MB · Retained files: 161 B`), `Protected — latest verified point: 2026-12-14T19:19:02.660Z`, Support contact `dctech92130@gmail.com`, Pilot 0 disclosures, and working `Refresh storage usage`.
  - **93% warning + Degraded (`storageUsageOverride: {usedPercent: 93}`, `protectionOverride: {status: "degraded"}`):** Rendered `46.50 MB of 50.00 MB used (93%) — 3.50 MB remaining.`, warning `"Storage is near the Free pilot 50.00 MB limit. Remove unneeded files or contact the administrator if you need help."`, `Degraded — latest verified point: ...`, and maintenance card notice `Scheduled window`.
  - **Unavailable (`protectionOverride: {status: "unavailable"}`):** Rendered `Unavailable — backup protection is not yet active.`
  - *(Note: `<HostedRecovery>` `Data and backup` stayed `Protected` during `protectionOverride` because it reads `/api/hosted/recovery/status` independently.)*

### S-06 — Hosted Self-Service Recovery (`/settings` & recovery mode)

- **Result:** Fail (`S-06-D1..D7` **FIXED on 2026-12-15**; **new `S-06-D8` blocker** blocks `Confirm restore` + `Accept restored workspace` on `local-test`)
- **URLs:** `/settings`, `/auth/start?recent_challenge=...&return_to=%2Fsettings`, `/__local__/step-up?challenge_id=...&return_to=%2Fsettings`
- **HTTP Status / Console:** `2026-12-15`: `GET /api/hosted/recovery/status` -> `200`, `POST /api/hosted/recovery/reconstruct` -> `200`, `POST /api/hosted/recovery/preview` -> `200`, `GET /__local__/step-up` -> `200` (redirect), `POST /api/hosted/recovery/resume` -> `200`, **`POST /api/hosted/recovery/confirm` -> `401` (`step_up_invalid`)**.
- **Observed Behavior:** Rendered `Protected` status, compatible/incompatible radio list, `Preview restore` -> `Confirm workspace restore` form (`Confirm restore` disabled at 15 chars, enabled at 16 chars with acknowledgement checked).
- **2026-12-15 Retest Verification (`S-06` & `S-06-D1..D8`):**
  - **`S-06-D5` Fixed (Empty catalog + `Reconstruct catalog from off-host backup`):** With `clearCatalog: true` (`0` points), `GET /api/hosted/recovery/status` returned `200 OK` (`availability_reason: "no_verified_points"`), rendered `Reconstruct catalog from off-host backup`, and clicking it (`POST /api/hosted/recovery/reconstruct -> 200 OK`) imported all 5 manifests cleanly (`1` incompatible + `4` compatible points).
  - **`S-06-D6` Fixed (`eligible: false` point):** Incompatible point `1d9a0731...` rendered with `disabled: true`, `checked: false`, and `"· incompatible schema"` while compatible `c721ad48...` was selected.
  - **`S-06-D4` & `S-06-D7` Fixed:** Invalid token `dummy-step-up-token-1234` returned `401` with step-up-specific copy `"The verification token is invalid or expired. Start fresh verification and try again."` (no `(signed_out)`), and switching points cleared both checkbox and token input (`hasValue: false`).
  - **`S-06-D1..D3` Minting Fixed:** `Start fresh verification`, `Open verification page directly` (`/auth/start?recent_challenge=...&return_to=%2Fsettings`), and `GET /__local__/step-up?challenge_id=...&return_to=%2Fsettings` all returned `200 OK`, triggered `POST /api/hosted/recovery/resume -> 200 OK`, showed `"Fresh authentication verified. Review the confirmation checkbox below."`, and auto-populated the token input.
  - **NEW BLOCKER `S-06-D8` (`Confirm restore` `401 step_up_invalid` on freshly minted `local-test` tokens):**
    - **Steps to Reproduce:** (1) Capture fresh compatible backup point (`c721ad48...`), create rollback canary `[UI-TEST-S06] Rollback Canary`, preview restore on `c721ad48...`. (2) Obtain freshly minted step-up token via `Start fresh verification`, `/auth/start?recent_challenge=...`, or `/__local__/step-up?challenge_id=...` (tested across challenges `9c743188...`, `d94f9e2e...`, `874e0d53...`). (3) Check confirmation box and click `Confirm restore`.
    - **Expected Result:** `POST /api/hosted/recovery/confirm` returns `200 OK`, executes restore, switches workspace, and surfaces `Accept restored workspace` (`POST /api/hosted/recovery/accept`).
    - **Actual Result:** Every attempt failed with `POST /api/hosted/recovery/confirm -> HTTP 401 Unauthorized` (`"The verification token is invalid or expired. Start fresh verification and try again."`). Confirmed root cause by code inspection: `application/deploy/hosted-mvp/local-test/local_recovery.py:516` sets `managed_session_id=str(row["managed_session_id"])` on the minted `RecentAuthGrant`, violating `application/apps/server/app/modules/hosted_access/infrastructure/source_sessions.py:370` (`grant.managed.managed_session_id == row["managed_session_id"]`), so `consume_recent()` rejects every local-test step-up grant and prevents end-to-end restore execution & acceptance.
    - **Cleanup:** Cancelled `[UI-TEST-S06] Rollback Canary` (`f25381f1...`).
- **Original 2026-12-14 Defects *(all resolved in 2026-12-15 retest except `S-06-D8` above)*:**
  1. **`S-06-D1` / `S-06-D2` — Step-up verification popup / `/auth/start` fails to mint grant in `local-test`:**
     - **Steps to Reproduce:** (1) On `/settings`, click `Preview restore`. (2) Click `Start fresh verification`, then navigate directly to `/auth/start?recent_challenge=<id>&return_to=%2Fsettings`.
     - **Expected Result:** Fresh verification window / fallback opens step-up flow and returns with `#recent_auth_grant=...`.
     - **Actual Result:** Clicking `Start fresh verification` does not open a popup; navigating directly to `/auth/start?...` redirects immediately to `http://localhost:18802/home` without issuing a grant.
  2. **`S-06-D3` — `GET /__local__/step-up` returns `HTTP 500`:**
     - **Steps to Reproduce:** Navigate to `http://localhost:18802/__local__/step-up?challenge_id=<valid_preview_challenge>&return_to=%2Fsettings`.
     - **Expected Result:** Mints signed step-up grant and redirects to `/settings#recent_auth_grant=...`.
     - **Actual Result:** Server returns `HTTP 500 Internal Server Error` (`Internal Server Error`).
  3. **`S-06-D4` — Invalid step-up token on `Confirm restore` reports `signed_out`:**
     - **Steps to Reproduce:** In `Confirm workspace restore`, enter 20-char invalid token `dummy-step-up-token-1234`, check acknowledgement, and click `Confirm restore`.
     - **Expected Result:** Inline validation explains the verification token/grant is invalid without claiming the user is signed out.
     - **Actual Result:** `POST /api/hosted/recovery/confirm` returns `HTTP 401` and UI shows `"Recovery request could not be completed (signed_out)."` while the session remains active on reload.
  4. **`S-06-D5` — Empty backup catalog causes `GET /api/hosted/recovery/status` `HTTP 500`, hiding `Reconstruct catalog from off-host backup`:**
     - **Steps to Reproduce:** (1) Clear the backup catalog (`POST /__local__/test/backups/capture` with `{"clearCatalog": true}`) so 0 points exist. (2) Open `http://localhost:18802/settings` or click `Refresh recovery status`.
     - **Expected Result:** `/api/hosted/recovery/status` returns `200` with an empty point list so `<HostedRecovery>` renders `Reconstruct catalog from off-host backup`.
     - **Actual Result:** `GET /api/hosted/recovery/status` returns `HTTP 500 Internal Server Error` (`Internal Server Error`), while `/api/hosted/settings` returns `error_code: "backup_protection_unavailable"`. UI renders `"Backup and recovery details are currently unavailable."` with `Refresh recovery status` and `0` `Reconstruct catalog from off-host backup` buttons.
  5. **`S-06-D6` — Incompatible (`eligible: false`) recovery point is pre-selected, enabled, and labeled `compatible`:**
     - **Steps to Reproduce:** (1) Capture an incompatible point (`POST /__local__/test/backups/capture` `{"incompatibleSchema": true}`). (2) Load `/settings` -> `Data and backup`. (3) Click `Preview restore` on the default selection.
     - **Expected Result:** Incompatible points are clearly marked incompatible with disabled radio inputs and cannot be pre-selected or submitted.
     - **Actual Result:** `GET /api/hosted/recovery/status` returns `eligible: false` and `selected_point_id` pointing to that incompatible point; UI labels it `"Latest verified point — ... · compatible"` with `disabled: false` and `checked: true`. Submitting `Preview restore` fails with `POST /api/hosted/recovery/preview` `HTTP 403 Forbidden` (`"Recovery request could not be completed (restore_denied)."`).
  6. **`S-06-D7` — Token input retains old value after switching recovery points:**
     - **Steps to Reproduce:** (1) Preview a compatible point, type a token into `Fresh authentication verification token`, check the box. (2) Switch radio to another point (preview closes), then select the compatible point and click `Preview restore` again.
     - **Expected Result:** Switching points clears preview, confirmation checkbox, AND entered verification token.
     - **Actual Result:** Confirmation checkbox resets to unchecked (`false`), but the verification token input retains its old string (`tokenEmpty: false`).
- **Full-page `503 recovery_mode_active` (`{"recoveryMode": true}`):** Navigating to `/home` returned `HTTP 503` on `/api/operator/bootstrap` (`"Workspace is in recovery mode."`) and cleanly mounted full-page `<HostedRecovery>` (`Data and backup`, `Protection status: Protected`, `Verified recovery points`, `Preview restore`, `Refresh recovery status`) with zero JS errors.

### H-01 — Filters & URL Sync (`/home`)

- **Result:** Pass
- **URLs:** `http://localhost:18802/` -> `/home?horizonDays=7&fromOn=2026-12-01&throughOn=2026-12-14`, `?propertyId=809ec13b-be81-41e8-92a2-727703d4b4ab&...`, `horizonDays=30|90`, `fromOn=2026-11-01&throughOn=2026-12-10`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** `Filters` toggled `aria-expanded` (`false` -> `true`) and updated to `Filters (1)`..`Filters (3)` as Property (`Birch Townhome`), Horizon (`7`->`30`->`90`), and Money period (`2026-11-01`..`2026-12-10`) changed. Widgets refreshed accurately (`Birch Townhome`: `5 items need action across 1 property.`, Operating receipts `USD 2,030.00`, Net expenses `USD 784.00`, Deposit obligations `USD 1,950.00`). `Clear filters` restored default URL params and full counts (`55 items`, `7` vacant).

### H-02 — Manual Refresh & Live-Update Hold

- **Result:** Partial / Confirmed Defects (`H-02-D1`, `H-02-D2`)
- **URLs:** Tab 1 `/home?horizonDays=7&fromOn=2026-12-01&throughOn=2026-12-14`; Tab 2 `/tasks?workflow=task.create`, `/tasks?record=task&id=48b6fdcb-2abc-48ed-993a-97c3075e52b7`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** `Refresh` disabled (`disabled: true` -> `false`) with `"Updating — showing information from ..."` across 5 widgets. Creating `[UI-TEST] Home Live Hold` (`Urgent`, `2026-12-14`, `Spruce House`) in Tab 2 triggered the hold banner on Tab 1 (`"New items need attention · 56 items in the latest response."` + `Show updated list`) while keeping `View all Needs action (55 items)` frozen until clicked.
- **Defects / Reproduction Steps:**
  1. **`H-02-D1` — `Urgent` task due today is not prioritized at top or badged `Urgent`:**
     - **Steps to Reproduce:** (1) Create a task via `/tasks?workflow=task.create` with `Title = "[UI-TEST] Home Live Hold"`, `Priority = Urgent`, `Due date = 2026-12-14`, `Property = Spruce House`. (2) View `/home` (`Needs action`) after clicking `Show updated list`.
     - **Expected Result:** Task appears under the Urgent top group with an `Urgent` badge and `"3 urgent items — prioritized at the top."`
     - **Actual Result:** Callout remains `"2 urgent items — prioritized at the top."` (only urgent maintenance issues), and `[UI-TEST] Home Live Hold` appears lower under `Dec 14, 2026 / Due today` with no `Urgent` badge.
  2. **`H-02-D2` — Header item count updates before `Show updated list`:** While rows and `View all Needs action (55 items)` stayed frozen behind the hold banner, the header subtitle changed to `"56 items need action."`.
- **Cleanup:** Deleted `[UI-TEST] Home Live Hold` (`task.delete`); Home restored to `55 items`.

### H-03 — Work Queue Sub-tabs, Keyboard Nav & Urgent Split

- **Result:** Partial (functional navigation passed; label/DOM deviations noted)
- **URLs:** `/home`, `/home#needs-review`, `/conversations`, `/tasks`, `/maintenance?record=issue&id=07cb1fa6-a3a8-4e0b-93ea-47e0c79e54fa`, `/money?record=expectation&id=6c18ee88-e6f7-4bd2-b152-36b4146441a2`, `/maintenance?record=issue&id=c9b68458-ba09-4f55-8584-067fe35fdc59#appointment-988c7bfb-bba5-486f-b14d-68118b1b7553`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** Mouse clicks and `ArrowRight`/`ArrowLeft`/`End`/`Home` switched `Needs action` (`55`), `Waiting` (`0`), and `Upcoming` (`4` at 7d, `15` at 30d). Urgent callout (`2`), `Jump to Needs review` (`2` undated tasks), `[UI-TEST] Conversation owner check-in` `View follow-up task` link, `Conversations`/`Tasks` links, and `horizonDays=30` filter preservation on `← Back to Home` all worked cleanly.
- **Deviations:** Cards are whole-card links (no separate `"Review issue"`, `"Record payment"`, or `"View"` buttons); `/maintenance?record=issue` and `/money?record=expectation` render **two** identical `← Back to Home` links.

### H-04 — Full Collection Drill-downs (`/home/collections/:collection`) & 409 Continuation

- **Result:** Pass (minor label note: uses `Refresh collection`, not `Restart collection`)
- **URLs:** `/home/collections/{needs_action,waiting,upcoming,appointments,information_review}?horizonDays=30&...`
- **HTTP Status / Console:** `200 OK` on normal reads; expected `HTTP 409` on stale cursor after Tab 2 task creation; `0` console errors.
- **Observed Behavior:** Tested all 5 collections (`needs_action`, `waiting` `0`, `upcoming` `15`, `appointments` `3`, `information_review` `21`), Property filter (`Birch Townhome` -> `5`), `Horizon` (`7/30/90`), `Page size = 5`, `Next →` / `← Previous`, `← Back to Home`, and `409` continuation recovery (`"This collection changed or its continuation expired. Refresh collection to continue with the same filters."` -> `Refresh collection`).
- **Cleanup:** Deleted temporary cursor task `[UI-TEST] 409 Cursor Temp`.

### H-05 — Money Snapshot & Inventory Links

- **Result:** Pass
- **URLs:** `/money?tab=reporting&fromOn=2026-12-01&throughOn=2026-12-14&propertyState=all&metric=...`, `/home/inventory?occupancy=...`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** `Operating receipts` (`USD 25,405.01` = `USD 25,325.01 rent · USD 80.00 late fees`), `Net expenses` (`USD 13,958.75`), `Security deposit obligations` (`USD 18,750.00`), `View reports`, and Inventory links (`View upcoming vacancies` `scheduled`, `View upcoming leasing openings` `opening`, `Vacant rental units` `vacant` `7`, `Unknown occupancy` `unknown` `0`) all routed cleanly with period context preserved (`From`/`Through` inputs appear on Reporting when `Period = Custom`).

### H-06 — Unpaid Late-Fee Action Rows

- **Result:** Partial (`View all N late fees` `#rent-period-late-fees` not present in single-fee-per-period demo data)
- **URLs:** `/home?propertyId=809ec13b-be81-41e8-92a2-727703d4b4ab&...`, `/money?record=late_fee_assessment&id=c7ac13ae-831a-47c1-bd99-a0b7e1236e2d`, `/money?record=late_fee_receipt&id=48bd27c1-84c5-4896-8513-c4a571370f46`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** Birch Townhome row rendered `Overdue rent USD 1,950.00`, `Unpaid late fees USD 100.00`, `Total due USD 2,050.00`, `Review late fee · Dec 13, 2026`. Recording a partial `USD 25.00` check payment updated Home live (`Unpaid late fees USD 75.00`, `Total due USD 2,025.00`, `Operating receipts USD 2,055.00`). *(Untested branch: no period had `>1` fee assessment for `#rent-period-late-fees`; to be covered when creating a second assessment in `M-03`.)*
- **Cleanup:** Voided receipt `48bd27c1-...`; Birch Townhome restored to `USD 100.00` / `USD 2,050.00`.

### H-07 — Home Inventory Sub-views (`/home/inventory`)

- **Result:** Pass
- **URLs:** `/home/inventory?occupancy={vacant,unknown,scheduled,opening}`, `/properties/:propertyId/units#rental-:spaceId`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** Verified `vacant` (`7`), `unknown` (`0`), `scheduled` (`0`), `opening` (scoped `0` -> `Show all properties` -> `3`), `Restart inventory with current filters`, `#rental-:spaceId` deep links (`Review leasing opening`, `Review occupancy and availability`), and contextual back links (`← Back to Properties` from `/properties` vs `Return Home` from `/home`).

### PR-04 — Provider Categories Catalog (`/settings/provider-categories`)

- **Result:** Partial (`<History>` order defect `PR-04-D1`)
- **URLs:** `/settings/provider-categories`, `/providers?workflow=provider.category.{create,patch,archive,restore}`, `/providers?categoryId=00000000-0000-4000-8000-000000000307`
- **HTTP Status / Console:** `200`/`201`; `0` console errors.
- **Observed Behavior:** Baseline had 8 active categories (`[UI-TEST] After-hours access` pre-existing + 7 seeded). Created `[UI-TEST] Testing Maintenance Category`, edited to `[UI-TEST] Testing Maintenance Category Updated` (`bf60c235-e833-4066-8b70-ad10cf83ef91`), checked active count link (`5 providers` on General maintenance -> `/providers?categoryId=...`), archived (moved to `Archived categories (1)`), and restored (`9 active`).
- **Defect `PR-04-D1` — `<History>` renders oldest-first despite `"Recorded changes, newest first."`:**
  - **Steps to Reproduce:** (1) Open `/settings/provider-categories`. (2) Expand `<History>` on a created-then-edited category.
  - **Expected:** `Provider category updated` appears above `Provider category created`.
  - **Actual:** `Created (8:02 PM)` appears above `Updated (8:03 PM)`. Same in `PR-03`.

### PR-01 — Provider Directory Filters (`/providers`)

- **Result:** Pass
- **URLs:** `/providers` (`?q=`, `?selectionStatus=preferred|neutral|avoid`, `?categoryId=`, `?archiveState=archived|all`, `?categoryState=categorized|uncategorized`, `?service=`, `?serviceArea=`, `?hasReference=true`, `?propertyId=`)
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** Baseline showed `25 providers on this page` (`50/page` limit). Search, Preference (`Preferred: 5`, `No preference: 17`, `Avoid: 3`), Category (`Plumbing: 3`), `More filters (N)` badge increments, `Clear filters`, and `Manage provider categories` link all worked accurately.

### PR-02 — Create, Edit, Duplicate Check, Official IDs & Archive/Restore

- **Result:** Partial / Confirmed Defects (`PR-02-D1..D3`)
- **URLs:** `/providers?workflow=provider.{create,designate,profile.patch,archive,restore}`, `/providers/68ccf299-458e-482b-8267-59ca28abe29b/details`, `/parties?identity=...`
- **HTTP Status / Console:** `200`/`201` on CRUD; **`404 GET /api/providers/3ff306eb-6899-40a8-a45e-9819499a5340`** on `provider.designate`; `0` console errors.
- **Observed Behavior:** `<ProviderIdentityPicker>` reuse + back, `Business`/`Individual`, `Preferred`/`Avoid` conditional `Preference reason`, masked Official ID input/reveal (`Show ID number` / `Hide ID number`), duplicate gate (`Clearwater Plumbing (Demo)`), `Edit provider`, `Follow-ups` (`View provider tasks`/`conversations`, `Record conversation`, `Add task`), and `party.archive` restore guard (`"Restore this contact first."`, disabled button until contact restored) all passed. Kept `[UI-TEST] Apex Repair Co` (`68ccf299-458e-482b-8267-59ca28abe29b`) & `[UI-TEST] Avoided Contractor` (`300a3597-448b-4e3f-9cbc-f47d3ebd316e`, no Official IDs) active for `MT-03`; archived `[UI-TEST] Temp Archive Provider` (`5f060d1f-...`).
- **Defects / Reproduction Steps:**
  1. **`PR-02-D1` — Selecting non-provider party in `<ProviderIdentityPicker>` causes `404 GET /api/providers/:id`:**
     - **Steps to Reproduce:** Open `/providers?workflow=provider.create` -> `Use an existing person or business` -> select `Morgan Chen (Demo)`.
     - **Actual Result:** Loads `provider.designate` while issuing failing `404 GET /api/providers/3ff306eb-6899-40a8-a45e-9819499a5340`.
  2. **`PR-02-D2` — Raw Official ID validation field tokens:** Submitting `Add official ID` empty shows `"Choose or enter official ids 1 · document type."` and `"Choose or enter official ids 1 · last four."`.
  3. **`PR-02-D3` — Duplicate `"Preference"` label:** `"Categories and preference"` region and `<select>` `"Preference"` share the accessible label `"Preference"`.

### PR-03 — Provider Categories & Sub-record Lifecycles (`/providers/:id/details`)

- **Result:** Partial / Confirmed Defects (`PR-03-D1..D3`)
- **URLs:** `/providers/68ccf299-458e-482b-8267-59ca28abe29b/details?history=true`
- **HTTP Status / Console:** `200`/`201`; `0` console errors.
- **Observed Behavior:** Verified `Show archived records` (`?history=true`), `Assign`/`Remove`/`Restore assignment` + archived catalog branch (`"The catalog category is archived."` -> **`Restore catalog category`** button), all 5 child sections (`Services`, `Service areas`, `References` `mailto:`/`tel:`, `Reputation links` `_blank` + `sourceName` clear on `Other`->`Google`, `Other work` `<ProviderPropertyPicker>`), and `Work history` (`<ProviderEngagements>` + `<WorkJournal provider />` on `Clearwater Plumbing`).
- **Defects / Deviations:**
  1. **`PR-03-D1` — Post-submit `Back to provider` drops `?history=true`:** Completing `Archive category assignment` or `Edit service` links back to `/providers/:id/details` without `?history=true`, resetting `Show archived records`.
  2. **`PR-03-D2` — `<History>` renders oldest-first** (same as `PR-04-D1`).
  3. **`PR-03-D3` — `Add reputation link` displays `Source name` initially when `Source kind` is `"Choose…"`** until explicitly switched to non-`other`. *(Also note: `Archive service` lacks a Reason field unlike `Archive category assignment`.)*

### T-01 — Tenant Default Roster & Search (`/tenants`)

- **Result:** Pass
- **URLs:** `/tenants`, `/tenants?q=Ma`, `/tenants?archived=true`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** `16` active tenants loaded (`12` seeded + `4` pre-existing `[UI-TEST]`). 1-char `"M"` showed `"Type at least 2 characters to filter by name."`; `"Ma"` returned `3`; `Include archived tenants` and `Clear filters` worked cleanly.

### T-02 — Create Tenant & Duplicate Confirmation

- **Result:** Partial (`T-02-D1` raw Official ID tokens)
- **URLs:** `/tenants?workflow=tenant.create`, `/tenants?identity=38d7fb6f-4d52-448f-a838-00dcf73bdbb1`
- **HTTP Status / Console:** `200`/`201`; `0` console errors.
- **Observed Behavior:** Empty submit validation, `"Alex Morgan"` duplicate alert (`confirmedNewParty` checkbox), and creation of `[UI-TEST] Jordan Avery B4` (`38d7fb6f-4d52-448f-a838-00dcf73bdbb1`) passed. **Defect `T-02-D1`:** Missing Official ID fields render `"Choose or enter official ids 1 · document type."` and `"Choose or enter official ids 1 · last four."`.

### T-03 — Edit Tenant, Official IDs & Contacts (`/tenants?identity=:id`)

- **Result:** Partial (minor UI/label issues)
- **URLs:** `/tenants?identity=38d7fb6f-4d52-448f-a838-00dcf73bdbb1`
- **HTTP Status / Console:** `200 OK` on updates; expected `409 Conflict` when attempting to remove primary email while secondary exists (`"If it is primary and other contacts of the same type exist, make another primary first."`); `0` console errors.
- **Observed Behavior:** Renamed to `[UI-TEST] Jordan Avery B4 Updated` (`party.patch`), full `<ContactList>` add/edit/make-primary/primary-guard/remove/restore, Official ID + preferences persistence (`tenant.profile.patch`, cleared `Do not contact` back to allowed), quick-action links (`Start lease draft`, `Record conversation`, `Add task`), and hiding Official ID/preferences buttons when archived all passed. Minor labels: `"Preferred contact method id"` exposes `"id"`, and `Edit official IDs` / `Edit tenant preferences` target the same combined `tenant.profile.patch` form.

### T-04 — Tenant Archive Blocker & Restore

- **Result:** Pass
- **URLs:** `/tenants?workflow=tenant.archive&target=798f881e-4440-4176-b7fa-3530bc362d66` (`Alex Morgan`), `/tenants?archived=true`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** `Alex Morgan (Demo)` `Archive tenant` button disabled with `"Review current or scheduled lease participation before archiving."` + `View lease participation` link. Unlinked `[UI-TEST] Jordan Avery B4 Updated` archived -> hidden from default -> shown under `?archived=true` (edit buttons hidden) -> restored back to active for `L-02`.

### T-05 — Shared Parties Multi-Role Reuse (`/parties`)

- **Result:** Partial / Confirmed Defects (`T-05-D1`, `T-05-D2`)
- **URLs:** `/parties` -> `/tenants`, `/parties?identity=3ff306eb-6899-40a8-a45e-9819499a5340`, `/parties?workflow=party.create`, `/parties?identity=95f9bc57-0ef7-4d9d-8f47-e7a96f229df5`
- **HTTP Status / Console:** Zero `404` on `/api/tenants/:id` for non-tenant `Morgan Chen (Demo)`; **`409 Conflict`** on unguarded `party.archive`; `0` console errors.
- **Observed Behavior:** `/parties` redirected to `/tenants`; Owner `Morgan Chen (Demo)` exposed `Add tenant role` / `Add provider role` without spurious `404`; created `[UI-TEST] Multi-Role Party` (`95f9bc57-0ef7-4d9d-8f47-e7a96f229df5`) via `party.create`, designated Tenant + Provider roles, verified shared primary email across all 3 views with zero duplication, and archived both roles + identity cleanly.
- **Defects / Reproduction Steps:**
  1. **`T-05-D1` — Post-submit `party.create` links `"Back to tenant"` -> `/tenants`:** Creating `[UI-TEST] Multi-Role Party` on `/parties?workflow=party.create` displays `"Contact saved"` with `"Back to tenant"` targeting `/tenants` instead of `/parties?identity=:id`.
  2. **`T-05-D2` — `party.archive` submits without pre-submit role blocker and returns `409`:** Attempting `Archive person or organization` on an identity with active Tenant/Provider roles enables `Archive identity` and fails with `HTTP 409 Conflict` instead of disabling submit with role links (unlike `T-04`/`PR-02`). Also noted owner guidance `"To add as a property owner..."` did not display on `Morgan Chen (Demo)` (already owner) until both Tenant & Provider roles were assigned on `Multi-Role Party`.

### P-01 — Portfolio Status Pills, Filters & Pagination (`/properties`)

- **Result:** Partial / Confirmed Defects (`P-01-D1`, `P-01-D2`)
- **URLs:** `/properties`, `/home/inventory?occupancy=opening`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** Baseline showed `15 active properties · 18 active rental units` (`17`/`21` at end of Batch 5). All 8 status pills forced `state=active`, `<CoveragePreview>` cards, `Status`, `Ownership` (`ownershipContext=mixed`), `Occupancy`, `Availability` + `About availability`, `Needs review`, `Clear filters`, and `View all openings` (label differs from plan `View upcoming leasing openings`) worked. (`>=50` page size: pagination not shown at 15–17 rows.)
- **Defects / Reproduction Steps:**
  1. **`P-01-D1` — Clicking a second status pill merges prior filter params:** Click `Occupancy not set` (`?state=active&occupancy=unknown`), then click `Available now` -> URL becomes `?state=active&occupancy=unknown&availability=available_now` instead of resetting `occupancy`.
  2. **`P-01-D2` — `Find a property` search input ignores typing and `Enter`:** Typing `"Maple"` and pressing `Enter` keeps URL at `/properties?state=active` with `15 matching properties` (only direct `?q=Maple` URL navigation filters to `1` and reveals `Remove search`).

### P-02 — Create Property (Single-Unit & Multi-Suite Branches)

- **Result:** Partial / Confirmed Defects (`P-02-D1`, `P-02-D2`)
- **URLs:** `/properties?workflow=portfolio.property.create`
- **HTTP Status / Console:** `200`/`201` on creates; `PUT /api/operator/recovery/:id` -> `422` on share `120%`.
- **Observed Behavior:** Empty validation (`"Please review your form"`), type switching (`single_family_home`/`condo`/`townhome`/`office`), `Customize rental details` / `Use default rental`, `whole_office` vs `office_suites` + `Add suite`/`Remove suite`, `Initial occupancy and availability`, `Time zone override`, and `<OwnershipFields>` (`You`, existing owner, inline `[UI-TEST] B5 Owner`, `<100%` error) passed. Created `[UI-TEST] B5 Single Home` (`b72949ce-e3b6-41d5-a0b7-bea9ed493ccf`), `[UI-TEST] B5 Office Suites` (`341d667c-e128-4b94-a0ea-6864462b228c`), and `[UI-TEST] B5 Disposal House` (`c7aebc38-0feb-447e-bbfb-4c2e31986f65`).
- **Defects / Reproduction Steps:**
  1. **`P-02-D1` — `Create another property` on completion receipt is a no-op:** Clicking `Create another property` on `"Property saved"` leaves URL at `/properties?workflow=portfolio.property.create` without resetting to a new form.
  2. **`P-02-D2` — Ownership share `>100%` triggers recovery `422` alert:** Entering `120%` and submitting/autosaving triggers `PUT /api/operator/recovery/:id` `422` (`"Recovery payload does not match the registered form."`) alongside inline share validation.

### P-03 — Property Workspace Sub-tabs (all 6)

- **Result:** Fail (`P-03-D1`, `P-03-D2`)
- **URLs:** `/properties/:id/{overview,units,leases,money,maintenance,conversations}`, `/properties/:id`, `/properties/:id/setup`, `/leasing`, `/leases` (`404`)
- **HTTP Status / Console:** `200 OK` on all 6 tabs and `/leasing`; **`404 Not Found` on `/leases`**.
- **Observed Behavior:** `/properties/:id` and `/setup` redirected to `/overview`; Quick actions (`Record expense`, `Add task`, `<History kind="property" />`, `Property status summary`), `/leases` (`Current leases only` toggle default unchecked, `<InspectionWork>`, `<PropertyLeaseDrafts>`), `/maintenance`, `/conversations`, and `/leasing` `Create lease draft` all worked.
- **Defects / Reproduction Steps:**
  1. **`P-03-D1` — `/leases` returns `404 Page unavailable`:** Navigating directly to `http://localhost:18802/leases` returns `404` instead of redirecting to `/leasing`.
  2. **`P-03-D2` — Property `/money` tab ignores reversed dates (`fromOn > throughOn`):** Setting `Money from = 2026-12-31` and `Money through = 2026-01-01` renders no validation error (continues showing `"Choose an explicit period to read money activity."`).

### P-04 — Suites / Units CRUD & Archive Blockers

- **Result:** Pass
- **URLs:** `/properties/341d667c-e128-4b94-a0ea-6864462b228c/units`, `/properties/c8f5b8d3-ccfa-455a-8ea4-f1702084e8ad/units`
- **HTTP Status / Console:** `200`/`201`; `0` console errors.
- **Observed Behavior:** `Add suite` (`Suite 103`), `Edit suite` (`Suite 103 Updated`), `Archive suite`, `Restore suite` (no confirm checkbox needed on restore), and re-archiving succeeded. Archiving `Suite 101` while last active suite disabled submit (`"Resolve before archiving: This is the last active suite."`); archiving leased unit (`UI Test Suite 1`) disabled submit (`"Resolve the signed lease before archiving this rental. Review signed lease"`). Kept `Suite 101` & `Suite 102` active for Batch 6.

### P-05 — Occupancy & Availability Lifecycle + Scheduled Transitions

- **Result:** Pass (minor completion label note: `View rental` instead of `Back to property`)
- **URLs:** `/properties/b72949ce-e3b6-41d5-a0b7-bea9ed493ccf/units#rental-c00d8841-e060-4b55-b47a-0aa606ea8528`, `Maple House /units`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** Classified `Not set` -> `Vacant` (`Set occupancy` prefilled `effectiveOn=2026-12-14`, `Correct an error` hidden before classification), toggled `Correct occupancy` (`Vacant`->`Occupied`->`Vacant` with reason), verified live `"After saving: ..."` preview on availability changes, scheduled 2 future occupancy changes (`Dec 24`, `Jan 3`) confirming earlier entry disables edit/cancel with guidance while latest exposes `Edit`/`Cancel`, cancelled both cleanly, and verified `Occupancy recorded by lease · View lease` on `Maple House`.

### P-06 — Property Edit, Ownership Replacement & Scheduled Ownership

- **Result:** Pass
- **URLs:** `/properties/b72949ce-e3b6-41d5-a0b7-bea9ed493ccf/overview`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** `Edit property` saved notes and showed `"Incorrect property type or rental layout?"`; `Owners` `Current`/`Former` toggle worked; `Change ownership` triggered `Keep my edits` / `Use owners recorded for this date` diff prompt on date change; scheduled `Dec 29, 2026` ownership, validated past date (`2026-12-10` disabled), rescheduled to `Jan 3, 2027`, and cancelled with confirmation checkbox.

### P-07 — Property Archive Blockers & Restore

- **Result:** Pass
- **URLs:** `Maple House /overview`, `[UI-TEST] B5 Disposal House /overview` (`c7aebc38-0feb-447e-bbfb-4c2e31986f65`), `/properties?state=archived`
- **HTTP Status / Console:** `200`/`201`; `0` console errors.
- **Observed Behavior:** `Maple House` archive blocked by active signed lease link; `[UI-TEST] B5 Disposal House` archive blocked by synthetic open owner concern (`14218c35-...`), then succeeded once dismissed -> visible under `?state=archived` -> `Restore property` -> re-archived cleanly.

### P-08 — Information Review / Coverage Editor (`/coverage/:kind/:id/:area`)

- **Result:** Fail (`P-08-D1`, `P-08-D2`)
- **URLs:** `/coverage/property/{b72949ce,341d667c}/maintenance`, `/coverage/reviews/5d7b68cd-09b9-494f-b896-daf695353292`, `/coverage/space/c00d8841-e060-4b55-b47a-0aa606ea8528/{occupancy,lease,rent,deposit}`
- **HTTP Status / Console:** `POST /api/hosted/drafts/:id/lease` -> `409 Conflict`; `Uncaught Error: Resolve the current attempt or conflict before editing.` (`saved-item-72326cae.js:4`).
- **Observed Behavior:** `<ReviewEditor>` auto-opened on `needs_review` with `<MaintenanceIssuesPreview>`, `Tab` autofilled `"Verified no open or unreported maintenance issues"`, `+30d`/`+90d`/`+6m`/`Clear` presets worked, `Save and close` -> `/coverage/reviews/:id` saved cleanly, `Earlier reviews (N)` disclosed `(1)`..`(3)`, and space coverage `<CoverageResolution>` links resolved accurately.
- **Defects / Reproduction Steps:**
  1. **`P-08-D1` — Stale `evidenceRevision` resolution throws uncaught JS error & jams form:** On `341d667c` maintenance coverage, trigger underlying issue change in Tab B (`cb230119`), submit in Tab A -> click `Use displayed evidence revision` -> click `Record review` -> throws `Uncaught Error: Resolve the current attempt or conflict before editing.` and remains stuck on `"Saving paused. Review the conflict to continue."` (section also still read `"No maintenance issues"` under `Needs review`).
  2. **`P-08-D2` — Deposit `Not applicable` lacks extra conditional sub-field; first `Discard…` hits `409`:** `Not applicable` offers no sub-field beyond the `Review basis` dropdown; clicking `Discard…` -> Recovery `Discard` hit `409` (`"This editor no longer owns the saved form"`) on first click before succeeding on retry.

### O-01 — Owner Directory Filters & Auto-Scope Switch (`/owners`)

- **Result:** Fail (`O-01-D1`)
- **URLs:** `/owners`, `/owners?state=archived&relationshipScope=all&propertyState=all`, `/maintenance?tab=concerns`
- **HTTP Status / Console:** `200 OK` (`GET /api/operator/owners?q=&limit=50&archiveState=archived&relationshipScope=all&propertyState=all` returned `items: []`); `0` console errors.
- **Observed Behavior:** `Search owners`, `Status=Archived` auto-switching `Ownership status` and `Property status` to `All` (note label deviations `Status` / `Property status`), `Clear filters`, `<CoveragePreview>`, and `Owner concerns` header link worked.
- **Defect `O-01-D1` — Archived owners missing from `/owners` directory:** After archiving `[UI-TEST] B5 Disposal Owner` (`6cc2c9a2-2f07-4444-8cbc-453240d0b667`), both `/owners?state=archived&relationshipScope=all&propertyState=all` (`0 matching owners`) and `?state=all` (`13` active only) omitted the archived owner.

### O-02 — Owner Workspace Sub-tabs

- **Result:** Pass (verified 7 routes; minor `Ownership history` heading note)
- **URLs:** `/owners/:id` (-> `/overview`), `/owners/:id/{overview,properties,leases,money,maintenance,conversations,details}`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** Verified all 7 tabs on `Morgan Chen (Demo)` and `[UI-TEST] B5 Owner`. Confirmed **`/owners/:id/details` is the 7th tab (`Details`)** rendering `<OwnerDetails>` rather than redirecting to `/overview`. `Overview` (`Show completed reviews`), `Properties` (`relationshipScope`, `Change ownership`, `<ScheduledOwnership>`; no separate `Ownership history` heading), `Money` (`View owner rent reports`, `<MoneyPeriodFilter>`), and `Conversations` (`Current property activity` vs `Owner-only conversations` + `Record conversation`) all passed.

### O-03 — Owner Contacts, Identity Edit & Archive Blocker (`/owners/:id/details`)

- **Result:** Pass
- **URLs:** `/owners/d0946efe-931a-4b08-93bc-f9dd3e000024/details`, `Morgan Chen /details`, `/owners/6cc2c9a2-2f07-4444-8cbc-453240d0b667/details`
- **HTTP Status / Console:** `200 OK` (`409` expected on primary email removal guard); `0` console errors.
- **Observed Behavior:** Confirmed `Archiving unavailable` is a `<section aria-label="Owner archive status">` (not `<details>`). Tested `Edit name and identity`, `<ContactList>` add/edit/primary-guard (`409`)/make-primary/remove/restore, archived-property current-owner archive blocker on `B5 Disposal Owner` (until replaced with `You`), and `Archive owner` / `Restore owner` / re-archive.

### L-01 — Lease Directory, Grouping, Filters & Inspection Work (`/leasing`)

- **Result:** Pass
- **URLs:** `/leasing`, `/leasing?status={draft,executed,ended,terminated,void}`, `/leasing?propertyId=...&spaceId=...`, `/leasing?due=yes`, `/leasing?inspectionWork=yes`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** Unfiltered grouping (`Drafts`, `Signed`, `Past & void`), all 5 flat `status` grids, `spaceId` multi-unit guard (`B5 Office Suites` 3 selects vs `B5 Single Home` 2 selects), `LeaseNamePicker` (`Include archived`), `due=yes` (`2`), `25/page` pagination (`Showing 1-25` / `Showing 26-26` once 26 leases reached), and `/leasing?inspectionWork=yes` passed. (`More properties` hidden at `18 < 25` properties.)

### L-02 — Draft Lease Lifecycle, Signing Readiness & Utilities

- **Result:** Pass
- **URLs:** `/leasing?workflow=lease.create`, `/leases/:id`
- **HTTP Status / Console:** `200`/`201`; `0` console errors.
- **Observed Behavior:** Draft hides `Renewal options` & `Move-out and lease ending`; validates `endsOn < startsOn`; `lease.term.replace` persists rent (`1200`), deposit (`1000`), `2.5%` deposit interest rate & rule reference, proration, notice, return window; `lease.patch&section=policies` persists `utilities` across reload; `lease.participant.{add,update,remove}` (confirm checkbox), signing blockers (`Business signatory`, `Official ID` on `[UI-TEST] Taylor Lane`), `DraftRentalReview` overlap warning (`845129ab`), and Draft `lease.void` all passed.

### L-03 — Lease Signing, Historical Signing & Start-Date Correction / Void

- **Result:** Partial / Critical Defect (`L-03-D1`)
- **URLs:** `/leases/eab30744-f041-47dc-a6c4-ceb08109738b`, `/leases/ef3da813-ee52-47bf-8fd9-e385756c3728` (`Suite 102`), `/leases/22a0383b-3583-498c-9614-07f03054352e` (`Voided`), `/leases/706a63b3-80e4-4754-9e72-f3095ad2be54` (`L6 Termination Lease`)
- **HTTP Status / Console:** **`HTTP 500`** on `GET /api/spaces/bad2e95e-c438-4a53-bd94-a0a3a280be95/status` and **`HTTP 400`** on `GET /api/properties/341d667c-e128-4b94-a0ea-6864462b228c` (`"Space status records are missing"`).
- **Observed Behavior:** Executed `Suite 101` lease, voided same-day executed `L3 Void Test Lease 2`, created replacement (`&replacesLeaseId=`), verified `Voided successors`, and verified `historicalSigning` (`Review occupancy` + `portfolio.occupancy.correct` / `lease.patch` links).
- **Defect `L-03-D1` (Critical) — `lease.correct_start_date` forward on same-day executed lease deletes space status:**
  - **Steps to Reproduce:** (1) Execute same-day lease `ef3da813-ee52-47bf-8fd9-e385756c3728` on `B5 Office Suites · Suite 102` (`2026-12-14`..`2027-12-13`). (2) Run `lease.correct_start_date` moving start/occupancy date forward to `2026-12-15`. (3) Open `/properties/341d667c-e128-4b94-a0ea-6864462b228c/units` or try voiding `ef3da813`.
  - **Actual Result:** `Suite 102` lacks a space status record (`GET /api/spaces/bad2e95e-.../status` -> `500`, `GET /api/properties/341d667c-...` -> `400 "Space status records are missing"`), breaking `/units` and blocking void on `ef3da813`.

### L-04 — Signed Lease Operating Notes, Rent Schedule, Deposit, Statement & Sub-routes

- **Result:** Pass
- **URLs:** `/leases/eab30744-f041-47dc-a6c4-ceb08109738b/{overview,participants,terms,renewals,termination,money,inspections,documents,history}`
- **HTTP Status / Console:** `200 OK` on all 9 sub-routes; `0` console errors.
- **Observed Behavior:** `Record operating note` + `Correct operating note` (hides edit once superseded), `Set up rent schedule` (prorated `Dec 14-31 USD 720.00` + `Jan-Dec 2027 USD 1,200.00`) + `Update rent schedule` hidden when `up_to_date`, `USD 1,000.00` deposit receipt (`f311b31b-...`), `LeaseRentStatement`, `LeaseLevelWaiverPanel` (`Waive`/`Resume`), `Corrections & voiding` blockers, and `Record conversation`/`Add task` header links all passed.

### L-05 — Renewal Options, Renewal Draft & Deposit Carry-Over

- **Result:** Pass
- **URLs:** `/leases/eab30744-f041-47dc-a6c4-ceb08109738b#lease-renewals`, `/leases/9482c380-26e8-4f19-90d9-94dd49a69604`
- **HTTP Status / Console:** `200`/`201`; `0` console errors.
- **Observed Behavior:** `Add`/`Edit`/`Decide` renewal option (exercise -> `Correct renewal decision` -> re-exercise), `Create renewal draft`, `Renewal occupancy review`, sign successor (`9482c380`), `RenewalMoneyReview`, and `RenewalDepositCarryOver` (`Carry over prior deposit (USD 1,000.00 held)` -> `3f58d176-f4b3-459c-8e40-5442cc33f674`) all passed cleanly.

### L-06 — Move-Out, Early Termination Cases & Hash Anchors

- **Result:** Pass
- **URLs:** `/leases/706a63b3-80e4-4754-9e72-f3095ad2be54`, `/leases/ab2c9d1f-0441-4116-ae4c-4c991996db6b`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** `#move-out`/`#lease-renewals`/`#condition-reports` auto-opened enclosing `<details>`; Case 1 (`Propose`->`Decline` collapse), Case 2 (`Propose`->`Accept`->`Propose replacement`->`Withdraw`->`Rescind`), Case 3 (`Complete termination` `firstVacantDay=2026-12-14`), `LeaseExitRentReview`, `Correct move-out date`, and `Record early move-out` + `Record lease end` (on `ab2c9d1f`) all passed.

### L-07 & L-08 — Documents, Walkthrough Inspections, Observations, Corrections & Comparison

- **Result:** Partial / UI Defects (`L-08-D1`, `L-08-D2`)
- **URLs:** `/inspections/{bd075274,48b42562,4fc6b681,e7c08c2a}`
- **HTTP Status / Console:** `200`/`201` (expected `409` on two-tab field conflict test); `0` JS errors.
- **Observed Behavior:** Document upload/download/metadata, pre-move-in (`bd075274`) & post-move-out (`e7c08c2a`) creation/`"Resume…"`/`"View finalized…"`, `/leasing?inspectionWork=yes`, areas/filters/`sessionStorage`, two-tab `409` field conflict (`Use current value` / `Keep my edit`), `Save and next`, `Mark completed`/`Reopen`, evidence attach/archive, acknowledge, finalize + `timingExceptionReason`, `InspectionPrint`, `InspectionHandoff`, report-issue/add-task links, finalized correction (`48b42562`) + `AbandonCorrection` (`4fc6b681`), and `inspection.comparison.review` (`Possible_tenant_damage` / `Unchanged`) all succeeded.
- **Defects / Reproduction Steps:**
  1. **`L-08-D1` (High CSS/Layout) — Inline observation edit `<aside>` occludes controls:** While editing an observation inline on `/inspections/:id`, `"Save or cancel these edits before finalizing:"` expands over the Walkthrough controls and inline edit inputs/buttons underneath (`ELEMENT_OCCLUDED`), blocking pointer clicks until keyboard navigation is used.
  2. **`L-08-D2` (Minor Formatting) — Raw enum/timestamp in Acknowledgments:** Displays `"Primary_tenant"` and raw ISO timestamp `"2026-12-15T04:59:55.557Z"`.

### L-09 — Inspection Templates (`/leasing?templates=true`)

- **Result:** Pass
- **URLs:** `/leasing?templates=true` (`cb89d7d9-2edb-4a91-9ffa-c89e49426a18`, `bf9951ef-59b7-46cf-b643-d4c1d6a13f70`)
- **HTTP Status / Console:** `200`/`201`; `0` console errors.
- **Observed Behavior:** Local search, `Applies to`, `Include archived`, Create, Duplicate (`&copy=`), Edit, Archive, Restore, `← Back to Leasing`, and checklist preview on report creation all passed cleanly. *(0 new drafts left in `/settings/recovery`.)*

### M-01 — `Rent` Tab, Grouped Lists & Payment Lookup (`/money?tab=rent`)

- **Result:** Partial (`L-03-D1` property cascade)
- **URLs:** `/money?tab=receipts` (-> `/money?tab=rent`), `/money?tab=rent&cursor=...`, `/money?tab=rent&leaseId=eab30744-f041-47dc-a6c4-ceb08109738b`
- **HTTP Status / Console:** `200 OK` (`HTTP 400` on `GET /api/properties/341d667c-e128-4b94-a0ea-6864462b228c` due to `L-03-D1`); `0` console errors.
- **Observed Behavior:** Confirmed 4 primary tabs + 4 Rent sub-tabs, `?tab=receipts` redirect, 5/page `PropertyRentGroup` pagination, `RentGroupedLists`, `RentPaymentLookup` (`1950`, date range, `Voided and returned`), `status=voided` disabling `Payment timing`, tab-switch query hygiene, and `RentScheduleCheck` (`"The rent schedule is up to date."`). Selecting `[UI-TEST] B5 Office Suites` hit `L-03-D1` (`400 Space status records are missing`, `"Retry loading units"`).

### M-02 — Rent Expectation, Receipts, Adjustments & NSF Return

- **Result:** Partial (`M-02-D1` older-period credit application `409`)
- **URLs:** `/money?record=expectation&id=1887e29f-4c77-46c0-a316-5a9aa37b7999`, `/money?record=receipt&id=20470796-3fe3-48a9-bed1-386a3192c693`, `/money?tab=rent&leaseId=919903cf-2242-48d0-84bf-bc9320c94964`
- **HTTP Status / Console:** `200`/`201` (unexpected `409` on applying Dec 15 overpayment credit to `Nov 1-7`); `0` console errors.
- **Observed Behavior:** Tested unallocated validation, partial payment (`f0287820`), void & replace (`20470796`), NSF return, timeliness `Mark`/`Clear missed`, adjustment create/void (`776944d2`), `"Allocate remaining..."`, overpayment credit `USD 50.00` (`4f2bd18e`) -> `Apply tenant credit` (`201` on `Nov 15-21` `bcb871d4`), and expectation void (`e374330f`).
- **Finding `M-02-D1`:** Attempting to apply `USD 50.00` Dec 15 credit (`4f2bd18e`) to earlier open expectation `Nov 1-7` (`6c18ee88`) returned `HTTP 409 Conflict` on `/rent-credits/preview` and `/rent-credits/apply`, whereas applying to `Nov 15-21` (`bcb871d4`) succeeded (`201`).

### M-03 — `Late fees` Tab (`/money?tab=late_fees`) & `H-06` Check

- **Result:** Partial / Confirmed Defects (`M-03-D1`, `M-03-D2`)
- **URLs:** `/money?tab=late_fees`, `/money?tab=late_fees&leaseId={919903cf,bca1b553}`, `/money?record=late_fee_receipt&id=dd957eb8`
- **HTTP Status / Console:** `200`/`201`; `0` console errors.
- **Observed Behavior:** `useAutoLateFeeSync` (`POST /api/late-fees/sync` -> `200`), `NightlyLateFeeStatus` (`"Nightly assessment status is unavailable."`), all 4 formula branches & 3 bases + policy void, calculation breakdown (`USD 6.00`), lease waiver/revoke, partial waive (`USD 4.00` on `96141dce`), void (`ec7355de`), multi-fee receipt (`88d9d77b`) & void, and combined payment (`f7bad9f3` rent + `dd957eb8` late fee -> `"Combined payment"` banner) passed.
- **Defects / Deviations:**
  1. **`M-03-D1` — Manual `finance.late_fee_assessment.create` unsupported in UI (blocks `H-06` multi-fee `>=2` check):** `/money?workflow=finance.late_fee_assessment.create` renders `"Unsupported Money command."` and no manual assessment button exists (`sync` caps at 1 active assessment per rent period).
  2. **`M-03-D2` — Stale `"Applied"` status on voided late-fee receipt:** After voiding `88d9d77b` and returning to `/money?tab=late_fees&leaseId=bca1b553`, `Remaining balance` reverted to `USD 10.00` while `Fee payments` displayed `"Applied"` until a full reload updated it to `"Voided"`.

### M-04 — `Expenses` Tab, Duplicate Review, Refunds & Replacements

- **Result:** Partial (`L-03-D1` cascade breaks unfiltered `finance.expense.create` Property dropdown)
- **URLs:** `/money?tab=expenses`, `/money?record=expense&id={ffeb6c64,ed23abce}`, `/money?file=5a20131b-5436-440f-8289-e232bade1c03`
- **HTTP Status / Console:** `200`/`201` (unfiltered `expense.create` hit `400 GET /api/properties?status=active&pageSize=100` due to `L-03-D1`); `0` console errors.
- **Observed Behavior:** All filters (`search`, `propertyId`, `spaceId`, `categoryId`, `providerPartyId`, `paidByKind`, `paidByPartyId`, `paidFrom/To`, `hasEvidence`, `status=voided`), `leaseId` scope notice, empty validation, `openExpenseSetup` draft preservation, duplicate check (`ExpenseDuplicateReview`), `categoryChangeReason`, refund create/void/replace (`Void expense` hidden while active refund > 0), upload + `?file=:id` (`FileMetadata`) + archive (`Archived evidence history`), task create/cancel, and void + replacement expense (`8eb02d0c`) passed. Active `[UI-TEST] M4 Paid Expense` (`ffeb6c64`, `USD 88.00` on `B5 Single Home`) kept for `MT-04`.

### M-05 — `Deposits` Tab, Account Creation, Receipts & NSF

- **Result:** Pass
- **URLs:** `/money?tab=deposits`, `/money?record=deposit&id=17cf5def-1ed1-40a5-a54a-3fc376e67d2f`
- **HTTP Status / Console:** `200`/`201`; `0` console errors.
- **Observed Behavior:** Verified `DepositQueue` filters/shortcuts, `DepositLeasePicker`, deposit account creation (`17cf5def` on `L6 Termination Lease`), `USD 1,000.00` held receipt, extra `USD 100.00` overage receipt (`366c487a`) void -> replacement (`9b146315`) -> inline `DepositReceiptNsfAction`, `DepositTimeline`, and `Voided payment history (2)`. (`Suite 101` carried-over deposit `3f58d176` left untouched for `M-11`.)

### M-06 — Deposit Settlement Lifecycle, Interest Calculator, Notice/Dispute & Statement

- **Result:** Partial (`M-06-D1` post-delete redirect error on `deposit_deduction.delete`)
- **URLs:** `/money?record=settlement&id={b60c547c,d92e2314}`
- **HTTP Status / Console:** `200`/`201`; `0` console errors.
- **Observed Behavior:** Verified `create` & `create_for_lease` (from `L6 Termination Lease` comparison), patch, deduction create/update/delete + source add/delete (`ffeb6c64`) + evidence upload/blocker clear (`deductionsBlockApproval`), `Simple interest calculator` (`principal=1000.00`, `200 bps`, `30 days = USD 1.64`, `Clear calculator`, `Override reason`), `approvalFingerprint`/`reviewSource`, `SettlementNoticeAndDisputePanel`, `RefundDeliveryStatusControl` (`Issued->Cleared`), partial refund/void/replace + remainder, `Complete`, `DepositStatement` (`DS-B60C547C7499`), void & replacement (`d92e2314`).
- **Defect `M-06-D1`:** Deleting deduction `df77f752` succeeded on backend, but left the workflow page on the same URL rendering `"This child does not belong to the selected money aggregate."` instead of redirecting or showing `"Back to settlement"`.

### M-07 — `Scheduled checks` Tab (`/money?tab=checks`)

- **Result:** Partial (`M-07-D1` unavailable property/payer labels on `status=scheduled`)
- **URLs:** `/money?tab=checks`, `/money?tab=checks&status=scheduled`, `/money?record=check&id={482a21e9,867b3281,5930703c,d19fc059}`
- **HTTP Status / Console:** `200`/`201`; `0` console errors.
- **Observed Behavior:** All filters, scheduled check -> Home `Upcoming` task/reminder (`c0d6aa1b`) -> `void` dismiss/cancel sync, `deposit` -> `return` -> `replace` (`5930703c`) lineage, and `"Link existing receipt"` (`d19fc059` + `b0d03b98`) passed.
- **Defect `M-07-D1`:** Filtering `/money?tab=checks&status=scheduled` renders `"Property name unavailable"` and `"Payer name unavailable"` on check cards.

### M-08 — `Owner reports` Tab & Verify Modes (`/money?tab=reports`)

- **Result:** Pass
- **URLs:** `/money?tab=reports`, `/money?record=report&id={0b5dcf15,177a0c5b,8972278e}`
- **HTTP Status / Console:** `200`/`201` (`409` guard when testing adoption of replacement receipt); `0` console errors.
- **Observed Behavior:** Filters, payment method switching, patch, `evidenceCount === 0` blocker, upload (`228d9d0e`), **Create new receipt** (`0b5dcf15`), **Explicit adoption (`Link an existing receipt`)** (`177a0c5b` + `ffe4b04b`), reject + archived evidence (`&reportEvidence=true`) + `"Record correction report"` (`&replacesReportId=`) all passed cleanly.

### M-09 — `Expense categories` Tab (`/money?tab=categories`)

- **Result:** Pass
- **URLs:** `/money?tab=categories`, `/money?record=category&id=2fa50c0e-025c-4b26-a212-c39623e5cc6b`
- **HTTP Status / Console:** `200`/`201`; `0` console errors.
- **Observed Behavior:** Created `[UI-TEST] Testing Fees`, edited/restored name, archived with required reason, and restored cleanly.

### M-10 — `Reports` Tab & Drill-Downs (`/money?tab=reporting`)

- **Result:** Partial (`M-10-D1` no-op click on `View approved refunds awaiting payment`)
- **URLs:** `/money?tab=reporting`, `/money?tab=reporting&report={income,deposits,outstanding}`
- **HTTP Status / Console:** `200 OK` (expected `409` on stale `sourceRevision`); `0` console errors.
- **Observed Behavior:** Exact MTD Home parity (`Operating receipts USD 25,905.01`, `Net expenses USD 14,091.75`, `Deposit obligations USD 19,920.00`), optgroups, period presets + reversed-date validation, `propertyState`/`ownerId`/`leaseId` scopes, all `income`/`deposits`/`outstanding` drill-downs, and `409` staleness banner (`"Restart reporting with these filters"`) passed.
- **Defect `M-10-D1`:** Clicking `View approved refunds awaiting payment` (`accountView=refund_due`) on `/money?tab=reporting&report=deposits` leaves URL unchanged without navigating (direct href navigation works). *(Confirmed `/settings/recovery` has `0 forms`.)*

### M-11 — Deposit Carry-Over Restart Regression

- **Result:** Pass (incidental `L-03-D1` `400` on `B5 Office Suites`)
- **URLs:** `/`, `/leases/eab30744-f041-47dc-a6c4-ceb08109738b`, `/leases/9482c380-26e8-4f19-90d9-94dd49a69604`, `/money?record=deposit&id={f311b31b,3f58d176}`, `/settings`
- **HTTP Status / Console:** `200 OK` across all routes (incidental `400 GET /api/properties/341d667c-e128-4b94-a0ea-6864462b228c`); `0` console errors.
- **Observed Behavior:** Captured forced backup (`8f176e77-a4fa-4062-bbe0-de9f1a4039a8`), restarted `epm-local-operator` container, and reopened workspace with no `HostedConfigurationError` or `"Financial command history is invalid"`. Prior lease `eab30744` & deposit `f311b31b` retained `Transferred out USD 1,000.00`, successor `9482c380` & deposit `3f58d176` retained `Transferred in USD 1,000.00`, and `/settings` reported `✓ Protected` with verified point `2026-12-15T05:59:33.689Z`. *(Minor DOM note: recovery point radio inputs had empty/null `value` attributes.)*

### MT-01 — `Issues` Filters, Sorting & Pagination (`/maintenance`)

- **Result:** Pass
- **URLs:** `/maintenance`, `/maintenance?propertyId=...&status=open%2Cin_progress%2Cresolved`
- **HTTP Status / Console:** `200 OK` (`GET /api/maintenance-issues?pageSize=25`, 12 items); `0` console errors.
- **Observed Behavior:** All 4 `status` checkboxes default-checked with no URL param; `propertyId`, `spaceId`, `category`, `priority`, `sortBy` (`priority`, `reported_newest`, `reported_oldest`, `updated_newest`), `search`, `More filters` (`reporterRole`, `reporterSubjectKind`, `reporterPartyId` + `Load more contacts` 51->58, `reportedFrom/To`, `appointmentFrom/To`, `hasEvidence`, `hasLinkedExpense`, `hasActiveTask`), and `Clear filters` all passed.

### MT-02, MT-03 & MT-04 — Issues Lifecycle, Quotes/Assignments & Maintenance Work

- **Result:** ~~Blocked~~ **Pass (2026-12-15 Retest after `L-03-D1` fix)**
- **Initial Run Blocker (`MT-02-B1`, Resolved 2026-12-15):** On 2026-12-14, `GET /api/properties?pageSize=100&status=active` failed with `400 "Space status records are missing."` due to `L-03-D1` (`B5 Office Suites · Suite 102`).
- **2026-12-15 Retest Verification (`L-03`, `M-01`/`M-04`/`M-11`/`communication.create`, `MT-02`, `MT-03`, `MT-04` — verified on initial fix AND re-executed after full Batch 1–4 redeploy):**
  - **`L-03` & Downstream Cascades (`200 OK`, `0` console errors):**
    - Repaired `Suite 102` (`bad2e95e...`) & `ef3da813` loaded `200 OK` and voided cleanly (`Suite 102` returned to `Not set`). Created & executed `7cc4ad7f`, moved forward via `lease.correct_start_date`, confirmed `200 OK` across `/api/spaces/:id/status`, `/api/properties/:id`, and `/api/properties?status=active&pageSize=100` (`17` active properties), and voided cleanly.
    - Confirmed `M-01` (`B5 Office Suites` space picker `200`), `M-04` (unfiltered `finance.expense.create` `200`), `M-11` (`eab30744` `200`), and `communication.create` Property dropdown (`200`).
  - **`MT-02` — Report Issue, Status Transitions & Reporter Correction (`Pass`):**
    - Unfiltered & scoped `maintenance.issue.create` loaded cleanly (`200`); `Category detail` rendered only for `Other` and cleared on switch with zero `500`s.
    - Verified `Show archived identities`, `Historical selection confirmed`, and `Historical selection reason` on **`maintenance.reporter.correct`** (`409` guard `"Archived reporter selection is only available for a backdated issue."`). *(Minor note: `maintenance.reporter.correct` had no button on issue detail and was opened via URL.)*
    - Created `[UI-TEST-R2] MT2 Main Issue` (`86ed9c25-fa5c-4f74-b480-26c437a72407`) & `MT2 Cancel Issue` (`629c3df9-4739-43b3-a356-b598488c1ae5`); verified `/maintenance?record=issue&id=...` & `/maintenance/issues/:id`, inline `Start work`/`Return to open`, `patch`, `reporter.correct`, `resolve`/`reopen`, and `cancel`/`reopen`/`cancel`.
  - **`MT-03` — Quotes, Provider Assignment, Official ID Gate & Avoided Override (`Pass`):**
    - Quotes: recorded Quote 1 (`Withdraw`), Quote 2 (`Decline`), replacement `&replacesQuoteId` (`409` same-provider guard), and Quote 3 (`[UI-TEST-R2] Preferred Provider` `82ac9cc2...`, attached `mt3-quote.txt`). *(Minor note: `Add another provider` receipt link remained on `?workflow=provider.create` without resetting form.)*
    - Official ID & Avoided Override: selecting ID-less `[UI-TEST-R2] Avoided NoID Contractor` (`d861bd50...`) blocked submit with `"Add official ID"`; followed link to add synthetic ID (`4821`/`9912`), returned, verified `avoidOverrideReason` requirement (`409` until confirmed + reason), assigned (`045140dc`), attached `mt3-assignment.txt`, ended assignment. Verified `"Assign this quote"` (`437071dc`), `Reassign provider` (`Clearwater Plumbing` `5c2958fe`), and `End assignment`.
  - **`MT-04` — Appointments, Cost Context, Linked Expenses & Work Journal (`Pass`):**
    - Appointments: scheduled (`f0e0ee27`), rescheduled (required reason -> completed), scheduled Appt 2 (`d713a249`) -> verified `/home` `Calendar and appointments` sync -> cancelled.
    - Cost Context: created (`3521238a`), voided, replaced (`58f7e3c1` `USD 220.00`), verified `Cost summary` variance.
    - Linked Expenses: tested BOTH `Link existing expense` (`[UI-TEST] M4 Hardware Co` `8eb02d0c`, unlinked keeping Finance active) AND default `Record & link new payment` (`7c0a6890` `USD 15.00` -> voided & replaced `b3b817e3` `USD 18.00` -> `"Review replacement link"` transfer).
    - Work Journal: tested `provider_report` (`17e114de`, requires `assignmentId`), `work_completed` (`9ade36a2`), `Correct work entry` (`abb812da`, `correctionReason`), and terminal-issue `historicalEntryConfirmed` (`422f0ce8`) after `resolve`.
    - Follow-up (`ef7a925e`, deleted), `communication.create` (`fe04e40e`), and `file.upload` + `file.link.archive` (`0bafb8be`/`db650079`) passed.
  - **Retest Cleanup:** Re-archived `Preferred Provider` (`82ac9cc2`) & `Avoided NoID Contractor` (`d861bd50`), deleted `[UI-TEST] MT4 Follow-up Task`, archived issue file link, discarded residual drafts -> `/settings/recovery` verified **`0 forms`**, `/settings` at baseline defaults (`0` console errors, `0` unexpected `400`/`500`s).

### MT-05 — `Owner concerns` Directory & Lifecycle (`/maintenance?tab=concerns`)

- **Result:** Partial / UX Defects (`MT-05-D1..D5`)
- **URLs:** `/maintenance?tab=concerns`, `/maintenance?record=concern&id={7a5e9702,b9d596bd,0ba211dd}`
- **HTTP Status / Console:** `200 OK` (`409` expected on duplicate review & `task_review_required` concurrency check); `0` console errors.
- **Observed Behavior:** All directory filters, client-side date-order guard (`"The start date must be on or before the end date."`), `owner_concern.create` + `409` `"Keep as a separate concern"` (`duplicateReason`), `patch`, `in_progress`, `open`, `follow_up` (`9a9ad2a5`), two-tab `task_review_required` conflict (`Review latest concern` -> `Keep my edits with this reviewed revision`), `resolved`, `dismissed` + `"Correct dismissed concern context"` (`&replacesConcernId=b9d596bd`), `LinkConcernConversation`/`UnlinkConcernConversation`, and `ConcernFiles` (`file.upload` + `file.link.archive`) all passed cleanly. (`/settings/recovery` verified at `0 forms`.)
- **Defects / Reproduction Steps:**
  1. **`MT-05-D1`:** `owner_concern.in_progress` and `owner_concern.open` (Reopen) expose a raw `"Task review token"` text input in the form.
  2. **`MT-05-D2`:** Confirmation cards for Resolve/Dismiss print raw field labels `"Resolved at utc"` and `"Dismissed at utc"`.
  3. **`MT-05-D3`:** `Review latest concern` source-review table renders generic provider-template rows (`Display name: Not recorded`, `Selection status: Not recorded`, `Archived: No`) alongside `Latest open follow-up count`.
  4. **`MT-05-D4`:** `"Correct dismissed concern context"` completion card and new concern detail page keep top `← Back to owner concern` pointing to the dismissed predecessor (`b9d596bd`) instead of the new concern (`0ba211dd`) or `/maintenance?tab=concerns`.
  5. **`MT-05-D5`:** `owner_concern.follow_up` receipt bottom button says `Back to task` instead of returning to the parent owner concern.

### P2-TK-01 — Tasks Directory, Quick Add, Timed Deadlines & DST (`/tasks`)

- **Result:** Partial (functional checks & DST pass; `TaskSummaryBar` missing & minor UX/label notes)
- **URLs:** `/tasks`, `/tasks?{status=in_progress,followUps=true,priority=high|urgent,due=overdue|today|next7days|nodate,entityType=property&entityId=b72949ce...}`, `/tasks?workflow=task.{create,start,edit,complete,cancel,reopen,delete}`
- **HTTP Status / Console:** `200`/`201`; `0` console errors.
- **Observed Behavior:** Tested multi-status checkboxes, `priority`, `due`, `followUps=true` (`Follow-up state`: `All`/`Scheduled`/`Due`/`Overdue`/`Unscheduled`), collapsible `TaskRelatedRecord` filter, all-day task create (`[UI-TEST-P2] All-Day Task`), timed task create (`8dc9cb56`, `America/Los_Angeles`), DST-skipped `2026-03-08T02:30` rejection (`"This time does not exist in the selected time zone. Choose another time."` with all inputs preserved), `task.start` / `edit` / `complete` / `cancel` / `reopen`, and `Delete` hidden unless `Open` with 0 non-dismissed reminders.
- **Deviations:** `TaskSummaryBar` is not rendered on `/tasks` (only `TaskStatusFilters` and `Due reminders`); last checked status checkbox disables; receipt shows raw `"Waiting cleared at utc"`.

### P2-TK-02 — Waiting Context & Home `Waiting` Sync

- **Result:** Pass (minor label differences vs plan)
- **URLs:** `/tasks?workflow=task.waiting.{set,reschedule,clear}&target=8dc9cb56-bffb-4d27-a917-3dd2a4e7919d`, `/home`
- **HTTP Status / Console:** `200 OK` (zero `422`s); `0` console errors.
- **Observed Behavior:** `Set waiting context` (`Plumber quote from B5`) synced to `/home` `Waiting` (`1 item`); `Reschedule follow-up` -> **`"Remove follow-up date"`** cleared follow-up without `422` (`"Follow-up not scheduled."` / `Unscheduled`); `Clear waiting context` removed item from `/home` `Waiting` (`0 items`).

### P2-TK-03 — Task Reminders (`#task-reminders`)

- **Result:** Partial / Confirmed Defect (`P2-TK-03-D1`)
- **URLs:** `/tasks?record=task&id=8dc9cb56-bffb-4d27-a917-3dd2a4e7919d&reminder=b49c3b0a-7c27-4ce7-948a-f7f9b2b4c02e#task-reminder-b49c3b0a...`
- **HTTP Status / Console:** `200`/`201`; `0` console errors.
- **Observed Behavior:** `Add task reminder`, `TaskDueReminders` (`Due reminders (2)`) deep-link in `America/Los_Angeles`, `Show reminders` (`Scheduled and due` / `History` / `All reminders`), `Acknowledge`, direct `Dismiss` on `Scheduled` reminder, and delete-unlock verified via `[UI-TEST-P2] All-Day Task` -> deleted `200`.
- **Defect `P2-TK-03-D1` — `Acknowledged` reminder dismissal (`Still Open` on 2026-12-15):**
  - *(2026-12-14)* `Acknowledged` reminder rendered no `Dismiss` button, keeping `Delete` locked.
  - **2026-12-15 Retest Update (`f25381f1...` & `6222139a...`):** `Dismiss` button now appears on `Acknowledged` reminders in `History`, **but submitting `Dismiss reminder` fails with `PUT /api/operator/recovery/... -> HTTP 409 Conflict` (`"The source is unavailable, changed, or has an official draft."`)**, even on a fresh task with no saved draft and after `Review current task` -> `Keep my edits with this reviewed revision`. `Delete task` remains locked.
  - **Regression `G-03-D1` observed during retest:** Clicking `Save and close` on `task.reminder.add` crashed the `/settings/recovery` redirect with `TypeError: Cannot read properties of undefined (reading 'some') at za` (direct navigation to `/settings/recovery` succeeded), and `Discard changes` on `task.reminder.add` navigated away without deleting the draft (`ea07be73`).

### P2-TK-04 — Conversations Draft -> Record -> Correct (`/conversations`)

- **Result:** Pass (`L-03-D1` did not break `/conversations` Property dropdown)
- **URLs:** `/conversations`, `/conversations?entityType=property&entityId=b72949ce...`, `/conversations?record=communication&id={42636810,812404d0,2ab05de9}`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** Verified all filters, scope banner, fixed empty-form validation (`"Choose or enter message / notes."`), Draft -> Edit -> Discard (`Confirm discard`), Draft -> Record -> Correct (preserved timestamp + bidirectional predecessor/corrected links), `Add follow-up task` (deleted cleanly), and `Record owner concern` (dismissed cleanly).

### P2-TK-05 — Retained Sources (`/conversations?intake=true`)

- **Result:** Pass (minor `"Received at utc"` label)
- **URLs:** `/conversations?intake=true`, `?intake=true&source={1bcb3e31,14822eab,1c12ff36}`
- **HTTP Status / Console:** `200 OK`; `0` console errors.
- **Observed Behavior:** Tested filters, `Admit message` (`1bcb3e31`), `Mark processed`, `Correct source`, `Read retained revision 1`, `Operation history`, `Supersede source` (`14822eab`), `Record conversation from this source`, `Dismiss` -> `Reopen` -> `Dismiss`, and `Import file` (`1c12ff36` with 0-byte/`#`/`%`/empty-file validation all blocked cleanly, download verified).

### P2-FL-01 — File Upload Validation, Recovery Replay & Archive

- **Result:** Partial (client checks, SHA-256 & manifest replay, download & archive Back links pass; `outcome_unknown` not triggered organically because client rejects mismatched manifest inline)
- **URLs:** `/money?workflow=file.upload&...`, `/money?file=3b231de6...`, `/money?workflow=file.link.archive&...`
- **HTTP Status / Console:** `200`/`201`; `0` console errors.
- **Observed Behavior:** `0`-byte, `#`/`%`, and `>180`-byte checks passed on Lease `706a63b3`, Expense `ffeb6c64`, Deduction `351129cf`. Expense evidence upload + `?file=:id` + archive resolved back to `/money?record=expense&id=ffeb6c64` cleanly. Deduction upload draft (`9051635e`) rejected wrong file (`"Selected evidence does not match the saved file."`), replayed with matching `one.txt` (`51 B`), downloaded, and archived back to `/money?record=settlement&id=d92e2314` without `404`. `intake.source.import` draft (`5569a11b`) rejected reverse-order manifest inline (`"Selected evidence does not match the saved attachment manifest."`), then replayed in original order (`6b8cab48`, dismissed).

### P2-CF-01 — Two-Tab Stale Revision Conflicts (`/tasks` & `/settings`)

- **Result:** Pass (label/diff-field deviations noted)
- **URLs:** `/tasks?workflow=task.edit&target=8dc9cb56-bffb-4d27-a917-3dd2a4e7919d` (Tab 1 & Tab 2), `/settings` (`S-01`)
- **HTTP Status / Console:** `200 OK` (expected `409 Conflict` on Tab 2 save); `0` console errors.
- **Observed Behavior:** Tab 1 saved `Rev1`, Tab 2 `409` conflict preserved edits behind `"Saving paused. Review the conflict to continue."` + `"Review current task"` -> `"Current source information"` -> `"Keep my edits with this reviewed revision"` -> saved `Rev2`. Task `8dc9cb56` cancelled cleanly; `/settings/recovery` verified at `0 forms`. *(Minor note: raw enum `Priority: high`/`Status: open` and generic `Display name`/`Selection status` rows shown in diff.)*

---

## Low-Volume Pagination Verification (`pageSizeOverrides`) & Final Cleanup

- **Pagination Pass (`EPM_LOCAL_TEST_CONTROLS=1`):** Verified cursor pagination across `/tenants` (`pageSize=5`, `Next tenants` -> `Back to first page`), `/properties` (`2`, `Load more properties` + `Next/Previous page`), `/owners` (`2`, `Next/Previous page`), `/leasing` (`2`, `More properties` + `Next/Previous lease page`), `/maintenance` (`2`, `Load more properties` + `Next issues` -> `Back to first page`), `/providers` (`2`, `Next/Previous providers`), and `/home/inventory?occupancy=vacant` (`2`, `Next inventory page` -> `Restart inventory with current filters`). On `/leases/eab30744...`, `Operating note history` returned `200` (`0` notes -> `Load older notes` not triggered).
- **Final Cleanup & Baseline Verification:**
  - Archived disposable `[UI-TEST]` categories (`[UI-TEST] Testing Maintenance Category Updated`, `G08 Outcome Cat 1` & `2`), expense category (`[UI-TEST] Testing Fees`), providers (`[UI-TEST] Apex Repair Co`, `[UI-TEST] Avoided Contractor`), and inspection templates (`[UI-TEST] L9 Standard Checklist`, `[UI-TEST] L9 Copy`).
  - Historical executed/settled/cancelled `[UI-TEST]` / `[UI-TEST-P2]` leases, financial records, concern history, and corrected conversations remain archived/settled/cancelled cleanly; `[UI-TEST] B5 Office Suites` (`Suite 102` `ef3da813`) remains in its `L-03-D1`-damaged state pending remediation.
- **2026-12-15 Retest Summary (Batch 1–4 Spot Checks & Clean Verification):**
  - **Verified Fixed:** `G-01` (`Unfinished forms` numeric badge — minor `"1 unfinished forms"` grammar), `G-06` (`Page unavailable · Stedana`), `G-07-D1` (`"Your hosted workspace could not be found."`, `Retry workspace check`, `degradedModules` `div.workspace-degraded-banner`), `G-09-D1` (`Renew sign-in` single `<main>`, no spurious `Check sign-out status`, active `Sign out` buttons), `H-02-D1..D2` (`Urgent` task prioritized at top with `Urgent` badge & steady header count), `P-01-D1..D2` (pill reset & `Enter` search), `P-02-D1` (`Create another property` resets cleanly), `P-03-D1..D2` (`/leases` -> `/leasing`, Property `/money` date validation), `P-08-D1` (`Use displayed evidence revision` -> `200 OK`, `0` console errors), `O-01-D1` (3 archived owners listed under `/owners?state=archived&relationshipScope=all&propertyState=all`), `PR-04-D1` (`<History>` newest-first), `S-06-D1..D7`, and `MT-02..MT-04` (full retest passed).
  - **Still Open / Regressed:**
    - **`S-06-D8` (Blocker):** `POST /api/hosted/recovery/confirm` rejects freshly minted `local-test` step-up tokens with `HTTP 401` (`local_recovery.py:516` vs `source_sessions.py:370`), blocking live end-to-end restore execution & `Accept restored workspace`.
    - **`P2-TK-03-D1` (Still Open):** `Dismiss` now renders on `Acknowledged` reminders in `History`, **but submit fails with `PUT /api/operator/recovery/... -> HTTP 409 Conflict`** (`"The source is unavailable, changed, or has an official draft."`), keeping `Delete task` locked (tested on both `f25381f1...` and `6222139a...`).
    - **`G-03-D1` (Regression):** `Save and close` on `task.reminder.add` crashes `/settings/recovery` redirect with `TypeError: Cannot read properties of undefined (reading 'some') at za` (direct `/settings/recovery` load later worked), and `Discard changes` on `task.reminder.add` navigated away without sending `DELETE /api/operator/recovery/:id`.
  - **Final Container Check (`2026-12-15` after `POST /__local__/test/reset`):** `/home` (`200 OK`, `Demo workspace connected.`, `0` console errors), `/settings/recovery` (`0 forms`), and `/settings` (`Use system appearance`, Refresh `Every 5 minutes (default)`, all `7` destinations checked). *(Historical `[UI-TEST-R2]` / `[UI-TEST]` records and cancelled tasks `f25381f1` / `6222139a` remain in immutable history.)*
