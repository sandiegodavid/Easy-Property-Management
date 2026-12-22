# Live UI Interaction Test Results — 2026-12-22

**Target:** `https://demo-a.epmdemo.xyz/` (Live Hosted Pilot 0 Operator Workspace)  
**Plan:** [Comprehensive UI Interaction Test Plan](interaction-test-plan.md)  
**Scope:** Operator UI only — all live-compatible tests executed against `https://demo-a.epmdemo.xyz/`. `[Local]`, `[Admin Hosted]` (`S-07`), and `EPM_LOCAL_TEST_CONTROLS` fault-injection / container-restart / destructive-restore checks are explicitly marked `Skipped` with rationale.  
**Remediation Plan:** *(To be linked upon completion of run)*

---

## Environment, Baseline & Observability

- **Run Date:** 2026-12-22 (`America/Los_Angeles`)
- **Mode:** Live Hosted Operator (`Demo workspace connected. · Backups are managed by the administrator.`)
- **Initial Auth Gate:** Unauthenticated visit to `https://demo-a.epmdemo.xyz/` redirected to `https://demo-a.epmdemo.xyz/home` (`GET /api/hosted/session` → `401`), presenting `Sign in to your workspace` with `Sign in` (`/auth/start?returnTo=%2Fhome`) and `Need help? dctech92130@gmail.com`. After manual Google sign-in, authenticated session loaded cleanly.
- **Baseline Observations (`2026-12-22 09:49 AM · America/Los_Angeles`):**
  - `/` redirects (`200`) to `/home?horizonDays=7&fromOn=2026-12-01&throughOn=2026-12-22` (`<title>Home · Stedana</title>`).
  - Appearance defaults to `Use system appearance` (`<html data-theme="light">`).
  - Sidebar navigation: 8 primary links (`Home`, `Properties`, `Owners`, `Tenants`, `Leasing`, `Money`, `Maintenance`, `Providers`) + footer `Settings` = 9 top-level destinations. `Send feedback` and `Request invite` are absent in this deployment config.
  - Home baseline:
    - `Needs action`: `29 items` (`2 urgent items — prioritized at the top.`, showing 5 of 29 + `More items`)
    - `Waiting`: `0 items`
    - `Upcoming`: `3 items`
    - `Calendar and appointments`: `3 items`
    - `Information review`: `16 items` (showing 5 of 16 + `More items`)
    - `Money snapshot` (`Dec 1, 2026 – Dec 22, 2026`, `All properties · Includes archived-property history`): Operating receipts `USD 25,405.00` (`USD 25,325.00 rent · USD 80.00 late fees`), Net expenses `USD 13,908.00`, Security deposit obligations `USD 18,750.00` (`All recorded dates`)
    - `Inventory` (`Active properties only.`): `Vacant rental units 6`, `Unknown occupancy 0`
  - `/settings/recovery` baseline: `0 forms` (`No unfinished forms on this page.`).

---

## Pass / Fail Matrix (Updated Incrementally)

| ID | Area / Interaction | Scope | Result | Summary / Defects / Deviations |
| --- | --- | --- | --- | --- |
| G-01 | Landing, Branding & Sidebar Footer | All | Pass | Redirect, Stedana branding, 9 nav items, status block, and baseline counts verified; **Deviation:** `Send feedback` and `Request invite` absent in sidebar footer |
| G-02 | Keyboard Shortcut & Global Search (`/search`) | All | Partial | Shortcut, `<2` char prompt, 8 groups, archived toggle, space detail drawer, pagination, and back link work; **Defect `G-02-D1`:** `GET /api/operator/search?...&group=properties&cursor=...` returned HTTP `409`; **Deviations:** `1 matches` / `0 matches` grammar, group labels `Rental units` / `Conversations` / `Maintenance issues` |
| G-03 | Auto-Save & Unfinished Forms Recovery (`/settings/recovery`) | All | Pass | Auto-save footer/authority banner, non-blocking nav, sidebar badge (`Unfinished forms1`), resume verbatim, and both discard paths (`Discard changes` on form & `Discard` on `/settings/recovery`) verified |
| G-04 | Theme Persistence | All | Pass | Default `Use system appearance` (`data-theme="light"`), auto-save `Dark` + reload persistence, and restore verified |
| G-05 | Responsive Narrow Nav & Sidebar Layout | All | Pass | `375x812` `details.narrow-nav` auto-close + 0 overflow; `768`/`1024`/`1280` vertical sidebar + 0 overflow |
| G-06 | Invalid Route & Capability Fallbacks | All | Pass | `/nonexistent-route`, `/properties/not-a-uuid/overview`, `/coverage/owner/not-a-uuid/maintenance`, and `/coverage/owner/<valid-owner-uuid>/maintenance` all return `404` with `Page unavailable · Stedana` and working `Return Home` |
| G-07 | Workspace Gate & Refetch Preservation | All | Skipped | Fault-injection (`workspace_missing`/`busy`/`invalid`/`migration_required`/`503`) requires `EPM_LOCAL_TEST_CONTROLS=1` (not available on live Pilot 0) |
| G-08 | Generic Command Stale Revision & `outcome_unknown` | All | Pending | Stale revision (`409`) to be exercised live via two-tab test (`P2-CF-01`); `outcome_unknown` (`drop_after_commit`) requires local fault controls |
| G-09 | Managed Hosted Session & Security Panel | `[Managed Hosted]` | Pass (non-destructive) | `header.hosted-session-banner`, `Security` toggle, `GET /api/hosted/sessions` (`200`), expiration, 2 active `Chrome` devices + per-device `Sign out device`, and `Cancel` on both `Sign out this device` / `Sign out all devices` dialogs verified; destructive sign-out skipped to preserve live session |
| G-10 | Hosted Maintenance Banner, Runtime Epoch & Edit Lock | `[Hosted]` | Pending | Multi-tab edit lock to be tested live (`P2-CF-01`); maintenance banners & runtime epoch faults require local fault controls |
| G-11 | Read-Only Workspace & Preferences Unavailable Banners | `[Hosted]` | Skipped | Requires `EPM_LOCAL_TEST_CONTROLS=1` / read-only host mode (not available on live Pilot 0) |
| S-01 | Appearance, Home Refresh & 409 Conflict | All | Pass (partial live) | Theme auto-save, `Automatic refresh` (`Every 10 minutes` → reload → `Every 5 minutes (default)`), `/settings/appearance` & `/settings/navigation` routes pass; `409` conflict deferred to `P2-CF-01`, `drop_after_commit` skipped on live Pilot 0 |
| S-02 | Navigation Order, Visibility & Restore Defaults | All | Pass | Uncheck `Providers`, reorder `Tenants` down, `Save preferences` → `More` reveals `Providers`; `Restore defaults` resets refresh (`5`) + all 7 destinations cleanly |
| S-03 | AI Governance (`/settings/ai`) | `[Hosted]` | Pass | HTTP `200`, `Settings · Stedana`, static `"AI connections are not enabled for the Free pilot. Contact the administrator."` + `← Back to Settings` |
| S-04 | AI Draft Review (`/ai/review/:id`) | `[Hosted]` | Pass | HTTP `200`, `Workspace · Stedana`, static `"AI review is not enabled for the Free pilot."` (minor deviation: no back link in `<main>`) |
| S-05 | Hosted Plan, Fair-Use Evidence Storage & Restored Evidence Status | `[Managed Hosted]` | Pass (live-compatible) | Unmetered fair-use summary, category limits (`50 MB`/`25 MB`/`100 MB`), `Last checked at`, no `50 MB` bar or billing controls, `Backup protection`, `Support contact`, `pilot0-disclosure` (Light + Dark at `390x844`, 0 overflow), `Refresh workspace status` (`200`) pass; 26-file batch & `503`/`429` deferred verification require DB seeding/fault controls (Skipped) |
| S-06 | Hosted Self-Service Recovery (`/settings`) | `[Managed Hosted]` | Pass (non-destructive) | `✓ Protected`, 2 compatible points, `Refresh recovery status` (`200`), non-destructive `Preview restore` (`POST /api/hosted/recovery/preview` → `200`), step-up challenge/hash/token/checkbox + disabled `Confirm restore`, and radio switch clearing preview all pass; live destructive restore Skipped |
| S-07 | Admin Internal Storage, R2 Diagnostics & Combined Budget Badges | `[Admin Hosted]` | Skipped | Out of scope per user selection (Operator UI only) |
| H-01 | Home Filters & URL Sync | All | Pass | `Filters` toggle, property filter (`Alder House`), `Upcoming horizon` (`7`/`30`/`90`), `Money period from` + `Tab`, `Filters (N)` badge, scope banner, and `Clear filters` all sync cleanly |
| H-02 | Manual Refresh & Live-Update Hold | All | Partial | Manual `Refresh` (disabled state, updating copy, re-enable) passes; live-update hold via second-tab urgent item deferred to Tasks / `P2-CF-01` |
| H-03 | Work Queue Sub-tabs, Keyboard Nav & Urgent Split | All | Partial | Click + keyboard (`ArrowRight`/`ArrowLeft`/`Home`/`End`), urgent split, `More items` expansion, `Conversations`/`Tasks`, filter preservation pass; **Defects `H-03-D1` (duplicate `← Back to Home` links on `/maintenance` & `/money`) and `H-03-D2` (appointment `#appointment-...` hash dropped on arrival)** |
| H-04 | Full Collection Drill-downs & 409 Continuation | All | Pass (live-compatible) | All 5 collections (`needs_action`, `waiting`, `upcoming`, `appointments`, `information_review`), property/horizon filters, `Page size=5`, `Refresh collection`, `Next →`/`← Previous`, `← Back to Home` pass (`409` continuation expiry not forced) |
| H-05 | Money Snapshot & Inventory Links | All | Pass | All 3 Money tiles (`operatingReceipts`, `netRecordedExpenses`, `recordedDepositObligation&report=deposits`), `View reports`, and all 4 Inventory links navigate cleanly |
| H-06 | Unpaid Late-Fee Action Rows | All | Partial | Overdue rent + unpaid late fee row (`Overdue rent USD 2,600.00`, `Unpaid late fees USD 35.00`, `Total due USD 2,635.00`, `Review late fee · Nov 13, 2026`) and detail view pass (exhibits `H-03-D1` duplicate back link); partial fee payment + void to be exercised in `M-03`; no multi-fee period in demo data |
| H-07 | Home Inventory Sub-views (`/home/inventory`) | All | Pass | All 4 modes (`vacant`/`unknown`/`scheduled`/`opening`), `Show all properties`, `Restart inventory with current filters`, `#rental-:spaceId` deep links, and contextual back link (`Return Home` vs `← Back to Properties`) pass; minor pluralization (`1 matching leasing openings`) |
| PR-01 | Providers Directory Filters & Pagination | All | Pass | 20 seeded providers, Search, Preference, Category, Service, `More filters`, `Clear filters`, `Manage provider categories` pass |
| PR-02 | Create, Edit, Duplicate Check, Official IDs & Archive/Restore | All | Pass | `<ProviderIdentityPicker>`, Business/Individual, Preferred/Avoid `Preference reason`, duplicate confirm, Official ID, edit, archive, party-archive restore guard (`"Restore this contact first."`), and restore pass |
| PR-03 | Provider Categories & Sub-record Lifecycles | All | Pass | Category assign/remove/restore, archived-catalog-category guard (`"The catalog category is archived."` + `Restore catalog category`), all 5 child CRUD/archive/restore sections (`Services`, `Service areas`, `References`, `Reputation links`, `Other work`), `<ProviderEngagements>` & `<WorkJournal>` pass |
| PR-04 | Provider Categories Catalog (`/settings/provider-categories`) | All | Pass | 7 seeded categories, create (`[UI-TEST] Testing Trades`), edit, `<History>` before/after toggles, provider count link (when `>=1`), archive, restore pass |
| T-01 | Tenant Default Roster, Search & Pagination | All | Pass | 12 seeded active tenants, 1-char prompt, `Ma` search (3 matches), `Include archived tenants`, `Clear filters` pass |
| T-02 | Create Tenant & Duplicate Confirmation | All | Pass | Empty validation copy, `"Alex Morgan (Demo)"` duplicate alert + checkbox, create `[UI-TEST] Jordan Avery` pass |
| T-03 | Edit Tenant, Official IDs & Contacts | All | Partial | Name edit, primary-remove `409` guard, `Make primary`, archive/restore (via `/parties`), `tenant.profile.patch`, quick links pass; **Defects `T-03-D1` (uncaught `Workspace writes are unavailable.` on submit during autosave + stale email saved), `T-03-D2` (duplicate Back links on workflow pages), `T-03-D3` (briefly stale contact list after archive)** |
| T-04 | Tenant Archive Blocker & Restore | All | Pass | Active-lease blocker on `Alex Morgan (Demo)` (disabled submit + lease link); unlinked `[UI-TEST] Jordan Avery` archive/hide/show-archived (edit buttons hidden)/restore pass |
| T-05 | Shared Parties Multi-Role Reuse (`/parties`) | All | Partial | `/parties` -> `/tenants` redirect, `Add roles` panel, active-role archive blocker (`"Archive active roles (tenant) before archiving this contact."`), and non-tenant owner `/parties?identity=:id` (0 `404`s) pass; **Defect `T-05-D1`: opening `Add tenant role` (`tenant.designate`) triggers unexpected `GET /api/tenants/:id -> HTTP 404`** |
| P-01 | Portfolio Status Pills, Filters & Pagination | All | Pass | 14 seeded active properties (15 units), all 8 status pills force `state=active` and clear competing pills, `View all openings`, search/`Remove search`/select clearing `q`, `About availability`, `<CoveragePreview>`, `Clear filters` pass |
| P-02 | Create Property — Single-Unit & Multi-Suite | All | Pass | Empty validation, property type switching clearing layout/spaces, `Customize rental details`, time zone override, `<OwnershipFields>` (`You`/search/inline new owner), `120%`/`50%` share validation (0 `422` autosave errors), created `[UI-TEST] Test Cottage` & `[UI-TEST] Test Plaza` (`Suite 101`, `Suite 102`) pass |
| P-03 | Property Workspace Sub-tabs (all 6) | All | Pass | `/properties/:id` & `/setup` -> `/overview` redirects, all 6 tabs (`Overview`, `Occupancy & availability`, `Leases`, `Money` reversed-date check, `Maintenance`, `Conversations`), and `/leases` -> `/leasing` redirect pass |
| P-04 | Suites / Units CRUD & Archive Blockers | All | Pass | Add/Edit/Archive/Restore/re-archive `Suite 103` -> `Suite 103A`, last-active-suite blocker on `Suite 101`, and leased-unit control guard on `Maple House` pass; minor duplicate Back link (`P-04-D1`) |
| P-05 | Occupancy & Availability Lifecycle + Scheduled Transitions | All | Pass | Availability live `"After saving: ..."` preview, occupancy update/correct, two future scheduled entries (latest-only `Edit`/`Cancel`, guidance on earlier entry), reschedule + cancel both, and lease-owned guard pass |
| P-06 | Property Edit, Ownership Replacement & Scheduled Ownership | All | Pass | `Edit property` + guidance disclosure, `Current`/`Former` owners, `Change ownership` baseline-diff (`Use owners recorded for this date` / `Keep my edits`), scheduled ownership reschedule (with invalid date guard) & cancel pass |
| P-07 | Property Archive Blockers & Restore | All | Pass | Signed-lease archive blocker on `Maple House`; archive, `/properties?state=archived`, and restore on `[UI-TEST] Test Cottage` pass |
| P-08 | Information Review / Coverage Editor (`/coverage/:kind/:id/:area`) | All | Pass | Auto-open `<ReviewEditor>`, `Tab` autofill, `+30d`/`+90d`/`+6m`/`Clear` presets, `Save and close` -> `/coverage/reviews/:id` resume -> `Record review`, 2nd review + `Earlier reviews (1)`, 3rd draft `Discard…`, and space coverage `<CoverageResolution>` / `Review basis` pass |
| O-01 | Owner Directory Filters, Auto-Scope Switch & Links | All | Pass | 11 seeded + 1 test owner, `Search`, `Ownership status`, `Property status`, `Status=Archived` auto-switching `relationshipScope=all` & `propertyState=all`, `Clear filters`, `<CoveragePreview>`, `Owner concerns` link pass |
| O-02 | Owner Workspace Sub-tabs (all 7) | All | Pass | `/owners/:id` -> `/overview` redirect and all 7 sub-tabs (`Overview`, `Properties`, `Leases`, `Money`, `Maintenance`, `Conversations`, `Details`) pass |
| O-03 | Owner Contacts, Identity Edit & Archive Blocker | All | Partial | Archive blocker section on active owners, identity edit, contact add/edit/primary `409` guard/`Make primary`/remove/restore, ownership transfer + archive/restore/re-archive `[UI-TEST] Casey Owner` pass; **Defects:** reproduced `T-03-D1` autosave submit race (`"Workspace writes are unavailable."`), **`O-03-D1` (`"Loading saved contact details details…"` typo)**, duplicate Back links |
| L-01 | Lease Directory, Grouping, Filters & 409 Continuation | All | Pass | Grouping (`Drafts`/`Signed`/`Past & void`), all 5 `status` flat grids, conditional `spaceId` multi-unit guard, `LeaseNamePicker`, `due=yes`, empty state, `Clear filters` pass (deviation: no `includeArchived` toggle in `LeaseNamePicker`) |
| L-02 | Draft Lease Lifecycle, Signing Readiness & Utilities | All | Partial | Hidden signed-only sections, `endsOn < startsOn` guard, rent/deposit/interest terms, `utilities` reload persistence, participant add/edit/remove, Official ID gate, `DraftRentalReview` overlap warning, draft void pass; **Defect `L-02-D1`:** unexpected `GET /api/leases/:id/security-deposit -> 404` on voided/pre-deposit leases |
| L-03 | Lease Signing, Historical Signing & Start-Date Correction / Void | All | Partial | Same-day signing, `correct_start_date`, same-day void + `Create replacement lease`, `historicalSigning` (`Review occupancy` + `Correct recorded vacancy`) pass; **Defect `L-03-D1` (Product Gap):** back-dated subsequent lease after an ended lease is blocked with no `Correct recorded vacancy` escape hatch |
| L-04 | Signed Lease Operating Notes, Rent Schedule, Credits & Statement | All | Pass | Operating note + supersede (button hidden on superseded), `Set up rent schedule` + hidden `Update rent schedule`, deposit payment (`USD 1,000.00`), `LeaseRentStatement`, and `Corrections and voiding` blockers pass |
| L-05 | Renewal Options, Renewal Draft & Deposit Carry-Over | All | Pass | Add/edit/decide/correct renewal option, `Create renewal draft`, `Renewal occupancy review`, sign `Lease A-Renewal`, `RenewalMoneyReview`, `RenewalDepositCarryOver` (`USD 1,000.00` transferred out/in) pass (exhibits `L-02-D1` pre-carry-over `404`) |
| L-06 | Move-Out, Early Termination Cases & Hash Anchors | All | Partial | `Record lease end`, `Correct move-out`, `LeaseExitRentReview`, full Early Termination (Proposal 1 accept -> Proposal 2 withdraw -> Rescind -> Case 2 Complete), `Record early move-out` (`Lease D`) pass; **Defects `L-06-D1` (`Record rescission` shows `"Termination request withdrawn"` heading) and `L-06-D2` (`#lease-termination` does not auto-open collapsed `<details>`)** |
| L-07 | Lease Documents & Condition Report Creation | All | Partial | `LeaseDocuments` upload/metadata/download (`200`), `InspectionWork` (`/leasing?inspectionWork=yes`, 13 items), and `InspectionList` (`Resume move-in inspection` -> `View finalized move-in report`) pass; exhibits `L-02-D1` (`GET /api/leases/:id/security-deposit -> 404` on `Lease D`) |
| L-08 | Inspection Walkthrough, Observations, Corrections & Comparison | All | Partial | Report 1 (`0cf29c24`), inline edit/`sessionStorage`/`409` conflict recovery, preflight (`0` POSTs), photo/audio upload, archive link, acknowledge, finalize, Correction 1 finalized (`d9b263fc`), Correction 2 abandoned (`fdaddf5b`), `InspectionPrint` notes, Report 2 finalized (`7266281d` after `Lease D` termination), and `inspection.comparison.review` pass; **Defects `L-08-D1` (HIGH: CSP blocks `blob:` photo preview & audio playback), `L-08-D2` (early move-out blocks finalize with misleading `"Record actual move-out"` link), `L-08-D3` (`Participant name unavailable` on correction checklist), `L-08-D4` (raw enum strings in comparison table)** |
| L-09 | Inspection Templates (`/leasing?templates=true`) | All | Pass | Search, `applies` filter, `includeArchived`, restore/duplicate-prefill+discard/re-archive `[UI-TEST] Office Checklist Copy` (`f83fe283`), archive `[UI-TEST] Office Checklist` (`01751517`), `← Back to Leasing` pass; minor unlabeled `Notes` textarea & `Find tenant by name` border overlap |
| M-01 | `Rent` Tab, Grouped Lists & Payment Lookup (`/money?tab=rent`) | All | Pass | Unfiltered 5/page `PropertyRentGroup`, `RentGroupedLists`, `RentPaymentLookup`, all filters (`timeliness` disables on `voided`), `Lease A` `RentScheduleCheck`, and tab-switch query hygiene pass; minor `More filters` collapse on property change & intermittent expectation-link click flakiness |
| M-02 | Rent Expectation, Receipts, Adjustments & NSF Return | All | Partial | Partial/multi-period receipts (`Allocate remaining…`), unallocated validation, `timeliness_review` `409` guard, NSF adjustment + void, receipt void + replacement, NSF return, and expectation void pass; **Defects `M-02-D1` (raw `Bank_transfer`, `"Nsf fee"`, `"Status recorded"`, `"Status returned ( n s f)"`) and `M-02-D2` (zero gap between `Add follow-up task` & `Log a conversation`)** |
| M-03 | `Late fees` Tab — Policies, Assessments, Waivers & Combined Receipts | All | Partial | `useAutoLateFeeSync` (`200`), all 4 formula kinds / 3 bases, 6-step breakdown, `Void policy` guard, partial receipt + void, lease waiver + revoke, combined receipt (`USD 80.00`), Policy 2 void pass; **Defects `M-03-D1` (spurious `"unknown outcome"` flash after HTTP `201`), `M-03-D2` (wrong `record=receipt` link on `record=late_fee_receipt`), `M-03-D3` (duplicate `← Back to lease`), `M-03-D4` (inline reason input spacing)** |
| M-04 | `Expenses` Tab, Duplicate Review, Refunds & Replacements | All | Partial | All filters, `leaseId` scope notice, empty validation, `openExpenseSetup` draft jump, duplicate review, category-change reason, PDF upload/archive, refunds + void-guard + replacement, Expense 2 void + replacement, `task.create` link pass; **Defects `M-04-D1` (`"Deposit refunded · USD 0.00"` mislabel on `Expense saved` screen) and `M-04-D2` (`"Loading propertys…"` typo on `task.create`)** |
| M-09 | `Expense categories` Tab (`/money?tab=categories`) | All | Pass | Create (`[UI-TEST] Testing Fees`), edit, archive, restore pass; minor premature `"Unsaved changes"` badge on opening `Edit expense category` |
| M-11 | Deposit Carry-Over Restart Regression (`finance.deposit.carry_over_deposit` → reopen) | All | Pass (incidental post-502 check) | After the `19:16 UTC` `502`/recovery event, `Lease A` (`ec2f56a3`) and `Lease A-Renewal` (`53c1d7a4`) both loaded cleanly with matching `USD 1,000.00` transferred-out / transferred-in deposit balances (`0` console errors, `0` failed requests) |

---

## Detailed Batch Logs & Failure Reproduction Steps

### Batch 1 — Global Shell & Hosted Security (`G-01`..`G-06`, `G-09`)

#### Confirmed Defects

##### Defect `G-02-D1` — Unexpected HTTP `409` during Global Search cursor pagination
- **Test ID:** `G-02`
- **Severity:** Medium
- **URL:** `https://demo-a.epmdemo.xyz/search?q=Demo&includeArchived=false&propertiesCursor=...`
- **Endpoint & HTTP Status:** `GET https://demo-a.epmdemo.xyz/api/operator/search?q=Demo&includeArchived=false&group=properties&cursor=...` → HTTP `409 Conflict`
- **Console Errors:** None reported.
- **Steps to Reproduce:**
  1. Navigate to `https://demo-a.epmdemo.xyz/search`.
  2. Enter `Alder` and toggle `Include archived records` on (`includeArchived=true`).
  3. Change query to `Demo` and uncheck `Include archived records` (`includeArchived=false`).
  4. Click `Next properties results` and then `First properties results`.
- **Expected Result:** Cursor pagination returns HTTP `200 OK` without `409` errors during normal same-session paging when no underlying records changed.
- **Actual Result:** A `GET /api/operator/search?q=Demo&includeArchived=false&group=properties&cursor=...` request failed with HTTP `409` (likely stale cursor/snapshot interaction when toggling `includeArchived` or racing debounced query updates), though the final UI settled back onto `/search?q=Demo&includeArchived=false`.

#### Plan Deviations Observed (Batch 1)
1. **G-01 Sidebar footer:** `Send feedback` and `Request invite` links are absent in the live `demo-a.epmdemo.xyz` deployment (config values appear unset/`null`, which the plan permits when `null`, though worth noting vs. the baseline table).
2. **G-01/G-04 Default theme:** Default appearance is `Use system appearance` (`System`, rendering `data-theme="light"`), whereas Plan Section 1 baseline table lists `Light`.
3. **G-01 Status block punctuation:** Renders `Demo workspace connected. · Backups are managed by the administrator.` (with a middle dot separator).
4. **G-02 Group names & pluralization:** Live UI labels groups `Rental units`, `Conversations`, and `Maintenance issues` (plan lists `spaces`, `communications`, `maintenance`), and match counts display ungrammatical pluralization (`1 matches`, `0 matches`).
5. **G-03 Two distinct discard confirmation messages:** Form-level `Discard changes` prompts `"Discard this saved form? This removes unfinished input, not an official record."`, while `/settings/recovery` `Discard` prompts `"Discard this create tenant form? A pending submission will be checked and safely closed first. Existing official records will not be deleted."`.
6. **G-06 Valid owner coverage route:** `/coverage/owner/<valid-owner-uuid>/maintenance` returns `404` (`Page unavailable`) because owner-level maintenance coverage is not a supported route (live app uses `/coverage/property/:id/maintenance` and `/coverage/space/:id/occupancy`).

#### Discovered Missing Nested Branches, Test Cases & Sub-Components (Batch 1)
1. **Home inline progressive expansion (`More items`):** Both `Needs action` (`Showing 5 of 29 items.`) and `Information review` (`Showing 5 of 16 items.`) include an inline `More items` button not explicitly tested in `H-03`/`H-04`.
2. **Form `Save and close` button:** Workflow forms render three footer actions (`Create ...`, `Save and close`, `Discard changes`); `G-03` does not explicitly list testing `Save and close` as a separate branch from auto-save + in-app navigation.
3. **Distinct `/settings/recovery` discard dialog:** The plan only cites the form-level confirm copy; the recovery-list `Discard` button uses a distinct message mentioning pending submission checks and should be asserted separately.
4. **Other-device session rows in `Security` panel:** `G-09` live response included a second non-current `Chrome` session (`current: false`) with its own `Sign out device` button and timestamp formatting (`12/22/2026, 9:48:46 AM`).
5. **Settings `/settings` additional cards/links:** `Provider categories` subpage link (`/settings/provider-categories`), `Workspace plan and protection` (`Refresh workspace status`), and `Data and backup` (`Verified recovery points`, `Preview restore`, `Refresh recovery status`) are all rendered on `/settings`.

---

### Batch 2 — Settings (`S-01`..`S-06`) & Home (`H-01`..`H-07`)

#### Confirmed Defects

##### Defect `H-03-D1` — Duplicate `← Back to Home` links when drilling down from Home
- **Test ID:** `H-03`, `H-06`
- **Severity:** Low
- **URLs:**
  - `https://demo-a.epmdemo.xyz/maintenance?record=issue&id=8e10d62b-7492-4019-b4ab-1e047fd3e433`
  - `https://demo-a.epmdemo.xyz/money?record=late_fee_assessment&id=8124ed10-021a-4616-b498-a91083320811`
- **HTTP Status / Console Errors:** HTTP `200`, `0` console errors.
- **Steps to Reproduce:**
  1. Open `https://demo-a.epmdemo.xyz/home`.
  2. Click an appointment row in `Calendar and appointments` (or `Review late fee · Nov 13, 2026` inside an overdue rent card in `Needs action`).
  3. Wait for the destination record detail view to finish loading.
- **Expected Result:** A single `← Back to Home` breadcrumb/return link renders.
- **Actual Result:** Two identical `← Back to Home` links render simultaneously (`backToHomeCount: 2`).

##### Defect `H-03-D2` — Appointment deep-link hash fragment (`#appointment-...`) is dropped on navigation from Home
- **Test ID:** `H-03`
- **Severity:** Low
- **URL:** `https://demo-a.epmdemo.xyz/maintenance?record=issue&id=8e10d62b-7492-4019-b4ab-1e047fd3e433`
- **HTTP Status / Console Errors:** HTTP `200`, `0` console errors.
- **Steps to Reproduce:**
  1. Open `https://demo-a.epmdemo.xyz/home`.
  2. Inspect an appointment card link in `Calendar and appointments` — its `href` includes `#appointment-<id>`.
  3. Click the appointment card.
- **Expected Result:** The browser navigates to `/maintenance?record=issue&id=<issueId>#appointment-<id>` and scrolls to the target appointment section.
- **Actual Result:** The destination URL lands on `/maintenance?record=issue&id=<issueId>` without the `#appointment-...` hash fragment.

#### Plan Deviations Observed (Batch 2)
1. **S-01 Auto-save copy vs. Save preferences:** `Automatic refresh` helper text says `"This refresh interval saves automatically for this browser."`, while the footer says `"Use Save preferences to save your navigation choices."` (Plan states `Automatic refresh` persists cross-tab and then clicks `Save preferences`).
2. **S-02 Default navigation order:** Live default order is `Properties`, `Owners`, `Tenants`, `Leasing`, `Money`, `Maintenance`, `Providers`.
3. **S-04 Back link absence:** `/ai/review/:id` renders `<title>Workspace · Stedana</title>` and `"AI review is not enabled for the Free pilot."` with no back link inside `<main>` (whereas `/settings/ai` renders `← Back to Settings`).
4. **H-03 Row link structure & panel landmarks:** Most queue rows are whole-card `<a>` links without inline `Review issue`/`Record payment`/`View` buttons (except overdue rent cards with late fees, which render `<article>` containing the primary expectation link plus `Review late fee · <date>`). `Needs action` uses `region "Home action list"` while `Waiting` and `Upcoming` use unnamed `<section>` elements.
5. **H-04 Control element types:** `Page size` is an `<input type="number">` spinbutton (default `50`), and `Next →` / `← Previous` are `<a>` links rather than `<button>`s.
6. **H-05 Query params on links:** Money snapshot links append `&sourceRevision=...`, `Security deposit obligations` appends `&report=deposits`, and `Vacant` / `Unknown` inventory tiles append `&cursor=...`.
7. **H-07 Grammar:** Filtered `opening` count reads `1 matching leasing openings` (plural noun for count `1`).

#### Discovered Missing Nested Branches, Test Cases & Sub-Components (Batch 2)
1. **`/settings/appearance` & `/settings/navigation` alias routes:** Both load HTTP `200` and display an extra `← Back to Settings` link.
2. **Hosted recovery preview metadata & controls (`S-06`):** `Preview restore` displays `Preview expires at <ISO>`, `Step-up challenge`, `Request hash`, and an `Open verification page directly` link alongside `Start fresh verification`.
3. **Home `Refresh` slow-load state (`H-02`):** Displays `"Updating — showing information from ..."` and `"Still loading ... (N seconds). Other destinations remain available."` during slower refreshes.
4. **Home `Needs action` additional item kinds:** Expanded `Needs action` includes due pre-move-in inspections, standalone unpaid late-fee rows (`Unpaid late fee · Owner 2 Office`), and `Owner rent report awaiting verification`.
5. **Date filter commit behavior (`H-01`):** `Money period from` / `Money period through` (`type="date"`) require blur/`Tab` to commit into URL search params.

---

### Batch 3 — Providers (`PR-01`..`PR-04`) & Tenants / Shared Parties (`T-01`..`T-05`)

#### Created Synthetic Test Records (Active for Downstream Batches)
- `[UI-TEST] Acme Plumbing` (Provider, Organization): `cc37dc84-a90a-4f8f-b0a6-253d03cd286e` — **Active** (retained for Maintenance `MT-03`).
- `[UI-TEST] Jordan Avery` (Tenant, Person): `4ca54fd3-2e78-4c17-b505-e8bebaf5174b` — **Active** (retained for Leasing `L-02`..`L-08`).
- `[UI-TEST] Testing Trades` (Provider Category): `9bcab0a1-cc67-40ed-affd-7433c4e81e19` — **Archived** (cleanup complete).

#### Confirmed Defects

##### Defect `T-03-D1` — `party.contact.update` throws uncaught `"Workspace writes are unavailable."` during pending auto-save and persists stale email value
- **Test ID:** `T-03`
- **Severity:** High
- **URL:** `https://demo-a.epmdemo.xyz/parties?workflow=party.contact.update&target=4ca54fd3-2e78-4c17-b505-e8bebaf5174b&child=...`
- **Console Errors:** `Uncaught Error: Workspace writes are unavailable.`
- **Steps to Reproduce:**
  1. On `/tenants?identity=4ca54fd3-2e78-4c17-b505-e8bebaf5174b`, add a secondary email (`ui-test-jordan-2@example.com`, Label `Work`).
  2. Click `Edit` on `ui-test-jordan-2@example.com`.
  3. Change the `Email` field to `ui-test-jordan-alt@example.com` and immediately click `Save contact details` while `"Saving unfinished form…"` is active.
  4. Wait for auto-save to settle and click `Save contact details` again.
- **Expected Result:** Submitting saves the edited email (`ui-test-jordan-alt@example.com`) cleanly without throwing `"Workspace writes are unavailable."`, and the updated email is persisted.
- **Actual Result:** The first submit failed with UI banner `"Couldn't complete this action / Workspace writes are unavailable."` and uncaught console error `Error: Workspace writes are unavailable.` while `"Saving unfinished form…"` was in flight. The retry succeeded (`"Contact details updated"`), but persisted the stale value `ui-test-jordan-2@example.com` instead of `ui-test-jordan-alt@example.com`.

##### Defect `T-05-D1` — Unexpected HTTP `404` on `GET /api/tenants/:id` when opening `Add tenant role` (`tenant.designate`)
- **Test ID:** `T-05`
- **Severity:** Medium
- **URL:** `https://demo-a.epmdemo.xyz/tenants?workflow=tenant.designate&target=cc37dc84-a90a-4f8f-b0a6-253d03cd286e`
- **Endpoint & HTTP Status:** `GET https://demo-a.epmdemo.xyz/api/tenants/cc37dc84-a90a-4f8f-b0a6-253d03cd286e` → HTTP `404 Not Found`
- **Console Errors:** None reported.
- **Steps to Reproduce:**
  1. Open `/parties?identity=cc37dc84-a90a-4f8f-b0a6-253d03cd286e` (a provider party without a tenant role).
  2. Click `Add tenant role` under `Add roles`.
- **Expected Result:** Navigating to `/tenants?workflow=tenant.designate&target=:id` loads the designation form via party endpoints without issuing a failing `GET /api/tenants/:id` call.
- **Actual Result:** The form renders `"Use identity as tenant"`, but triggers `GET /api/tenants/cc37dc84-a90a-4f8f-b0a6-253d03cd286e` → HTTP `404`.

##### Defect `T-03-D2` — Duplicate Back links rendered on `party.archive` and `tenant.profile.patch` workflow pages
- **Test ID:** `PR-02`, `T-03`
- **Severity:** Low
- **URLs:**
  - `https://demo-a.epmdemo.xyz/parties?workflow=party.archive&target=cc37dc84-a90a-4f8f-b0a6-253d03cd286e`
  - `https://demo-a.epmdemo.xyz/tenants?workflow=tenant.profile.patch&target=4ca54fd3-2e78-4c17-b505-e8bebaf5174b`
- **Steps to Reproduce:** Open `Archive person or organization` from `/parties?identity=:id`, or `Edit tenant preferences` from `/tenants?identity=:id`.
- **Expected Result:** A single contextual back link renders.
- **Actual Result:** Two back links pointing to `/parties?identity=:id` render simultaneously (`← Back to [UI-TEST] ...` and `← Back to contact details`).

##### Defect `T-03-D3` — Briefly stale contact list after archiving a contact and returning to tenant details
- **Test ID:** `T-03`
- **Severity:** Low
- **URL:** `https://demo-a.epmdemo.xyz/tenants?identity=4ca54fd3-2e78-4c17-b505-e8bebaf5174b`
- **Steps to Reproduce:** Archive a secondary email on a tenant, then immediately click `"Back to tenant"` on the `"Archive contact — complete"` confirmation card.
- **Expected Result:** The archived contact is immediately omitted from active `Contact details`.
- **Actual Result:** The archived email remained visible briefly in `Contact details` until a subsequent navigation/refetch.

#### Plan Deviations Observed (Batch 3)
1. **T-03 Combined profile/ID workflow:** `Edit official IDs` and `Edit tenant preferences` both route to the same combined `tenant.profile.patch` form (`"Edit tenant preferences"`).
2. **T-03 Archived contact restore location:** `Restore` for an archived contact is not rendered on `/tenants?identity=:id`; users must open `/parties?identity=:id` and expand `Archived contacts (N)`.
3. **T-01 1-char prompt wording:** Renders `"Type at least 2 characters to filter by name."` and `"Enter at least 2 characters to search by name."`.

#### Discovered Missing Nested Branches, Test Cases & Sub-Components (Batch 3)
1. **Dynamic `Make primary` workflow button (`party.contact.update&setPrimary=true`):** Changes submit label to `"Make primary"` and pre-checks `"Make primary for this contact type"`.
2. **Inconsistent confirmation/reason requirements across provider sub-record archives (`PR-03`):** `Archive category` & `Archive category assignment` require confirmation checkbox + `Reason (required)`; `Archive reference` & `Archive reputation link` require confirmation checkbox only; `Restore reputation link` has zero form fields.
3. **Zero-provider category plain text (`PR-04`):** Categories with `0` active providers render plain text `"No active providers"` rather than a `/providers?categoryId=:id` link.
4. **Confirmation card fold placement:** Taller workflow confirmation cards (`Add/Edit/Archive service area`, `Add/Edit reference`, `Edit tenant preferences`) place `"Back to provider"` / `"Back to tenant"` below the initial desktop fold.
5. **ISO-2 Country code validation (`PR-03`):** Entering `>2` characters in `Service area` Country code returns `422` `"Country code must be a two-letter ISO code."`.

---

### Batch 4 — Properties (`P-01`..`P-08`) & Owners (`O-01`..`O-03`)

#### Created Synthetic Test Records & Status
- `[UI-TEST] Test Plaza` (`5424f1c1-9d2c-4dc9-b9ca-0a5ef376c045`, `office_suites`, 100% `You`) — **Active** (retained for Leasing/Money/Maintenance)
  - `Suite 101` (`708f0474-85ca-435d-a2d4-0e146c9f8dda`) — **Active** (`Vacant`, `Available now`)
  - `Suite 102` (`fff22e2a-cb21-4f2a-bded-10cbfa13765e`) — **Active** (`Vacant`, `Available now`)
  - `Suite 103A` (`cca0c651-7953-4b7f-b450-7e53de5c81a0`) — **Archived**
- `[UI-TEST] Test Cottage` (`136f9641-9703-4ebf-822f-4e4de3ebf37b`, `single_family_home`) — **Archived** (cleanup complete)
- `[UI-TEST] Casey Owner` (`a638582f-417f-4fb7-95d3-2b061eeeac6f`) — **Archived** (cleanup complete)

#### Confirmed Defects

##### Defect `T-03-D1` (Reproduced on `party.contact.archive` during `O-03`) — Rapid submit before initial auto-save finishes fails with `"Workspace writes are unavailable."`
- **Test ID:** `O-03` (same root cause as `T-03-D1`)
- **Severity:** High
- **URL:** `https://demo-a.epmdemo.xyz/parties?workflow=party.contact.archive&target=a638582f-417f-4fb7-95d3-2b061eeeac6f&child=...`
- **Steps to Reproduce:**
  1. Open `Remove` (`party.contact.archive`) on a contact method.
  2. Immediately check `I confirm this action` and click `Remove contact details` while the footer still displays `Unsaved changes` (before initial draft lease/auto-save settles to `Unfinished form saved ...`).
- **Expected Result:** Submit either waits for draft readiness or succeeds cleanly.
- **Actual Result:** Inline alert `"Couldn't complete this action — Workspace writes are unavailable."` Waiting ~1s until `"Unfinished form saved ..."` appears lets the exact same submit succeed.

##### Defect `O-03-D1` — Copy typo `"Loading saved contact details details…"` on contact archive/restore confirmation screens
- **Test ID:** `O-03`
- **Severity:** Low
- **URLs:** `/parties?workflow=party.contact.archive...` and `/parties?workflow=party.contact.restore...`
- **Expected Result:** `"Loading saved contact details…"`
- **Actual Result:** `"Loading saved contact details details…"` (duplicated word `details`).

##### Defect `P-04-D1` — Duplicate `← Back to ...` links on additional workflow forms
- **Test ID:** `P-04`, `P-05`, `O-03` (same pattern as `T-03-D2`)
- **Severity:** Low
- **Locations:** `Add suite`, `Correct occupancy`, `Edit name and identity`, and `Remove contact details` workflow pages each render two identical back links.

#### Plan Deviations Observed (Batch 4)
1. **O-03 `Make primary` element type:** `<ContactList>` renders `Make primary` as an `<a>` link (`&setPrimary=true`), not a `<button>`.
2. **O-02 `Show completed reviews` element type & `Ownership history` heading:** On Owner `Overview`, `Show completed reviews` is a `<button>` rather than a checkbox; on Owner `Properties`, `Scheduled ownership changes` renders per property without a separate `Ownership history` heading under `Current` scope.
3. **P-04 Suite confirmation copy:** `Add suite` / `Edit suite` confirmation cards read `"Home or unit saved"` / `"Home or unit updated"` even for office suites.

#### Discovered Missing Nested Branches, Test Cases & Sub-Components (Batch 4)
1. **`Change ownership` explanatory disclosures (`P-06`):** `How the ownership effective date works` and `How ownership percentages work` collapsibles.
2. **`Remove contact details` `Resolve contact references` group (`O-03`):** Rendered when removing a contact method.
3. **`About availability` help tooltip (`P-01`):** Interactive help disclosure on `/properties`.
4. **Property `Money` tab explicit-period default (`P-03`):** Defaults to empty dates (`"Choose an explicit period to read money activity."`) with two stacked validation sentences when `fromOn > throughOn`.
5. **Restore suite retained availability (`P-04`):** `Restore suite — complete` reports `"Retained availability: Not set"` with `"Review availability"` and `"View restored rental"` action links.

---

### Batch 5A — Leasing Core Lifecycle (`L-01`..`L-06`)

#### Created Synthetic Test Leases & Status
- `Lease D1` (`6bd6d663-04f5-40c3-bf25-9196b25fe2be`, `Suite 101`) — **Voided** (same-day signed, start-date corrected to `2026-12-23`, then voided)
- `Lease D2` (`b021f307-92ac-436f-a7db-54fa3456baa1`, `Suite 101`) — **Voided** (overlapping draft voided)
- `Lease A` (`ec2f56a3-ee4b-40fa-9d57-4f428645a1cb`, `Suite 101`, `2026-11-22`..`2027-06-22`) — **Signed** (rent schedule synced through `Jun 22, 2027`; `$1,000` deposit receipt `aeb37d5e-9772-4471-9ef0-c9470070f874` transferred out to `Lease A-Renewal`)
- `Lease A-Renewal` (`53c1d7a4-ddac-4920-b026-39576790472e`, `Suite 101`, `2027-06-23`..`2028-06-22`) — **Signed** (holds `Transferred in USD 1,000.00`)
- `Lease B` (`f83014b6-929b-4eaf-a355-6e347e4f4efb`, `Suite 102`, `2026-10-01`..`2026-11-15`) — **Ended** (`Actual move out on Nov 17, 2026`)
- `Lease C` (`8daffc1a-65db-4d9e-afda-5c7c2f89d273`, `Suite 102`, `2026-12-20`..`2027-06-22`) — **Terminated** (`Mutual termination`, `Moved out Dec 21, 2026`; Case 1 rescinded, Case 2 completed)
- `Lease D` (`6a8f708a-1062-4ea2-bff4-83ce3ced5816`, `Suite 102`, `2026-12-21`..`2027-06-22`) — **Signed (Early Move-Out Recorded)** (`First vacant day was Dec 22, 2026. Termination is unresolved.`)

#### Confirmed Defects

##### Defect `L-02-D1` — Unexpected HTTP `404` on `GET /api/leases/:id/security-deposit` on voided and pre-deposit leases
- **Test ID:** `L-02`, `L-05`
- **Severity:** Medium
- **Endpoints & Status:**
  - `GET /api/leases/b021f307-92ac-436f-a7db-54fa3456baa1/security-deposit` → HTTP `404` (voided `Lease D2`)
  - `GET /api/leases/53c1d7a4-ddac-4920-b026-39576790472e/security-deposit` → HTTP `404` (`Lease A-Renewal` before deposit carry-over)
- **Steps to Reproduce:** Open a voided lease detail page or a newly signed lease that does not yet have a security deposit account.
- **Expected Result:** Lease detail loads without firing failing `404` network requests for absent deposit accounts.
- **Actual Result:** The client issues `GET /api/leases/:id/security-deposit` and receives HTTP `404`.

##### Defect `L-03-D1` — Product Gap: No UI path to sign a back-dated subsequent lease after an ended lease on the same rental
- **Test ID:** `L-03`, `L-06`
- **Severity:** Medium
- **URL:** `/leases/:id` (`Record signed lease` on `Suite 102` after `Lease B` ended `2026-11-17`)
- **Steps to Reproduce:**
  1. End a historical lease on a rental (`Lease B`, `firstVacantDay = 2026-11-17`), leaving the rental `Vacant since Nov 17, 2026` (lease-owned vacancy).
  2. Create a subsequent lease draft (`Lease C`) on the same rental with back-dated `occupancyStartsOn = 2026-11-22` (`> 2026-11-17`, `< today`).
  3. Attempt `Record signed lease`.
- **Expected Result:** Either historical signing succeeds cleanly because `2026-11-22 >= 2026-11-17` (no overlap), or a clear UI action allows confirming historical move-in.
- **Actual Result:** `Review occupancy` blocks signing (`"Vacant since Nov 17, 2026"` vs move-in `Nov 22, 2026`), and `Correct recorded vacancy` is unavailable because the vacancy is owned by ended `Lease B` (`"Ended lease recorded this vacancy · Review recorded move-out"`). Operators cannot sign a back-dated lease after an ended lease without changing its move-in date to today.

##### Defect `L-06-D1` — `Record rescission` confirmation displays heading `"Termination request withdrawn"`
- **Test ID:** `L-06`
- **Severity:** Low
- **URL:** `/leases/8daffc1a-65db-4d9e-afda-5c7c2f89d273` (`lease.termination.transition` rescission confirmation)
- **Steps to Reproduce:** Accept a termination proposal, then submit `Record rescission`.
- **Expected Result:** Confirmation heading reflects rescission (e.g., `"Termination agreement rescinded"`).
- **Actual Result:** Confirmation heading reads `"Termination request withdrawn"`, even though the server correctly records the case status as `Rescinded request`.

##### Defect `L-06-D2` — Hash link `#lease-termination` does not auto-open collapsed `Early termination requests (N)` `<details>`
- **Test ID:** `L-06`
- **Severity:** Low
- **URL:** `/leases/8daffc1a-65db-4d9e-afda-5c7c2f89d273#lease-termination`
- **Steps to Reproduce:** Complete or close an early termination case so `Early termination requests (N)` collapses, then click `Back to termination requests` (`#lease-termination`).
- **Expected Result:** Smooth-scrolls to `#lease-termination` and auto-opens the enclosing `<details>`.
- **Actual Result:** Scrolls to and focuses `Early termination requests (N)`, but the `<details>` remains collapsed.

##### Defect `G-08-D1` — `Discard` on a `Submission needs checking` recovery card whose command succeeded auto-navigates away from `/settings/recovery`
- **Test ID:** `G-08` / `L-05`
- **Severity:** Low
- **URL:** `https://demo-a.epmdemo.xyz/settings/recovery`
- **Steps to Reproduce:** Interrupt a workflow submission so it appears under `Submission needs checking`, wait for the server command to commit, then click `Discard` on `/settings/recovery`.
- **Expected Result:** Either stays on `/settings/recovery` with an inline notice that the submission already completed, or explicitly directs the user.
- **Actual Result:** Reconciles the command and abruptly navigates away from `/settings/recovery` to the completed confirmation view (e.g., `Renewal option saved`).

#### Plan Deviations & Discovered Sub-Components (Batch 5A)
1. **L-01 `LeaseNamePicker` archived toggle absent:** `/leasing` filter bar has no `includeArchived` checkbox inside the tenant picker.
2. **L-02/L-03 Labels & fields:** Section heading reads `Corrections and voiding` (not `Corrections & voiding`), and `Void lease` requires only `I confirm this action` (no Reason input).
3. **L-02 Participant-date sync helper (discovered sub-component):** Moving a lease start date past participant dates surfaces inline `"Review participant dates"` with a `"Move matching dates with lease"` button (without clicking it, server returns `400` `"Participant dates must fall within the lease contract."`).
4. **L-06 Early termination validation:** Both `Complete termination` and `Record early move-out` enforce `firstVacantDay > occupancyStartsOn` (`"The first vacant day must follow occupancy start and cannot be in the future."` / HTTP `400` `"Actual move-out must follow occupancy start."`).

---

### Batch 5B — Paused: Target Returned HTTP `502 Bad Gateway`

- **Timestamp:** `2026-12-22 19:16:29 UTC` & `2026-12-22 19:16:49 UTC` (immediately following Batch 5A completion at `19:15:20 UTC`, which included `L-05` `finance.deposit.carry_over_deposit` and `L-06` terminations/move-outs)
- **URL:** `https://demo-a.epmdemo.xyz/leasing?templates=true`
- **HTTP Status & Cloudflare Details:** HTTP `502 Bad Gateway` (`epmdemo.xyz | 502: Bad gateway`, Host Error; Ray IDs `a6e17615fd6c18e8`, `a6e17680bea618e8`)
- **Failed Endpoints Observed (`502`):**
  - `GET /api/hosted/session`
  - `GET /api/hosted/settings`
  - `GET /api/operator/home?horizonDays=7&fromOn=2026-12-01&throughOn=2026-12-22&limitPerSection=5`
  - `GET /api/operator/home/attention?limit=5`
  - `GET /leasing?templates=true`
- **Status:** Paused before `L-09` / `L-07` / `L-08` pending recovery of `https://demo-a.epmdemo.xyz/`.

---

### Batch 5B — Stopped by User

- **Timestamp:** `2026-12-22 11:26:44 -08:00`
- **Active URL when stopped:** `https://demo-a.epmdemo.xyz/inspections/0cf29c24-076d-4001-864c-9bb998434ce8`
- **Status:** Subagent terminated immediately on user request (`stop`). Batch 5B (`L-07`–`L-09`), Batch 6 (`M-01`–`M-11`), Maintenance (`MT-01`–`MT-05`), Cross-Cutting (`P2-*`), and final cleanup were not completed.

---

### Batch 5B — Completed: Inspection Templates, Documents & Walkthrough (`L-09`, `L-07`, `L-08`) + Post-502 Deposit Check (`M-11`)

#### Post-502 Deposit Carry-Over Check (`M-11`)
- `Lease A` (`ec2f56a3-ee4b-40fa-9d57-4f428645a1cb`): `Agreed USD 1,000.00 · Received USD 1,000.00 · Transferred out USD 1,000.00` (`0` console errors, `0` failed requests).
- `Lease A-Renewal` (`53c1d7a4-ddac-4920-b026-39576790472e`): `Agreed USD 1,000.00 · Received USD 0.00 · Transferred in USD 1,000.00` (`0` console errors, `0` failed requests).

#### Created / Used `[UI-TEST]` Records
- `[UI-TEST] Office Checklist` (`01751517-a9be-4cab-92ed-7bf50c009a7a`) — **Archived** (cleanup complete).
- `[UI-TEST] Office Checklist Copy` (`f83fe283-17fc-4427-8aca-a24aaddcb0f7`) — **Archived** (cleanup complete).
- `Lease D` (`6a8f708a-1062-4ea2-bff4-83ce3ced5816`) — **Terminated** (`Moved out Dec 22, 2026`, `Mutual termination`, Case `e4ad4494-f889-48d8-b6b8-e77704015b63`).
- `Lease D` document: `ui-test-lease-doc.pdf` (`929cf3b2-62a5-4cf3-98d8-01d7ceafdcb5`, link `91dbd850-0d43-40f4-895d-2191ce06d236`).
- Report 1 (Pre-move-in): `0cf29c24-076d-4001-864c-9bb998434ce8` — **Superseded** by Correction 1 `d9b263fc-7346-4009-b235-2a900aee2138` (**Finalized**); Correction 2 `fdaddf5b-fcaa-4094-b3bd-561c9bb22086` (**Correction abandoned**).
  - Attachments on Report 1: `ui-test-photo.png` (`e3ff1c08-d2c3-4416-a0ea-eb2ce166bbcb`, retained), `ui-test-audio.wav` (`e5de45b4-0558-43bf-a3cd-2f6d9c43f45f`, link `50c11846-dae9-4e09-8f4b-dcd68c63bd8d` archived).
- Report 2 (Post-move-out): `7266281d-b05f-409f-b239-c4d7b3842e6c` — **Finalized** (`Dec 22, 2026, 11:44 AM`); `inspection.comparison.review` completed (`d9b263fc` vs `7266281d`).

#### Confirmed Defects

##### Defect `L-08-D1` — CSP blocks inline photo (`blob:`) and audio (`/api/files/.../content`) previews
- **Test ID:** `L-08`
- **Severity:** High
- **URL:** `https://demo-a.epmdemo.xyz/inspections/0cf29c24-076d-4001-864c-9bb998434ce8` (and `d9b263fc-7346-4009-b235-2a900aee2138` `InspectionPrint`)
- **Response Header (`Content-Security-Policy`):**
  `default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'self'`
- **Console Errors:**
  - Photo: `Loading the image 'blob:https://demo-a.epmdemo.xyz/d102ceaf-c236-4bc3-86ac-490c15eff19c' violates the following Content Security Policy directive: "img-src 'self' data:". The action has been blocked.`
  - Audio: `Loading media from 'https://demo-a.epmdemo.xyz/api/files/e5de45b4-0558-43bf-a3cd-2f6d9c43f45f/content' violates the following Content Security Policy directive: "default-src 'none'". Note that 'media-src' was not explicitly set, so 'default-src' is used as a fallback. The action has been blocked.`
- **Steps to Reproduce:**
  1. Open an inspection report with an attached PNG or WAV file (`/inspections/0cf29c24-076d-4001-864c-9bb998434ce8`).
  2. Click `Preview photo` on `ui-test-photo.png` (or toggle `Include photo previews` in `Printable inspection`).
  3. Click `Play audio` on `ui-test-audio.wav`.
- **Expected Result:** Photo preview renders from its `blob:` URL, and audio/video playback streams from `/api/files/:id/content`.
- **Actual Result:** `Preview photo` renders `"Photo preview unavailable."` + `Retry` button; `Play audio` fails silently due to CSP missing `blob:` in `img-src` and missing `media-src 'self'`.

##### Defect `L-08-D2` — `earlyMoveOutOn` blocks Post-move-out finalization with misleading `"Record actual move-out"` link
- **Test ID:** `L-08`
- **Severity:** Medium
- **URL:** `https://demo-a.epmdemo.xyz/leasing?workflow=inspection.report.finalize&target=7266281d-b05f-409f-b239-c4d7b3842e6c`
- **API Response:** `GET /api/condition-reports/7266281d-b05f-409f-b239-c4d7b3842e6c/finalization-readiness` → `{"moveOutMissing": true, "boundaryOn": null, "incompleteObservationIds": [], "pendingParticipantIds": []}` while `GET /api/leases/6a8f708a-1062-4ea2-bff4-83ce3ced5816/action-readiness` reported `{"earlyMoveOutOn": "2026-12-22", "canRecordEarlyMoveOut": false}`.
- **Steps to Reproduce:**
  1. Record early move-out on an active signed lease (`Lease D`) without completing an early termination case.
  2. Create a Post-move-out inspection draft, complete all observations, and record participant acknowledgment.
  3. Open `Finalize inspection`.
- **Expected Result:** Either early move-out satisfies the move-out inspection boundary, or the blocker copy clearly instructs the operator to complete lease termination (not `"Record actual move-out before finalizing."` linking to `#move-out` where no such button exists).
- **Actual Result:** `Finalize report` is hidden and the form links to `#move-out` with `"Record actual move-out before finalizing."`, even though `#move-out` shows only `"Correct move-out date"` and `"Start early termination"`. Completing early termination flipped `moveOutMissing` to `false` and allowed finalization.

##### Defect `L-08-D3` — `"Participant name unavailable"` on Correction Draft `Before finalizing` checklist
- **Test ID:** `L-08`
- **Severity:** Low
- **URL:** `https://demo-a.epmdemo.xyz/inspections/d9b263fc-7346-4009-b235-2a900aee2138` (while draft)
- **Expected Result:** Displays `[UI-TEST] Jordan Avery` consistently with the `Acknowledgments` section.
- **Actual Result:** `Before finalizing` pending-acknowledgment bullets displayed `"Participant name unavailable"` while `Acknowledgments` resolved `[UI-TEST] Jordan Avery`.

##### Defect `L-08-D4` — Raw enum strings rendered in Condition comparison table
- **Test ID:** `L-08`
- **Severity:** Low
- **URL:** `https://demo-a.epmdemo.xyz/leases/6a8f708a-1062-4ea2-bff4-83ce3ced5816#condition-reports`
- **Expected Result:** Formatted labels (`Needs cleaning`, `Possible tenant damage`).
- **Actual Result:** Raw enum strings (`Needs_cleaning`, `Possible_tenant_damage`).

##### Minor UI / Accessibility Findings (Batch 5B)
- **Empty `<h1>` in layout:** Every page renders an empty `<h1/>` inside `<main>` before the `<aside>`/`<h2>` page title.
- **Unlabeled `Notes` textarea (`L-09`):** In `inspection.template.patch`, the template-level `Notes` `<textarea>` lacks an accessible `<label>` association (`name: ""`).
- **Action link spacing (`L-08`):** Finalized report links (`Prepare settlement with this evidence`, `Report a maintenance issue`, `Add follow-up task`) render without horizontal gap.
- **Label border overlap (`L-08` / `L-09`):** `Room` label overlaps the left border of the Room `<select>` on `/inspections/:id`; `Find tenant by name` touches the input border on `/leasing`.
- **Plan deviation (`L-09`):** No non-`[UI-TEST]` seeded inspection templates existed on `demo-a.epmdemo.xyz`.

---

### Batch 6A — Money: Rent, Late Fees, Expense Categories & Expenses (`M-01`, `M-02`, `M-03`, `M-09`, `M-04`)

#### Created / Modified `[UI-TEST]` Records
- **Rent (`Lease A` `ec2f56a3-ee4b-40fa-9d57-4f428645a1cb`):**
  - Nov 22–30, 2026 Expectation `f27e68b7-7478-4c16-b9a6-f17e0903de1c` (`USD 450.00`, `Still due USD 0.00`, `Paid late`).
  - Dec 1–31, 2026 Expectation `d87f9819-e597-4828-a2f7-897d6d83a097` (`USD 1,500.00`, `Still due USD 1,250.00`).
  - Jun 1–22, 2027 Expectation `37dec1ec-7b31-4435-8eca-f2aca433c66e` (**Voided**).
  - Partial Receipt `cd8aa013-61f5-4017-9374-7d245b573899` (**Voided**) → Replacement `9c9a4142-15df-4894-8684-8dfebc37bd02` (`USD 150.00`, Active).
  - Multi-period Receipt `5f855282-7ef4-4ac8-b132-dbb2306fea1b` (`USD 500.00`, Active).
  - NSF Adjustment `7c7e4831-9afa-4586-8a99-7138218e0a6a` (`+USD 35.00`, **Voided**).
  - NSF Check Receipt `420c8f26-b747-4722-92cf-a1b8c93d3cbe` (`USD 50.00`, **NSF Returned**).
- **Late Fees:**
  - Policy 1 `7de15e29-0b34-4604-a62e-02332f1423c7` (`Lease A`, **Active** — `Void policy` disabled while assessment exists).
  - Dec 2026 Assessment `48180fe2-b0cc-44b9-96ac-07f02f70c915` (`USD 70.00` assessed, `Remaining balance USD 0.00`, `Paid`).
  - Partial Late-Fee Receipt `44803ddd-ef01-4b72-92b3-2692d2654bc3` (`USD 20.00`, **Voided**).
  - Combined Receipt: Rent `0591b6bd-2375-4683-a414-23c38f78762d` (`USD 50.00`) + Late Fee `1224c293-9603-4e1c-880f-a48a2032c161` (`USD 30.00`).
  - Lease-Level Waiver `38c89c7f-6226-4a65-91c2-e5bf5d5fb0a5` (**Revoked**).
  - Policy 2 `b60777e2-ba9e-421c-ba30-c616f5a094c2` (`Lease A-Renewal`, **Voided**).
- **Expenses & Categories:**
  - `[UI-TEST] Testing Fees` category `a41c45b5-c888-4f93-a9ad-5f000d4f8c5c` (**Active** — archive during final cleanup).
  - **Expense 1** `cb1fd1a7-776a-4aba-bc1a-d3005c6df726` (`USD 125.00`, `[UI-TEST] Test Plaza / Suite 101`, `[UI-TEST] Acme Plumbing`, **Active** — retained for `MT-04`); archived PDF `ui-test-expense-receipt.pdf` (`08a59875-aec9-4d53-b7ef-e40148941faa`); Refunds `6c96c0aa` & `985f9502` (both **Voided**).
  - **Expense 2** `79428ea4-b670-49bb-9f1e-a97c07bf962d` (`USD 50.00`, **Voided**).

#### Confirmed Defects

##### Defect `M-03-D1` — Spurious `"unknown outcome"` recovery flash immediately after successful HTTP `201` late-fee writes
- **Test ID:** `M-03`
- **Severity:** Medium
- **Endpoints:** `POST /late-fee-policies` (`201`) and `POST /late-fee-receipts` (`201`)
- **Steps to Reproduce:**
  1. On `Lease A`, open `Set up policy`, fill `fixed_plus_daily_flat`, and click `Save late-fee policy` (or on `/money?tab=late_fees`, open assessment `48180fe2`, click `Record late-fee payment`, submit `USD 20.00`).
- **Expected Result:** HTTP `201` transitions directly to the saved confirmation / updated assessment state.
- **Actual Result:** Immediately after HTTP `201`, the inline form flashes `"A previous \"Configure late-fee policy\" submission has an unknown outcome. Check the committed outcome before submitting again."` with `"Check committed outcome"` (and aborted `GET /api/late-fee-assessments/...`) before auto-reconciling.

##### Defect `M-03-D2` — Wrong target route on `record=late_fee_receipt` allocation link
- **Test ID:** `M-03`
- **Severity:** Medium
- **URL:** `https://demo-a.epmdemo.xyz/money?record=late_fee_receipt&id=44803ddd-ef01-4b72-92b3-2692d2654bc3`
- **Expected Result:** `"Recorded receipt for this allocation"` links to `record=late_fee_receipt&id=44803ddd-ef01-4b72-92b3-2692d2654bc3`.
- **Actual Result:** Links to `record=receipt&id=44803ddd-ef01-4b72-92b3-2692d2654bc3` (the rent receipt route).

##### Defect `M-04-D1` — Misleading `"Deposit refunded · USD 0.00"` label on `Expense saved` confirmation screen
- **Test ID:** `M-04`
- **Severity:** Low
- **Locations:** Completion screens for Expense 1 (`cb1fd1a7`) and Expense 2 (`79428ea4`).
- **Expected Result:** `"Refunded · USD 0.00"`.
- **Actual Result:** `"Deposit refunded · USD 0.00"` (appears to reuse the security-deposit refund label).

##### Defect `M-02-D1` — Raw enum / broken acronym formatting in Rent & Adjustment views
- **Test ID:** `M-02`
- **Severity:** Low
- **Actual Results:**
  - `Payment method` on `record=expectation` receipt row (`cd8aa013`): `Bank_transfer`.
  - `Record rent adjustment` Category `<select>`: `Nsf fee`.
  - `record=receipt`: `"Status recorded"` (lowercase); NSF returned (`420c8f26`): `"Status returned ( n s f)"`.

##### Defect `M-02-D2` / `M-03-D3` / `M-03-D4` / `M-04-D2` — Minor UI, spacing & typo defects
- **`M-02-D2`:** Zero horizontal gap between `"Add follow-up task"` and `"Log a conversation"` on `record=expectation`.
- **`M-03-D3`:** Duplicate `"← Back to lease"` link on `/money?tab=late_fees&leaseId=...`.
- **`M-03-D4`:** Zero horizontal gap on inline `Void reason (required)` / `Reason (required)` labels on late-fee void/waive/revoke/policy-void forms.
- **`M-04-D2`:** `"Loading propertys…"` typo on `task.create` loading state.
- **`M-09` minor:** `"Unsaved changes"` badge renders immediately on opening `Edit expense category` before any edit.

#### Plan Deviations & Discovered Sub-Components (Batch 6A)
1. **M-02 NSF return method guard:** `"Record bank return"` (`finance.rent_receipt.return_nsf`) only renders on bank/check payment methods (`Check`, `Bank transfer`), not `Online payment`.
2. **M-03 Late-fee policy/waiver location:** Policy setup/void and lease-level waivers live on `/leases/:id`, not on `/money?tab=late_fees`.
3. **M-03 Combined receipt entry point:** Accessed via `"Include assessed late fees with this payment"` checkbox inside `Record rent receipt`.
4. **M-01 `More filters` collapse:** Selecting a `Property` on `/money?tab=rent` collapses `More filters`. Intermittent missed client navigation when clicking expectation links inside `RentGroupedLists` (direct URL worked reliably).
5. **M-02 Auto-allocation convenience:** Changing `Amount (USD)` on single-expectation receipt entry automatically syncs `Allocation (USD)`.
