# Demo A Settings and navigation verification

**Date** 2026-12-01 (Pacific)  
**Target** https://demo-a.epmdemo.xyz/  
[Previous cutover and navigation findings](live-interaction-test-results-2026-12-01-search-focus.md#remaining-issues) · [Remediation plan](../active/DEMO_A_FRESH_RELEASE_REMEDIATION_2026-12-01.md)

## Release

Tag `pilot0-20261201-7c873f0b-settings`. The release uses commit `7c873f0b` and the working-tree changes. The package source SHA-256 is `4ad4e464523740ba10ac36c5ac8218cf907503c45b7a5ff12824cebb9f45bfd6` and the offline context SHA-256 is `f5484ef231c9bff6179042011c98b68deedf1b8478daa9d36adca5dfecb663e4`. The dependency lock and schema resources match the prior release. Demo A kept its workspace and reached internal readiness HTTP 200 on `sha256:d3a7af85cdd579ced233a5b7dd4493b25d77ced6099ccec541a79c19bae47d8a`. Verified off-host recovery point `c7eeb382-a78a-4aae-b06a-1cb2d087e3fc` before activation. The previous container is retained as `epm-op-demo-a-pre-settings-1796189717`.

Settings and Session now share the same authorization read. If a retained observation expires, the read obtains fresh signed evidence through the identity channel and rechecks local authority. Genuine provider failures still produce HTTP 503. The write authorization path is unchanged.

The local Property test now checks the current occupancy tab link, Documents routing, and the Documents availability notice. The local Owners test uses the labeled `Search owners` field and verifies result filtering, clearing, and the retained current-ownership scope.

## Local validation

All 10 local navigation tests passed, including both repaired checks. The 35 focused Python Settings, identity, business composition and recovery tests passed. The Settings regression covers a genuine identity outage returning 503 and a Settings-first read recovering from the expired observation before the Session endpoint is called. Ruff, ESLint, Prettier, TypeScript and the Operator build passed.

## Live smoke checks

**All five passed** in one serial run (44.9 seconds).

| Check | Result |
| --- | --- |
| SMOKE-01: Hosted boundary, session, settings and SPA fallback | Pass |
| SMOKE-02: Home dashboard, search and multi-source overview read parity | Pass |
| SMOKE-03: Tenant draft recovery lease, CRUD, draft lease create/void and cleanup | Pass |
| SMOKE-04: Financial ledger, reporting parity and logical storage accounting | Pass |
| SMOKE-05: Maintenance issue, appointment scheduling, Home calendar and finish flow | Pass |

## Full live UI suite

**60 passed, 0 failed, 0 skipped** on the deployed release.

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

## Direct live Settings verification and cleanup

The direct probe waited until the recorded signed observation had expired and then sent Settings as its first request. Settings returned HTTP 200 with usage and backup protection both ready. The subsequent Session response returned HTTP 200 for the same session ID and showed a later verified deadline. The recovery endpoint returned HTTP 200 with zero unfinished forms. The smoke fixtures remained in their intended lifecycle history. The dedicated Chrome window was closed and its temporary Playwright state was removed.

## Remaining issues

The Property Documents route currently displays the scheduled-workflow availability notice on the base workspace. The navigation regression verifies that documented behavior. The separate [manual interaction checklist](live-interaction-test-results-2026-12-01-fresh.md#interactive-plan-matrix) remains partially exercised, and stock provisioning seed parity is still open.
