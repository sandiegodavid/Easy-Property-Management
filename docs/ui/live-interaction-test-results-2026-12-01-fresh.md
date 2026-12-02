# Fresh Demo A release and UI verification

**Date** 2026-12-01 (Pacific)  
**Target** https://demo-a.epmdemo.xyz/  
[Interaction test plan](interaction-test-plan.md) · [Earlier rollout and rollback](live-interaction-test-results-2026-12-01.md) · [Remediation plan](../active/DEMO_A_FRESH_RELEASE_REMEDIATION_2026-12-01.md)

## Build and seed

The release was built from `hosted_mvp` at `7c873f0b` using the GCP host's pinned dependency lock. The Operator and Admin images were built offline on `epm-h02-host`. Only Demo A is in the activation scope.

| Artifact | Pin or SHA-256 |
| --- | --- |
| Release tag | `pilot0-20261201-7c873f0b-fresh` |
| Operator | `3299cce776f466cf6136e0138d20240c236d82315e635c14c9e9d6dfb354db16` |
| Admin build | `e8b3f40e829eecc5d27cea79c55ff1025134065dbdd0366251792cdb9fde8916` |
| Source dataset | `e7e28d2fb84d7c9ec8a7309061b7d191b51d08e783f3d50bc837e9ec6f34e8c5` |
| Generated seed archive | `71b2720a0283c57e22c564a181584a57c7dcc101ba41ef133ea43a6351f3b810` |
| Previous Operator | `819a5ac22ae76e4d9ab44e3a5fe8f5c2d57a70f7040b6a35c81f82015cc4a2f6` |

The complete checked-in seeder created 219 records. The exact Operator image accepted the staged workspace with Demo A's existing identity. The staged record counts included 14 properties, 9 leases, 12 tenants, 40 expenses, 6 prepaid checks, 9 maintenance issues, 2 owner concerns, and 3 owner rent reports. All five local smoke checks passed.

The user confirmed the maintenance window and signed into a dedicated canary session. A labelled synthetic checkpoint task was created (HTTP 201), cancelled (HTTP 200), and verified cancelled in the previous workspace. The supported runner created and verified off-host point `6376fa4d-c819-4dce-9d78-d5f06cd4cc06` with healthy protection and no dirty state before the cutover.

The previous workspace was retained at `active.bak-fresh-1796186697`. The newly seeded active workspace was backed up and verified off-host as point `3ee139b0-dd66-4379-8e98-df26fb04a9ad` before its serving container started. The exact new pin reached Docker health and internal readiness HTTP 200.

## Live smoke

All five checks executed on the new live pin. The unmodified serial suite stopped at SMOKE-01. SMOKE-02 through SMOKE-05 were then run individually with the same assertions and in their normal order.

| ID | Workflow | Functional assertions | Strict result |
| --- | --- | --- | --- |
| SMOKE-01 | Hosted session, settings, API authorization and SPA fallback | Passed. Authenticated Home and Settings returned 200. Anonymous API access returned 401. Both invalid HTML routes returned 404 with the SPA fallback. | Failed at the console assertion |
| SMOKE-02 | Home, search and resource overview read parity | Passed. Checked Home and its source links, Search, Property Overview and Owner Overview. | Failed at the console assertion |
| SMOKE-03 | Tenant draft recovery, tenant create/archive and lease create/void | Passed. The temporary lease was voided and the test draft was cleared. | Failed at the console assertion |
| SMOKE-04 | Financial ledger, reporting parity and logical storage | Passed. The temporary expense was voided and report totals returned to the baseline. | Failed at the console assertion |
| SMOKE-05 | Maintenance issue, appointment, Home calendar and completion | Passed. The test reached appointment completion, issue cancellation and the recovery cleanup assertion. | Failed at the console assertion |

Every run reached the final console assertion, which follows the uncaught page-error check in the guard. That console failure short-circuited the final HTTP 5xx assertion. See Open issue 1. Rollout stopped at Demo A. The smoke design prescribes rollback for release-introduced defects, and the same CSP error was observed on the previous pin. The new pin remains serving on Demo A with the rollout gate open.

## Full live UI browser suite

All 60 tests from `application/apps/web/tests-demo/` ran against the new live Demo A release. **52 passed, 8 failed, 0 skipped** in 2m 28s. A temporary Playwright configuration supplied Demo A as the base URL and used the dedicated authenticated session. The only change in the copied tests was replacing the hard-coded local Origin for the Reporting request. The separate interaction checklist follows.

| Area | Passed | Failed |
| --- | ---: | ---: |
| Home | 5 | 2 |
| Leasing | 5 | 3 |
| Maintenance | 4 | 3 |
| Money | 11 | 0 |
| Owners | 6 | 0 |
| Properties | 8 | 0 |
| Providers | 7 | 0 |
| Tenants | 6 | 0 |

| # | Area | Check | Result |
| ---: | --- | --- | --- |
| 1 | Home | home page shows the day heading, work queue tabs and summary scope | Fail. Open issue 3. |
| 2 | Home | day heading summarizes items needing action | Pass |
| 3 | Home | work queue tabs switch panels | Pass |
| 4 | Home | filters button discloses the home filter form | Pass |
| 5 | Home | side collections link to full collection views | Pass |
| 6 | Home | inventory summary links vacant and unknown occupancy | Pass |
| 7 | Home | recorded money shows metrics and the money period | Fail. Open issue 3. |
| 8 | Leasing | leasing directory lists the seeded leases | Fail. Open issue 4. |
| 9 | Leasing | lease status filter narrows the directory | Pass |
| 10 | Leasing | maple house lease shows terms and participants | Pass |
| 11 | Leasing | office lease cards read commercial | Pass |
| 12 | Leasing | lease detail links to its money records | Pass |
| 13 | Leasing | back to leasing returns to the directory | Fail. Open issue 4. |
| 14 | Leasing | create lease draft opens the lease workflow | Pass |
| 15 | Leasing | birch townhome lease detail shows its late-fee policy and paid assessment | Fail. Open issue 3. |
| 16 | Maintenance | maintenance directory lists the seeded demo issues | Fail. Open issue 4. |
| 17 | Maintenance | issue cards show status, priority, category and property | Pass |
| 18 | Maintenance | category and priority filters narrow the issue list | Fail. Open issue 4. |
| 19 | Maintenance | status filter shows the empty state when nothing matches | Pass |
| 20 | Maintenance | opening an issue shows its quotes and returns to maintenance | Fail. Open issue 4. |
| 21 | Maintenance | owner concerns tab lists seeded concerns and filters to an empty state | Pass |
| 22 | Maintenance | report issue opens the maintenance create workflow | Pass |
| 23 | Money | money workspace shows its views and rent filters | Pass |
| 24 | Money | rent tab lists the seeded expectations | Pass |
| 25 | Money | payment status filter separates paid, partial, and unpaid rent | Pass |
| 26 | Money | birch townhome shows its rent expectations including unpaid current month | Pass |
| 27 | Money | willow house prepayment is a paid future expectation | Pass |
| 28 | Money | expenses tab lists the seeded paid expenses | Pass |
| 29 | Money | deposits tab lists the funded security deposits | Pass |
| 30 | Money | scheduled checks tab lists seeded checks across lifecycle states | Pass |
| 31 | Money | owner reports tab lists pending, verified, and rejected reports | Pass |
| 32 | Money | late fees tab lists paid and unpaid assessments and filters by payment status | Pass |
| 33 | Money | reporting tab shows late fees received from seeded payments | Pass |
| 34 | Owners | owners directory lists the seeded client owners | Pass |
| 35 | Owners | owner search filters by name | Pass |
| 36 | Owners | owner cards show related property counts and bounded previews | Pass |
| 37 | Owners | archived filter shows the empty directory state | Pass |
| 38 | Owners | ownership status filter keeps current owners in All | Pass |
| 39 | Owners | opening an owner and returning to the directory | Pass |
| 40 | Properties | properties directory lists the seeded demo portfolio | Pass |
| 41 | Properties | property search filters by name and address | Pass |
| 42 | Properties | portfolio status counts link to matching property filters | Pass |
| 43 | Properties | review status filter isolates the property needing status review | Pass |
| 44 | Properties | property cards disclose ownership shares and rental units | Pass |
| 45 | Properties | archived filter shows the empty directory state | Pass |
| 46 | Properties | opening a property and returning to the directory | Pass |
| 47 | Properties | create property opens the portfolio create workflow | Pass |
| 48 | Providers | providers directory lists the seeded demo providers | Pass |
| 49 | Providers | provider search filters by name | Pass |
| 50 | Providers | category filter shows the plumbing providers | Pass |
| 51 | Providers | provider cards show categories, services, areas and preference | Pass |
| 52 | Providers | empty search shows the no-providers state | Pass |
| 53 | Providers | opening a provider and returning to the directory | Pass |
| 54 | Providers | provider categories link opens the catalog | Pass |
| 55 | Tenants | tenant directory shows search controls and validates short searches | Pass |
| 56 | Tenants | tenant search finds a demo tenant by name | Pass |
| 57 | Tenants | tenant search matches every demo tenant | Pass |
| 58 | Tenants | tenant directory lists the full demo roster by default | Pass |
| 59 | Tenants | opening a tenant and returning to the directory | Pass |
| 60 | Tenants | tenant search shows the empty state for unknown names | Pass |

## Interactive plan matrix

This matrix maps the local interaction plan to the hosted results. Partial rows specify the actions actually exercised. The 72-row workflow checklist includes additional manual mutations, state transitions and cleanup; it remains incomplete. All visited pages remain subject to Open issue 1.

| ID | Scenario | Result |
| --- | --- | --- |
| G-01 | Landing & Redirect | Pass. Authenticated redirect supplied the 7-day horizon, December range, nine desktop links and hosted connection status. |
| G-02 | Keyboard Shortcut & Search | Partial. Ctrl+K opened Search, a single character showed the minimum-length prompt, the archived toggle applied, Alder House opened, and Back to Home worked. Initial focus landed on the Search content section (Open issue 5). |
| G-03 | Unfinished Forms / Draft Recovery | Partial. SMOKE-03 exercised tenant draft recovery and removed the test draft. Post-test Unfinished forms showed zero. |
| G-04 | Theme Persistence | Not exercised on this release |
| G-05 | Responsive Narrow Nav & Overflow | Partial. No horizontal overflow on Home, Properties, Money or Settings at 320 and 390 px. Drawer and desktop More behavior need interaction coverage. |
| G-06 | Invalid Route Fallback | Pass. Both HTML routes returned 404, rendered Page unavailable and returned to the working Home page through the link. |
| H-01 | Filters & URL Sync | Partial. The filter disclosure and default URL passed. Property selection, date changes and filter reset need coverage. |
| H-02 | Manual Refresh | Not exercised on this release |
| H-03 | Work Queue Sub-tabs & Expandable Cards | Partial. All three queue tabs switched. The manual expand/collapse and action-link checklist needs coverage. |
| H-04 | Full Collection Drill-downs | Partial. Automated collection-link checks passed. All five detail views and Back behavior need coverage. |
| H-05 | Recorded Money & Inventory Links | Pass for navigation. Rent received opened Reporting with the December date range and the inventory link opened the vacant-unit filter. The automated period copy assertion remains open (Open issue 3). |
| P-01 | Portfolio Filters & Quick Links | Partial. Directory, search, status filters, cards and detail navigation passed. |
| P-02 | Create Property (Validation + Happy Path) | Partial. Create Property opened. Submission and validation need coverage. |
| P-03 | Property Detail Sub-tabs (all 8) | Partial. Read parity covered the Overview. The other sub-tabs need coverage. |
| P-04 | Units / Spaces CRUD | Not exercised on this release |
| P-05 | Property Setup Edit, Ownership & Archive/Restore | Not exercised on this release |
| P-06 | Information Review / Coverage Flow | Not exercised on this release |
| O-01 | Directory Filters & Links | Partial. Owner directory, search, status filters and detail links passed. |
| O-02 | Owner Detail Sub-tabs (all 7) | Partial. Read parity covered the Overview. Remaining sub-tabs and date-filter handoff need coverage. |
| O-03 | Owner Edit & Contact/Identity Lifecycle | Not exercised on this release |
| T-01 | Default Roster and Search | Partial. Roster, search and empty state were covered automatically. See the automated matrix. |
| T-02 | Create Tenant (Validation + Happy Path) | Partial. SMOKE-03 exercised synthetic tenant creation and archive. The full manual validation sequence and contact preferences need coverage. |
| T-03 | Edit Tenant, Contact Methods & Official ID | Not exercised on this release |
| T-04 | Archive & Restore Tenant | Partial. The smoke archived its synthetic tenant. Restore needs coverage. |
| L-01 | Lease List, Filter & Pagination | Partial. Nine signed leases and one retained voided lease. The default-directory tests expected nine total (Open issue 4). |
| L-02 | Create, Edit & Lifecycle Transitions on Lease Draft | Partial. Draft opening, create and void passed in automated and smoke coverage. The manual form-validation and edit/sign paths need coverage. |
| L-03 | Lease Documents & Inspections | Partial. The lease detail rendered document and inspection entry points. Write workflows need coverage. |
| L-04 | Inspection Templates | Partial. Templates link and route loaded. Template CRUD needs coverage. |
| M-01 | `Rent` (`/money?tab=rent`) | Partial. Seeded expectations, payment-status filters and two seeded rental contexts passed. The full filter and payment flow needs coverage. |
| M-02 | `Received rent` (`/money?tab=receipts`) | Partial. Received rent route rendered. Receipt mutations and filters need coverage. |
| M-03 | `Expenses` (`/money?tab=expenses`) | Partial. Expense browse passed. Smoke recorded and voided a synthetic expense and verified report parity. The detailed refund and evidence flows need coverage. |
| M-04 | `Deposits` (`/money?tab=deposits`) | Partial. Browse coverage passed for funded deposits. Creation, filters and settlement need coverage. |
| M-05 | `Scheduled checks` (`/money?tab=checks`) | Partial. Seeded check states rendered. The complete filter and write paths need coverage. |
| M-06 | `Owner reports` (`/money?tab=reports`) | Partial. Pending, verified and rejected reports rendered. Creation and lifecycle need coverage. |
| M-07 | `Expense categories` (`/money?tab=categories`) | Partial. Eight shared expense categories appeared. CRUD needs coverage. |
| M-08 | `Reporting` (`/money?tab=reporting`) | Partial. Smoke verified reporting parity and the automated late-fee totals test passed. The invalid range and full property-state matrix need coverage. |
| MT-01 | `Issues` Filters & `More filters` | Partial. Read/filter checks encountered the cancelled smoke fixture in the all-status scope (Open issue 4). Excluding Cancelled restored nine issues and hid the smoke fixture. The full More filters matrix needs coverage. |
| MT-02 | Report Issue & Detail Lifecycle | Partial. Report workflow opened. Smoke created and cancelled a synthetic issue. Full validation and in-progress transition need coverage. |
| MT-03 | Issue Sub-workflows (Quotes, Appointments, Tasks, Evidence, Linked Expenses) | Partial. Smoke linked a synthetic appointment, verified Home calendar, and completed the appointment. Other sub-workflows need coverage. |
| MT-04 | `Owner concerns` (`/maintenance?tab=concerns`) | Partial. Two seeded concerns appeared and empty-state filtering passed. Recorded concern lifecycle needs coverage. |
| PR-01 | Filters, `More filters` & Pagination | Partial. Read-only searches, categories and card checks ran. The full More filters and pagination matrix needs coverage. |
| PR-02 | Create, Edit, Preferences, References & Archive Provider | Not exercised on this release |
| PR-03 | Provider Categories Link & CRUD | Partial. Provider category catalog route and navigation passed. CRUD and history need coverage. |
| S-01 | Appearance & Home Refresh | Partial. Preferences controls loaded. Saving, reload and restoring baseline need coverage. |
| S-02 | Navigation Order & Visibility | Partial. Navigation controls loaded. Saving, More behavior and restoring baseline need coverage. |
| S-03 | AI Assistance (`/settings/ai`) | Hosted plan restriction. /settings/ai returned 200 with the Free Pilot AI connection restriction. Configuration and draft operations remain untested. |
| P2-OF-01 | Create Office Property & Multi-Suite CRUD | Not exercised on this release |
| P2-OF-02 | Scheduled Occupancy Lifecycle | Not exercised on this release |
| P2-OW-01 | `Change ownership` & Share Validation | Not exercised on this release |
| P2-OW-02 | Primary Contact Switching & Removal | Not exercised on this release |
| P2-OW-03 | Shared Identity Multi-Role Reuse (`/parties`) | Partial. /parties redirected to /tenants. Shared identity reuse across roles needs coverage. |
| P2-PR-01 | Provider Sub-records Lifecycle | Not exercised on this release |
| P2-PR-02 | Provider Full Official ID Reveal & Assignment Gate | Not exercised on this release |
| P2-LS-01 | Draft Rent Terms, Participants & Official ID Gate | Not exercised on this release |
| P2-LS-02 | Renewal Options | Not exercised on this release |
| P2-LS-03 | Inspection Checklist, Correction & Condition Comparison | Not exercised on this release |
| P2-LS-04 | `Void lease` Discovery & Execution | Not exercised on this release |
| P2-MN-01 | Partial / Multi-Period Rent Allocation, Timeliness & Void Expectation | Not exercised on this release |
| P2-MN-02 | Prepaid Check Deposit, Return & Replace | Not exercised on this release |
| P2-MN-03 | Expense Context Edit & Expense Refunds | Not exercised on this release |
| P2-MN-04 | Full Deposit Settlement Lifecycle | Not exercised on this release |
| P2-MN-05 | Owner Rent Report Full Lifecycle | Not exercised on this release |
| P2-MT-01 | Edit Issue & Correct Reporter | Not exercised on this release |
| P2-MT-02 | Quotes, Provider Assignment & Avoided Override | Not exercised on this release |
| P2-MT-03 | Appointments, Cost Context, Linked Expense & Work Journal | Not exercised on this release |
| P2-TK-01 | Tasks Quick Add, Timed Deadlines, Time Zones & DST | Partial. Create task opened. Selecting Tenant loaded twelve options from `GET /api/operator/tenants?limit=50` (HTTP 200). Timed creation and DST were outside this check. |
| P2-TK-02 | Waiting Context & Home `Waiting` Tab | Not exercised on this release |
| P2-TK-03 | Task Reminders | Not exercised on this release |
| P2-TK-04 | Conversations Draft → Record → Correct | Partial. Conversations view opened. Draft, record and correct need coverage. |
| P2-TK-05 | Retained Sources (`/conversations?intake=true`) | Partial. Retained sources view and filters rendered. Retain/review actions need coverage. |
| P2-FL-01 | Attach, Download & Archive Evidence | Not exercised on this release |
| P2-CF-01 | Two-Tab Stale Revision Conflict | Not exercised on this release |

## Remaining issues and cleanup

### 1. Cloudflare analytics CSP violation blocks the hosted gate

**Steps to reproduce**

1. Sign in at https://demo-a.epmdemo.xyz/.
2. Open https://demo-a.epmdemo.xyz/home and inspect the browser console.
3. Repeat on https://demo-a.epmdemo.xyz/settings or run the unchanged hosted smoke suite.

**Expected result** Authenticated navigation is free of unexpected console errors.

**Actual result** Both pages returned HTTP 200. The browser refused to load `https://static.cloudflareinsights.com/beacon.min.js` under `Content-Security-Policy: script-src 'self'`. The external request was blocked by the browser before an HTTP response. Each smoke test failed on this console message. The same observation on the previous image establishes that the issue predates this release.

**Cleanup** Read-only reproduction. There were no changes to CDN configuration or application CSP.

### 2. Hosted provisioning and release validation use different seed paths

**Steps to reproduce**

1. Provision an isolated Demo workspace with the host's stock `synthetic_seed.py`.
2. Separately initialize a workspace with the same checked-in source data through `application/demo/seed.py`.
3. Compare the deposit settlements, scheduled checks, owner reports and owner concerns.

**Expected result** Both paths provide the same supported demo scenarios.

**Actual result** The stock path omits those scenarios. This rollout generated the complete fixture through `application/demo/seed.py` and verified that workspace with the release image before activation. The difference was found during local seed preparation, with no live HTTP or browser console failure.

**Cleanup** The checked-in dataset and both seeding implementations were left as found.


### 3. Three demo acceptance assertions use older Home and lease screens

**Steps to reproduce**

1. On https://demo-a.epmdemo.xyz/home, inspect the Home summary and Recorded money section.
2. In https://demo-a.epmdemo.xyz/leasing, open Birch Townhome and expand the lease terms. Inspect Manage late fees.
3. Open https://demo-a.epmdemo.xyz/money?tab=late-fees and filter the assessments by payment status.

**Expected result** The automated suite looks for `Scope: All properties.`, a label beginning `Recorded money period:`, and an inline paid USD 100 Birch assessment under the lease's Manage late fees.

**Actual result** Home and Leasing returned HTTP 200. Home shows `Period: Dec 1, 2026 – Dec 31, 2026` and the summary no longer renders the expected scope sentence. The Birch lease shows the configured policy and lease-level waiver controls. The Money Late fees view loads paid and unpaid assessments, and Reporting matches the seeded fee receipts. The lease's inline assessment assertion is out of sync with the current navigation. See Open issue 1 for the shared console error.

**Cleanup** Read-only reproduction.

### 4. Smoke history changes exact-count fixture assertions

**Steps to reproduce**

1. Run hosted SMOKE-03 and SMOKE-05 on a fresh seed.
2. Open https://demo-a.epmdemo.xyz/leasing with the default All statuses filter, then select Signed and Voided.
3. Open https://demo-a.epmdemo.xyz/maintenance and compare the default results and Plumbing category to the clean-seed expectations.

**Expected result** The demo browser assertions expect nine total leases, nine issue cards and four Plumbing issues.

**Actual result** Both pages returned HTTP 200. All statuses listed ten leases, with nine Signed and one Voided. Maintenance's default status scope included the cancelled smoke issue. The affected overall and Plumbing views showed ten and five cards respectively. Excluding Cancelled restored nine issues and removed the smoke fixture from the result. See Open issue 1 for the shared console error.

**Cleanup** Retained the voided lease and cancelled issue as test audit history. Their active states were removed by the smoke workflows.


### 5. Search shortcut focus differs from the interaction plan

**Steps to reproduce**

1. Open https://demo-a.epmdemo.xyz/home in a signed-in browser.
2. Press Ctrl+K and check the focused element after the route changes.
3. Enter one character, then `Alder`, turn on `Include archived records`, and open the property result.

**Expected result** The interaction plan specifies that the Search shortcut puts focus on the Search control so the operator can type immediately.

**Actual result** The shortcut opened `/search`. Initial focus landed on the Search content section. The search field needed its own focus. The short-query prompt, archived toggle, result navigation and Back to Home worked. The observed first-party requests returned successfully, and the standalone reproduction emitted no uncaught exception. See Open issue 1 for the shared console error.

**Cleanup** Read-only reproduction.

### Cleanup verification

SMOKE-03 archived the synthetic tenant and voided the lease. SMOKE-04 voided the synthetic expense and verified that reporting returned to its earlier total. SMOKE-05 completed the appointment and cancelled the synthetic maintenance issue. The test records remain in history at those lifecycle states. The independently loaded recovery page confirmed `0 forms` after smoke. The hosted Settings endpoint returned HTTP 200 with protection `ready`. The supplemental browser pass recorded zero uncaught page exceptions and no unexpected HTTP 4xx or 5xx on the first-party responses it observed. The two deliberate invalid-route requests returned 404.
