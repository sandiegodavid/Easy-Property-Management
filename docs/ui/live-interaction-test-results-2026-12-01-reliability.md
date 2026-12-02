# Demo A session and Home reliability verification

**Date** 2026-12-01 (Pacific)  
**Target** https://demo-a.epmdemo.xyz/  
[Previous incident evidence](live-interaction-test-results-2026-12-01-follow-up.md#remaining-issues) · [Remediation plan](../active/DEMO_A_FRESH_RELEASE_REMEDIATION_2026-12-01.md)

## Release

Candidate `pilot0-20261201-7c873f0b-reliability` uses base commit `7c873f0b` plus the working-tree release changes. The Operator source SHA-256 is `a332dbbc18e10004c5813cd6308dd6e020e1fdaa7a32e808d769906f44464a8b`. The offline build context SHA-256 is `20dc94d7e3b366c3af0e8ac6a7a7b75225fe12d97f9d4350083fad9531e7897b`. The immutable GCP image ID is `sha256:c1bc113eb199cec45ceca18f9e6bca82110fd4f80e59c69bf4ba3b00d8e4f856`. Packaged schemas and locked dependencies match the previous release. The current workspace was retained. The installed runner captured and verified off-host point `51dc2a66-b0e4-421d-b553-8986ca54c356` before activation.

## Changes

| Previous observation | Fix |
| --- | --- |
| Session status briefly returned HTTP 503 when the retained revocation observation expired. | The normal session status read requests signed evidence for that session at the deadline and rechecks local authority after applying it. A genuine identity service outage still fails closed with HTTP 503. |
| An expense write invalidated a Home card pagination cursor, returning HTTP 409 and logging a browser error. | Inline continuations can receive a structured stale response and keep the original preview with a refresh button. Explicit collection paging still uses its existing 409 restart contract. Cursor scope and runtime checks still apply. |
| Home side collection links missed the five-second browser deadline. | The full Home query starts first. Independent attention starts after the full result or a one-second fallback. Automatic attention pagination waits until the initial full load settles, and card continuations are low-priority network requests. |

## Pre-deployment validation

| Check | Result |
| --- | --- |
| Home API and hosted identity integration tests | 71 passed |
| Focused browser regressions with updated acceptance wheel | 3 passed before activation, 4 passed in the final local run |
| Ruff, ESLint, Prettier, TypeScript and contract reproducibility | Pass |
| Operator build and immutable GCP image | Pass |

## Live smoke checks

All five passed together in the original serial run (47.2 seconds).

| Check | Result |
| --- | --- |
| SMOKE-01: Hosted boundary, session, settings and SPA fallback | Pass |
| SMOKE-02: Home dashboard, search and multi-source overview read parity | Pass |
| SMOKE-03: Tenant draft recovery lease, CRUD, draft lease create/void and cleanup | Pass |
| SMOKE-04: Financial ledger, reporting parity and logical storage accounting | Pass |
| SMOKE-05: Maintenance issue, appointment scheduling, Home calendar and finish flow | Pass |

## Full live UI suite

**60 passed, 0 failed, 0 skipped** using the repository's demo Playwright project against the new live image.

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

## Targeted live verification

- The activation reached Docker health and internal readiness HTTP 200. The previous image remains available as `epm-op-demo-a-pre-reliability-1796188512`.
- Reused the Information review cursor issued before the synthetic smoke mutations. The direct collection route returned HTTP 409 as designed. With `reportStale=true`, the same request returned HTTP 200, the current source marker and `continuation_stale`, with no substituted rows.
- Both side collection links appeared on 5 new browser contexts in 2143–3166 ms from navigation.
- A request made after the previous signed revocation status deadline returned HTTP 200. The session ID stayed the same and the verified observation deadline advanced.
- Smoke cleanup left zero unfinished forms. Hosted settings returned HTTP 200 with protection ready. Voided and cancelled synthetic history was retained. The dedicated browser was closed and its temporary Playwright state was removed.

## Remaining issues

The prior [interaction matrix](live-interaction-test-results-2026-12-01-fresh.md#interactive-plan-matrix) records the separate manual coverage still outstanding. Search shortcut focus and stock/demo seed parity remain tracked in the remediation plan.

### Legacy local Home checks still expect removed UI elements

**Steps to reproduce**

1. Build the local acceptance wheel with `npm run package:web` from `application/`.
2. Run the local `home-cards.spec.ts` and `home-transport.spec.ts` acceptance files.
3. Open the failure contexts for the assertions that look for the Home summary region or `.home-scope` on `http://127.0.0.1:18744/home`.

**Expected result** The local tests verify the current dashboard and scope controls.

**Actual result** Six older checks still expect those removed selectors. The same assertions failed against the preceding bundle. The supplied failure contexts show locator timeouts rather than an HTTP or console error. The broader local acceptance run is separate from the hosted demo browser suite.

**Cleanup** The acceptance runner disposed of its temporary local workspace.
