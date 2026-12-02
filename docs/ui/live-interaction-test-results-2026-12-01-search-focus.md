# Demo A Search focus and Home acceptance verification

**Date** 2026-12-01 (Pacific)  
**Target** https://demo-a.epmdemo.xyz/  
[Previous reliability release](live-interaction-test-results-2026-12-01-reliability.md) · [Remediation plan](../active/DEMO_A_FRESH_RELEASE_REMEDIATION_2026-12-01.md)

## Release

Tag `pilot0-20261201-7c873f0b-search-focus`, built from `7c873f0b` and the working-tree changes. Operator source SHA-256 `7227bb8e31b33af2630835f68377a2aba370e22a963f80867f5a4cf65a3b1206`. Build context SHA-256 `34cc34728561cd20c6fbe9ca1c205b8177a0af868f192adde80002f96884fcfb`. Schema resources and the pinned dependency lock match the previous release. The active Operator image is `sha256:b5d31c8f7940f2b1555bfa3e1b8c13b177b85acd726b0f0c434976d7c7d1b118` and returned internal readiness HTTP 200. The deployment preserved the active workspace and verified off-host point `abae0694-857f-4800-ae70-8290e5a0ae36` before replacement. The previous image is retained as `epm-op-demo-a-pre-search-focus-1796189158`.

## Local Home and Search verification

All 11 Home cards and transport checks passed. The six repaired checks now cover the current dashboard layout, bounded property choices, preserved scope during loading and recovery, unavailable property names, and blocking mismatched runtime data. The Search regression passed for the toolbar link, both keyboard shortcuts, direct typing, and preserving the query on repeat activation. The skip link still focuses workspace content. Hosted SMOKE-02 now asserts focus before typing. ESLint, Prettier and TypeScript checks passed. The expanded local run passed 19 of 21 tests, with two adjacent assertion failures documented below.

## Live smoke checks

The serial gate did not pass. The matrix includes the separate checks executed afterward. The unchanged serial rerun passed all five on the same image (45.9 seconds).

| Check | Individual result |
| --- | --- |
| SMOKE-01: Hosted boundary, session, settings and SPA fallback | Pass |
| SMOKE-02: Home dashboard, search and multi-source overview read parity | Pass |
| SMOKE-03: Tenant draft recovery lease, CRUD, draft lease create/void and cleanup | Pass |
| SMOKE-04: Financial ledger, reporting parity and logical storage accounting | Pass |
| SMOKE-05: Maintenance issue, appointment scheduling, Home calendar and finish flow | Pass |

## Full live UI suite

**60 passed, 0 failed, 0 skipped** against the deployed release.

| # | Area | Check | Result |
| ---: | --- | --- | --- |
| 1 | Home | home page shows the day heading, work queue tabs and actions | Pass |
| 2 | Home | day heading summarizes items needing action | Pass |
| 3 | Home | work queue tabs switch panels | Pass |
| 4 | Home | filters button discloses the home filter form | Pass |
| 5 | Home | side collections link to full collection views | Pass |
| 6 | Home | inventory summary links vacant and unknown occupancy | Pass |
| 7 | Home | recorded money shows metrics and the money period | Pass |
| 8 | Leasing | leasing directory lists the seeded signed leases | Pass |
| 9 | Leasing | lease status filter narrows the directory | Pass |
| 10 | Leasing | maple house lease shows terms and participants | Pass |
| 11 | Leasing | office lease cards read commercial | Pass |
| 12 | Leasing | lease detail links to its money records | Pass |
| 13 | Leasing | back to leasing returns to the directory | Pass |
| 14 | Leasing | create lease draft opens the lease workflow | Pass |
| 15 | Leasing | birch townhome lease detail shows its late-fee policy and paid assessment | Pass |
| 16 | Maintenance | maintenance directory lists the seeded active demo issues | Pass |
| 17 | Maintenance | issue cards show status, priority, category and property | Pass |
| 18 | Maintenance | category and priority filters narrow the issue list | Pass |
| 19 | Maintenance | status filter shows the empty state when nothing matches | Pass |
| 20 | Maintenance | opening an issue shows its quotes and returns to maintenance | Pass |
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

## Live Search keyboard verification and cleanup

Both Ctrl+K and ⌘+K opened Search with focus in the query input. The browser accepted typing immediately, showed the short-query prompt, found the seeded Alder House record and preserved the query and archived filter on repeat activation. Back to Home worked. The standalone check found no console errors, uncaught page errors or HTTP 5xx. The recovery endpoint returned HTTP 200 with zero unfinished forms. Smoke actions retained only their intended lifecycle history.

## Remaining issues

The separate [manual interaction checklist](live-interaction-test-results-2026-12-01-fresh.md#interactive-plan-matrix) still has incomplete coverage. Stock provisioning seed parity remains open.

### Local Property Documents test expects the former occupancy label

**Steps to reproduce**

1. Run the local navigation acceptance file with a packaged browser bundle.
2. In the test titled “property documents tab opens the documents section,” open a seeded property overview on the local acceptance server at http://127.0.0.1:18744.
3. Compare the links in the Property sections navigation against the test's expected list.

**Expected result** The navigation test reaches its Documents action and verifies the rendered document section.

**Actual result** The navigation assertion times out before clicking Documents. The current tab is labeled `Occupancy & availability`, while the test expects `Home`. The failure is a locator assertion without a related HTTP or console error in its output.

**Cleanup** The local runner uses a disposable workspace.

### Local Owners directory test expects a generic search label

**Steps to reproduce**

1. Run the local navigation acceptance file with a packaged browser bundle.
2. Open http://127.0.0.1:18744/owners in the “owners directory search narrows to the matching owner and opens its overview” test.
3. Inspect the search field label.

**Expected result** The test enters its query in the visible Owners directory search and verifies the filtered results.

**Actual result** The test waits for an exact label of `Search` and hits its 30-second deadline. The rendered textbox is labeled `Search owners`. This is a separate control from workspace Search. Both synthetic owner results are visible before the fill attempt. The failure output contains no related HTTP status or console error.

**Cleanup** The local runner uses a disposable workspace.

### Hosted Settings briefly returned 503 immediately after cutover

**Steps to reproduce**

1. Activate the new Operator and wait for Docker health and internal readiness.
2. Start SMOKE-01 immediately using a retained authenticated session.
3. Inspect the concurrent `GET /api/hosted/session` and `GET /api/hosted/settings` requests.

**Expected result** After the application admits the session, authenticated Settings returns HTTP 200.

**Actual result** The initial run received HTTP 503 and state `unavailable` from `https://demo-a.epmdemo.xyz/api/hosted/settings`. The browser had already started its session read about seven milliseconds earlier, but the trace did not contain a completed response for it. The Settings endpoint separately checks local session authority, so a race with renewal is one possible explanation. The cause remains unverified. SMOKE-01 passed when repeated individually and in the final serial run. The initial check stopped at its API assertion before a final console assertion.

**Cleanup** Read-only test. The previous container is retained and the workspace remains on the new release.
