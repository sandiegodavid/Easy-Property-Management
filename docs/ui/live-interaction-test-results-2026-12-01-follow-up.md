# Demo A follow-up release verification

**Date** 2026-12-01 (Pacific)  
**Target** https://demo-a.epmdemo.xyz/  
[Fresh-seed results](live-interaction-test-results-2026-12-01-fresh.md) · [Remediation plan](../active/DEMO_A_FRESH_RELEASE_REMEDIATION_2026-12-01.md)

## Release

Candidate tag `pilot0-20261201-7c873f0b-ui-fix`, built from `7c873f0b` plus the working-tree changes. The Operator source SHA-256 is `7d96543b31705e7f3162c04352148e79dc088ebe77e8f1b34d45cf1def7fcbbc`. The offline build context SHA-256 is `460d1f388348386dcea8c3efb07afcefaa4a03878820e21568a93344b7f38eeb`. The packaged schema resources and dependency lock match the prior pinned release. The GCP Operator image ID is `sha256:67699945927186dbcb7b1254ae6ac7986c39d190ce524015e744be8412f839f3`. The rollout applies only to Demo A and preserves its current seeded workspace.

Hosted HTML pages and hosted 404 responses now use `Cache-Control: no-store, no-transform` to prevent Cloudflare from injecting the analytics beacon. The CSP still permits packaged scripts through `script-src 'self'`. Immutable asset caching is covered by the server regression test. [Cloudflare response transformation documentation](https://developers.cloudflare.com/rules/configuration-rules/response-body-inspection/)

The hosted backup runner captured and verified off-host point `8f913901-865a-4e7b-a739-747c83c17907`. The activation independently checked the same point against the current active workspace binding and a clean protection state before stopping the previous image.

The replacement reached Docker health and returned HTTP 200 from the internal readiness endpoint. The previous image is retained in `epm-op-demo-a-pre-ui-fix-1796187634`. Only the Demo A Operator was recreated.

| Live HTML probe | Status | Cache-Control | CSP script directive | Cloudflare beacon |
| --- | ---: | --- | --- | --- |
| `/home` | 200 | `no-store, no-transform` | `'self'` | Absent |
| `/settings` | 200 | `no-store, no-transform` | `'self'` | Absent |
| `/nonexistent-route` | 404 | `no-store, no-transform` | `'self'` | Absent |
| `/properties/not-a-uuid/overview` | 404 | `no-store, no-transform` | `'self'` | Absent |

## Pre-deployment validation

| Check | Result |
| --- | --- |
| Ruff lint and format check for both Python files | Pass |
| Python web-delivery tests | 55 passed |
| Frontend lint, format and type check | Pass |
| Operator, Admin and Central frontend builds | Pass |
| Home, Leasing and Maintenance targeted browser qualification with retained canary history | 22 passed |

## Live smoke checks

The first serial run stopped at SMOKE-02. SMOKE-03 through SMOKE-05 ran individually afterward. The table records those outcomes and the unchanged serial rerun on the same image. **All five passed together on the rerun in 45.7 seconds.**

| Check | First execution | Serial rerun |
| --- | --- | --- |
| SMOKE-01: Hosted boundary, session, settings and SPA fallback | Pass | Pass |
| SMOKE-02: Home dashboard, search and multi-source overview read parity | Failed | Pass |
| SMOKE-03: Tenant draft recovery lease, CRUD, draft lease create/void and cleanup | Pass | Pass |
| SMOKE-04: Financial ledger, reporting parity and logical storage accounting | Failed | Pass |
| SMOKE-05: Maintenance issue, appointment scheduling, Home calendar and finish flow | Pass | Pass |

## Full live UI suite

The first complete run on the updated live image finished with **59 passed, 1 failed, 0 skipped**. All eight previously failing assertions passed. The remaining failure was a new timeout waiting for Home side collection links. The second full run finished with **60 passed, 0 failed, 0 skipped**. Both runs used the repository Playwright config with Demo A and the dedicated test session.

Run the suite from `application/` with an authenticated Playwright state.

```sh
EPM_DEMO_BASE_URL=https://demo-a.epmdemo.xyz EPM_DEMO_STORAGE_STATE=/path/to/private-state.json npm run test:demo
```

| # | Area | Check | First run | Full rerun |
| ---: | --- | --- | --- | --- |
| 1 | Home | home page shows the day heading, work queue tabs and actions | Pass | Pass |
| 2 | Home | day heading summarizes items needing action | Pass | Pass |
| 3 | Home | work queue tabs switch panels | Pass | Pass |
| 4 | Home | filters button discloses the home filter form | Pass | Pass |
| 5 | Home | side collections link to full collection views | Failed | Pass |
| 6 | Home | inventory summary links vacant and unknown occupancy | Pass | Pass |
| 7 | Home | recorded money shows metrics and the money period | Pass | Pass |
| 8 | Leasing | leasing directory lists the seeded signed leases | Pass | Pass |
| 9 | Leasing | lease status filter narrows the directory | Pass | Pass |
| 10 | Leasing | maple house lease shows terms and participants | Pass | Pass |
| 11 | Leasing | office lease cards read commercial | Pass | Pass |
| 12 | Leasing | lease detail links to its money records | Pass | Pass |
| 13 | Leasing | back to leasing returns to the directory | Pass | Pass |
| 14 | Leasing | create lease draft opens the lease workflow | Pass | Pass |
| 15 | Leasing | birch townhome lease detail shows its late-fee policy and paid assessment | Pass | Pass |
| 16 | Maintenance | maintenance directory lists the seeded active demo issues | Pass | Pass |
| 17 | Maintenance | issue cards show status, priority, category and property | Pass | Pass |
| 18 | Maintenance | category and priority filters narrow the issue list | Pass | Pass |
| 19 | Maintenance | status filter shows the empty state when nothing matches | Pass | Pass |
| 20 | Maintenance | opening an issue shows its quotes and returns to maintenance | Pass | Pass |
| 21 | Maintenance | owner concerns tab lists seeded concerns and filters to an empty state | Pass | Pass |
| 22 | Maintenance | report issue opens the maintenance create workflow | Pass | Pass |
| 23 | Money | money workspace shows its views and rent filters | Pass | Pass |
| 24 | Money | rent tab lists the seeded expectations | Pass | Pass |
| 25 | Money | payment status filter separates paid, partial, and unpaid rent | Pass | Pass |
| 26 | Money | birch townhome shows its rent expectations including unpaid current month | Pass | Pass |
| 27 | Money | willow house prepayment is a paid future expectation | Pass | Pass |
| 28 | Money | expenses tab lists the seeded paid expenses | Pass | Pass |
| 29 | Money | deposits tab lists the funded security deposits | Pass | Pass |
| 30 | Money | scheduled checks tab lists seeded checks across lifecycle states | Pass | Pass |
| 31 | Money | owner reports tab lists pending, verified, and rejected reports | Pass | Pass |
| 32 | Money | late fees tab lists paid and unpaid assessments and filters by payment status | Pass | Pass |
| 33 | Money | reporting tab shows late fees received from seeded payments | Pass | Pass |
| 34 | Owners | owners directory lists the seeded client owners | Pass | Pass |
| 35 | Owners | owner search filters by name | Pass | Pass |
| 36 | Owners | owner cards show related property counts and bounded previews | Pass | Pass |
| 37 | Owners | archived filter shows the empty directory state | Pass | Pass |
| 38 | Owners | ownership status filter keeps current owners in All | Pass | Pass |
| 39 | Owners | opening an owner and returning to the directory | Pass | Pass |
| 40 | Properties | properties directory lists the seeded demo portfolio | Pass | Pass |
| 41 | Properties | property search filters by name and address | Pass | Pass |
| 42 | Properties | portfolio status counts link to matching property filters | Pass | Pass |
| 43 | Properties | review status filter isolates the property needing status review | Pass | Pass |
| 44 | Properties | property cards disclose ownership shares and rental units | Pass | Pass |
| 45 | Properties | archived filter shows the empty directory state | Pass | Pass |
| 46 | Properties | opening a property and returning to the directory | Pass | Pass |
| 47 | Properties | create property opens the portfolio create workflow | Pass | Pass |
| 48 | Providers | providers directory lists the seeded demo providers | Pass | Pass |
| 49 | Providers | provider search filters by name | Pass | Pass |
| 50 | Providers | category filter shows the plumbing providers | Pass | Pass |
| 51 | Providers | provider cards show categories, services, areas and preference | Pass | Pass |
| 52 | Providers | empty search shows the no-providers state | Pass | Pass |
| 53 | Providers | opening a provider and returning to the directory | Pass | Pass |
| 54 | Providers | provider categories link opens the catalog | Pass | Pass |
| 55 | Tenants | tenant directory shows search controls and validates short searches | Pass | Pass |
| 56 | Tenants | tenant search finds a demo tenant by name | Pass | Pass |
| 57 | Tenants | tenant search matches every demo tenant | Pass | Pass |
| 58 | Tenants | tenant directory lists the full demo roster by default | Pass | Pass |
| 59 | Tenants | opening a tenant and returning to the directory | Pass | Pass |
| 60 | Tenants | tenant search shows the empty state for unknown names | Pass | Pass |

## Remaining issues

The manually exercised cases from the previous run are tracked in the [72-case interaction matrix](live-interaction-test-results-2026-12-01-fresh.md#interactive-plan-matrix). Search shortcut focus and parity between the stock provisioning seed and the complete demo CLI seed are open. The Free Pilot AI plan restricts the configuration workflow. The separate manual checklist remains incomplete.

### Intermittent hosted session 503 during rapid navigation

**Steps to reproduce**

1. In an authenticated Demo A session, run SMOKE-02 after deploying the Operator.
2. Visit Home, switch the work-queue tabs, open Calendar and appointments, then return to Home and open Search.
3. Check browser network and console events for `GET /api/hosted/session`.

**Expected result** Each authenticated session check returns HTTP 200 and leaves navigation available.

**Actual result** At 9:01:23 p.m. Pacific, one request returned HTTP 503 with session state `unavailable`. The browser logged the failed resource. Before and after that response, the same endpoint returned HTTP 200 and the workflow assertions passed. The trace identifies the response as coming from the application's session endpoint. The underlying provider failure was not identified. This error did not recur in the serial smoke rerun.

**Cleanup** Read-only workflow. No synthetic records were created by this check.

### Concurrent write invalidated a Home collection cursor during SMOKE-04

**Steps to reproduce**

1. Open https://demo-a.epmdemo.xyz/home and allow Information review to begin loading additional items.
2. Before that pagination request runs, create a valid synthetic expense through `POST /api/expenses` as SMOKE-04 does.
3. Observe `GET /api/operator/home/items?collection=information_review` with the cursor issued before the write.

**Expected result** The displayed Home snapshot remains consistent and the automation observes no unexpected console error. A stale continuation should have a recoverable presentation.

**Actual result** The expense returned HTTP 201. About 230 ms later, the in-flight Home continuation returned HTTP 409 and Chromium logged the failed resource. The expense and reporting checks, void, and final report parity all succeeded. The timing is consistent with the existing source-revision check rejecting the old cursor. This error did not recur in the serial smoke rerun.

**Cleanup** The expense was voided, and the reporting total returned to its baseline.

### Home side collection exceeded the browser test deadline

**Steps to reproduce**

1. Open https://demo-a.epmdemo.xyz/home in a fresh authenticated browser context.
2. Wait for `View all Calendar and appointments` after the side collection headings render.
3. Watch the section status if the link has not appeared within five seconds.

**Expected result** The side collection links become available within the browser test deadline.

**Actual result** In the first full suite, Playwright timed out after five seconds. Calendar, Information review, Recorded money and Inventory still showed the loading status. `GET /api/operator/home` had no completed response in the trace when the test ended. Session bootstrap, workspace bootstrap and the Home attention read returned HTTP 200. The same check passed in the full rerun. The first occurrence remains recorded as an intermittent latency issue.

**Cleanup** Read-only workflow.

### Cleanup verification

The smoke runs archived their synthetic tenants, voided their leases and expenses, completed their appointments, and cancelled their maintenance issues. Financial reporting returned to the pre-test total. Test history remains at those final statuses. A final authenticated read of the recovery endpoint returned HTTP 200 with zero unfinished forms, and Settings reported protection ready. The temporary Playwright session file was removed.
