# Demo A Home session and Maintenance pagination verification

**Date** December 2, 2026 (Pacific)  
**Target** https://demo-a.epmdemo.xyz/  
[Previous release](live-interaction-test-results-2026-12-02-task-conflict.md) · [Checklist](interaction-test-plan.md) · [Remediation](../active/DEMO_A_FRESH_RELEASE_REMEDIATION_2026-12-01.md#home-session-and-maintenance-pagination-checkpoint)

## Release and qualification

Demo A reached readiness on `pilot0-20261202-6569d8dd-home-session` (`sha256:8585cb80bc28b62da11405f2df804a467789398a48256635d4950d6acd82d5b9`) after verification of off-host point `dbf60791-c320-45a5-bcc1-dc2802cfc822`.
The release archive SHA-256 was `e8078a6b9ab8a515a292533671f6d935efb65ecdae96808fcee4665217870999`. The staged image completed two isolated seed runs with 219 journal entries and two evidence files per run. The current Demo A dataset and existing records were retained.

Ruff, frontend lint, formatting, type checking, contract generation and the production build passed on the release snapshot. All seven hosted-session browser regressions passed, including a successful protected read during delayed background verification. The Maintenance suite passed 31 of 32. Its quote-and-assignment HTTP 409 also reproduced on the unchanged baseline.

## Live smoke checks

**5 passed, 0 failed, 0 skipped.**

| ID | Case | Result |
| --- | --- | --- |
| SMOKE-01 | Hosted boundary, session, settings and SPA fallback | Passed |
| SMOKE-02 | Home dashboard, search and multi-source overview read parity | Passed |
| SMOKE-03 | Tenant draft recovery lease, CRUD, draft lease create/void and cleanup | Passed |
| SMOKE-04 | Financial ledger, reporting parity and logical storage accounting | Passed |
| SMOKE-05 | Maintenance issue, appointment scheduling, Home calendar and finish flow | Passed |

## Full live UI suite

**57 passed, 3 failed, 0 skipped.**

| ID | Case | Result |
| --- | --- | --- |
| 1 | home page shows the day heading, work queue tabs and actions | Passed |
| 2 | day heading summarizes items needing action | Passed |
| 3 | work queue tabs switch panels | Passed |
| 4 | filters button discloses the home filter form | Passed |
| 5 | side collections link to full collection views | Passed |
| 6 | inventory summary links vacant and unknown occupancy | Passed |
| 7 | recorded money shows metrics and the money period | Passed |
| 8 | leasing directory lists the seeded signed leases | Passed |
| 9 | lease status filter narrows the directory | Passed |
| 10 | maple house lease shows terms and participants | Passed |
| 11 | office lease cards read commercial | Passed |
| 12 | lease detail links to its money records | Passed |
| 13 | back to leasing returns to the directory | Passed |
| 14 | create lease draft opens the lease workflow | Passed |
| 15 | birch townhome lease detail shows its late-fee policy and paid assessment | Passed |
| 16 | maintenance directory lists the seeded active demo issues | Passed |
| 17 | issue cards show status, priority, category and property | Failed |
| 18 | category and priority filters narrow the issue list | Passed |
| 19 | status filter shows the empty state when nothing matches | Passed |
| 20 | opening an issue shows its quotes and returns to maintenance | Passed |
| 21 | owner concerns tab lists seeded concerns and filters to an empty state | Passed |
| 22 | report issue opens the maintenance create workflow | Passed |
| 23 | money workspace shows its views and rent filters | Failed |
| 24 | rent tab lists the seeded expectations | Passed |
| 25 | payment status filter separates paid, partial, and unpaid rent | Passed |
| 26 | birch townhome shows its rent expectations including unpaid current month | Passed |
| 27 | willow house prepayment is a paid future expectation | Timedout |
| 28 | expenses tab lists the seeded paid expenses | Passed |
| 29 | deposits tab lists the funded security deposits | Passed |
| 30 | scheduled checks tab lists seeded checks across lifecycle states | Passed |
| 31 | owner reports tab lists pending, verified, and rejected reports | Passed |
| 32 | late fees tab lists paid and unpaid assessments and filters by payment status | Passed |
| 33 | reporting tab shows late fees received from seeded payments | Passed |
| 34 | owners directory lists the seeded client owners | Passed |
| 35 | owner search filters by name | Passed |
| 36 | owner cards show related property counts and bounded previews | Passed |
| 37 | archived filter shows the empty directory state | Passed |
| 38 | ownership status filter keeps current owners in All | Passed |
| 39 | opening an owner and returning to the directory | Passed |
| 40 | properties directory lists the seeded demo portfolio | Passed |
| 41 | property search filters by name and address | Passed |
| 42 | portfolio status counts link to matching property filters | Passed |
| 43 | review status filter isolates the property needing status review | Passed |
| 44 | property cards disclose ownership shares and rental units | Passed |
| 45 | archived filter excludes seeded active properties and shows empty searches | Passed |
| 46 | opening a property and returning to the directory | Passed |
| 47 | create property opens the portfolio create workflow | Passed |
| 48 | providers directory lists the seeded demo providers | Passed |
| 49 | provider search filters by name | Passed |
| 50 | category filter shows the plumbing providers | Passed |
| 51 | provider cards show categories, services, areas and preference | Passed |
| 52 | empty search shows the no-providers state | Passed |
| 53 | opening a provider and returning to the directory | Passed |
| 54 | provider categories link opens the catalog | Passed |
| 55 | tenant directory shows search controls and validates short searches | Passed |
| 56 | tenant search finds a demo tenant by name | Passed |
| 57 | tenant search matches every demo tenant | Passed |
| 58 | tenant directory lists the full demo roster by default | Passed |
| 59 | opening a tenant and returning to the directory | Passed |
| 60 | tenant search shows the empty state for unknown names | Passed |

- 17. issue cards show status, priority, category and property. Error: expect(locator).toHaveText(expected) failed Locator: locator('a.maintenance-issue-card').filter({ has: getByRole('heading', { name: 'Seasonal furnace service scheduled', exact: true }) }).locator('.maintenance-issue-status') Expected: "Open" Timeout: 5000ms Error: element(s) not found Call log: - Expect "toHaveText" locator('a.maintenance-issue-card').filter({ has: getByRole('heading', { name: 'Seasonal furnace service scheduled', exact: true }) }).locator('.maintenance-issue-status') with timeout 5000ms - waiting for locator('a.maintenance-issue-card').filter({ has: getByRole('heading', { name: 'Seasonal furnace service scheduled', ex
- 23. money workspace shows its views and rent filters. Error: expect(locator).toBeVisible() failed Locator: getByRole('region', { name: 'Money workspace', exact: true }).getByText('Recorded payments, paid expenses and held deposits are separate records. Scheduled checks and pending owner reports are not received income.', { exact: true }) Expected: visible Timeout: 5000ms Error: element(s) not found Call log: - Expect "toBeVisible" getByRole('region', { name: 'Money workspace', exact: true }).getByText('Recorded payments, paid expenses and held deposits are separate records. Scheduled checks and pending owner reports are not received income.', { exact: true }) with timeout 5000ms - waiting for ge
- 27. willow house prepayment is a paid future expectation. Test timeout of 30000ms exceeded.

The first run exercised the full suite. Three assertions referenced the all-status Maintenance first page or the former Money navigation and introduction.

### Full UI rerun

**59 passed, 1 failed, 0 skipped.**

| ID | Case | Result |
| --- | --- | --- |
| 1 | home page shows the day heading, work queue tabs and actions | Passed |
| 2 | day heading summarizes items needing action | Passed |
| 3 | work queue tabs switch panels | Passed |
| 4 | filters button discloses the home filter form | Passed |
| 5 | side collections link to full collection views | Failed |
| 6 | inventory summary links vacant and unknown occupancy | Passed |
| 7 | recorded money shows metrics and the money period | Passed |
| 8 | leasing directory lists the seeded signed leases | Passed |
| 9 | lease status filter narrows the directory | Passed |
| 10 | maple house lease shows terms and participants | Passed |
| 11 | office lease cards read commercial | Passed |
| 12 | lease detail links to its money records | Passed |
| 13 | back to leasing returns to the directory | Passed |
| 14 | create lease draft opens the lease workflow | Passed |
| 15 | birch townhome lease detail shows its late-fee policy and paid assessment | Passed |
| 16 | maintenance directory lists the seeded active demo issues | Passed |
| 17 | issue cards show status, priority, category and property | Passed |
| 18 | category and priority filters narrow the issue list | Passed |
| 19 | status filter shows the empty state when nothing matches | Passed |
| 20 | opening an issue shows its quotes and returns to maintenance | Passed |
| 21 | owner concerns tab lists seeded concerns and filters to an empty state | Passed |
| 22 | report issue opens the maintenance create workflow | Passed |
| 23 | money workspace shows its views and rent filters | Passed |
| 24 | rent tab lists the seeded expectations | Passed |
| 25 | payment status filter separates paid, partial, and unpaid rent | Passed |
| 26 | birch townhome shows its rent expectations including unpaid current month | Passed |
| 27 | willow house prepayment is a paid future expectation | Passed |
| 28 | expenses tab lists the seeded paid expenses | Passed |
| 29 | deposits tab lists the funded security deposits | Passed |
| 30 | scheduled checks tab lists seeded checks across lifecycle states | Passed |
| 31 | owner reports tab lists pending, verified, and rejected reports | Passed |
| 32 | late fees tab lists paid and unpaid assessments and filters by payment status | Passed |
| 33 | reporting tab shows late fees received from seeded payments | Passed |
| 34 | owners directory lists the seeded client owners | Passed |
| 35 | owner search filters by name | Passed |
| 36 | owner cards show related property counts and bounded previews | Passed |
| 37 | archived filter shows the empty directory state | Passed |
| 38 | ownership status filter keeps current owners in All | Passed |
| 39 | opening an owner and returning to the directory | Passed |
| 40 | properties directory lists the seeded demo portfolio | Passed |
| 41 | property search filters by name and address | Passed |
| 42 | portfolio status counts link to matching property filters | Passed |
| 43 | review status filter isolates the property needing status review | Passed |
| 44 | property cards disclose ownership shares and rental units | Passed |
| 45 | archived filter excludes seeded active properties and shows empty searches | Passed |
| 46 | opening a property and returning to the directory | Passed |
| 47 | create property opens the portfolio create workflow | Passed |
| 48 | providers directory lists the seeded demo providers | Passed |
| 49 | provider search filters by name | Passed |
| 50 | category filter shows the plumbing providers | Passed |
| 51 | provider cards show categories, services, areas and preference | Passed |
| 52 | empty search shows the no-providers state | Passed |
| 53 | opening a provider and returning to the directory | Passed |
| 54 | provider categories link opens the catalog | Passed |
| 55 | tenant directory shows search controls and validates short searches | Passed |
| 56 | tenant search finds a demo tenant by name | Passed |
| 57 | tenant search matches every demo tenant | Passed |
| 58 | tenant directory lists the full demo roster by default | Passed |
| 59 | opening a tenant and returning to the directory | Passed |
| 60 | tenant search shows the empty state for unknown names | Passed |

- 5. side collections link to full collection views. Error: expect(locator).toBeVisible() failed Locator: getByRole('link', { name: /View all Calendar and appointments/ }) Expected: visible Timeout: 5000ms Error: element(s) not found Call log: - Expect "toBeVisible" getByRole('link', { name: /View all Calendar and appointments/ }) with timeout 5000ms - waiting for getByRole('link', { name: /View all Calendar and appointments/ })

The first rerun caught a delayed Home full read. The session and attention reads returned HTTP 200 and the mounted workspace showed loading. The full read had no completed response at the 5-second check. The final run used the same 15-second readiness limit as the existing Inventory test.

### Full UI run during early manual verification

**55 passed, 5 failed, 0 skipped.**

| ID | Case | Result |
| --- | --- | --- |
| 1 | home page shows the day heading, work queue tabs and actions | Passed |
| 2 | day heading summarizes items needing action | Passed |
| 3 | work queue tabs switch panels | Passed |
| 4 | filters button discloses the home filter form | Passed |
| 5 | side collections link to full collection views | Passed |
| 6 | inventory summary links vacant and unknown occupancy | Passed |
| 7 | recorded money shows metrics and the money period | Passed |
| 8 | leasing directory lists the seeded signed leases | Passed |
| 9 | lease status filter narrows the directory | Passed |
| 10 | maple house lease shows terms and participants | Passed |
| 11 | office lease cards read commercial | Passed |
| 12 | lease detail links to its money records | Passed |
| 13 | back to leasing returns to the directory | Passed |
| 14 | create lease draft opens the lease workflow | Passed |
| 15 | birch townhome lease detail shows its late-fee policy and paid assessment | Passed |
| 16 | maintenance directory lists the seeded active demo issues | Passed |
| 17 | issue cards show status, priority, category and property | Passed |
| 18 | category and priority filters narrow the issue list | Passed |
| 19 | status filter shows the empty state when nothing matches | Passed |
| 20 | opening an issue shows its quotes and returns to maintenance | Passed |
| 21 | owner concerns tab lists seeded concerns and filters to an empty state | Passed |
| 22 | report issue opens the maintenance create workflow | Passed |
| 23 | money workspace shows its views and rent filters | Passed |
| 24 | rent tab lists the seeded expectations | Failed |
| 25 | payment status filter separates paid, partial, and unpaid rent | Failed |
| 26 | birch townhome shows its rent expectations including unpaid current month | Passed |
| 27 | willow house prepayment is a paid future expectation | Passed |
| 28 | expenses tab lists the seeded paid expenses | Passed |
| 29 | deposits tab lists the funded security deposits | Passed |
| 30 | scheduled checks tab lists seeded checks across lifecycle states | Passed |
| 31 | owner reports tab lists pending, verified, and rejected reports | Passed |
| 32 | late fees tab lists paid and unpaid assessments and filters by payment status | Passed |
| 33 | reporting tab shows late fees received from seeded payments | Passed |
| 34 | owners directory lists the seeded client owners | Passed |
| 35 | owner search filters by name | Passed |
| 36 | owner cards show related property counts and bounded previews | Passed |
| 37 | archived filter shows the empty directory state | Passed |
| 38 | ownership status filter keeps current owners in All | Passed |
| 39 | opening an owner and returning to the directory | Passed |
| 40 | properties directory lists the seeded demo portfolio | Failed |
| 41 | property search filters by name and address | Failed |
| 42 | portfolio status counts link to matching property filters | Passed |
| 43 | review status filter isolates the property needing status review | Timedout |
| 44 | property cards disclose ownership shares and rental units | Passed |
| 45 | archived filter excludes seeded active properties and shows empty searches | Passed |
| 46 | opening a property and returning to the directory | Passed |
| 47 | create property opens the portfolio create workflow | Passed |
| 48 | providers directory lists the seeded demo providers | Passed |
| 49 | provider search filters by name | Passed |
| 50 | category filter shows the plumbing providers | Passed |
| 51 | provider cards show categories, services, areas and preference | Passed |
| 52 | empty search shows the no-providers state | Passed |
| 53 | opening a provider and returning to the directory | Passed |
| 54 | provider categories link opens the catalog | Passed |
| 55 | tenant directory shows search controls and validates short searches | Passed |
| 56 | tenant search finds a demo tenant by name | Passed |
| 57 | tenant search matches every demo tenant | Passed |
| 58 | tenant directory lists the full demo roster by default | Passed |
| 59 | opening a tenant and returning to the directory | Passed |
| 60 | tenant search shows the empty state for unknown names | Passed |

- 24. rent tab lists the seeded expectations. Error: expect(locator).toHaveCount(expected) failed Locator: getByRole('region', { name: 'Rent records', exact: true }).getByRole('article') Expected: 23 Received: 24 Timeout: 5000ms Call log: - Expect "toHaveCount" getByRole('region', { name: 'Rent records', exact: true }).getByRole('article') with timeout 5000ms - waiting for getByRole('region', { name: 'Rent records', exact: true }).getByRole('article') 5 × locator resolved to 0 elements - unexpected value "0" 9 × locator resolved to 24 elements - unexpected value "24"
- 25. payment status filter separates paid, partial, and unpaid rent. Error: expect(locator).toHaveCount(expected) failed Locator: getByRole('region', { name: 'Rent records', exact: true }).getByRole('article') Expected: 12 Received: 13 Timeout: 5000ms Call log: - Expect "toHaveCount" getByRole('region', { name: 'Rent records', exact: true }).getByRole('article') with timeout 5000ms - waiting for getByRole('region', { name: 'Rent records', exact: true }).getByRole('article') 4 × locator resolved to 0 elements - unexpected value "0" 10 × locator resolved to 13 elements - unexpected value "13"
- 40. properties directory lists the seeded demo portfolio. Error: expect(locator).toBeVisible() failed Locator: getByRole('region', { name: 'Property setup', exact: true }).getByRole('region', { name: 'Portfolio occupancy and availability', exact: true }).getByText('14 active properties · 15 active rental units.', { exact: true }) Expected: visible Timeout: 5000ms Error: element(s) not found Call log: - Expect "toBeVisible" getByRole('region', { name: 'Property setup', exact: true }).getByRole('region', { name: 'Portfolio occupancy and availability', exact: true }).getByText('14 active properties · 15 active rental units.', { exact: true }) with timeout 5000ms - waiting for getByRole('region', { name
- 41. property search filters by name and address. Error: expect(locator).toBeVisible() failed Locator: getByText('1 matching property', { exact: true }) Expected: visible Timeout: 5000ms Error: element(s) not found Call log: - Expect "toBeVisible" getByText('1 matching property', { exact: true }) with timeout 5000ms - waiting for getByText('1 matching property', { exact: true })
- 43. review status filter isolates the property needing status review. Test timeout of 30000ms exceeded.

The waiting manual runner started after the first rerun. This overlapped the Money suite with a clearly labeled rent fixture and changed the expected active counts.

### Full UI run after manual testing

**59 passed, 1 failed, 0 skipped.**

| ID | Case | Result |
| --- | --- | --- |
| 1 | home page shows the day heading, work queue tabs and actions | Passed |
| 2 | day heading summarizes items needing action | Passed |
| 3 | work queue tabs switch panels | Passed |
| 4 | filters button discloses the home filter form | Passed |
| 5 | side collections link to full collection views | Passed |
| 6 | inventory summary links vacant and unknown occupancy | Passed |
| 7 | recorded money shows metrics and the money period | Passed |
| 8 | leasing directory lists the seeded signed leases | Passed |
| 9 | lease status filter narrows the directory | Failed |
| 10 | maple house lease shows terms and participants | Passed |
| 11 | office lease cards read commercial | Passed |
| 12 | lease detail links to its money records | Passed |
| 13 | back to leasing returns to the directory | Passed |
| 14 | create lease draft opens the lease workflow | Passed |
| 15 | birch townhome lease detail shows its late-fee policy and paid assessment | Passed |
| 16 | maintenance directory lists the seeded active demo issues | Passed |
| 17 | issue cards show status, priority, category and property | Passed |
| 18 | category and priority filters narrow the issue list | Passed |
| 19 | status filter shows the empty state when nothing matches | Passed |
| 20 | opening an issue shows its quotes and returns to maintenance | Passed |
| 21 | owner concerns tab lists seeded concerns and filters to an empty state | Passed |
| 22 | report issue opens the maintenance create workflow | Passed |
| 23 | money workspace shows its views and rent filters | Passed |
| 24 | rent tab lists the seeded expectations | Passed |
| 25 | payment status filter separates paid, partial, and unpaid rent | Passed |
| 26 | birch townhome shows its rent expectations including unpaid current month | Passed |
| 27 | willow house prepayment is a paid future expectation | Passed |
| 28 | expenses tab lists the seeded paid expenses | Passed |
| 29 | deposits tab lists the funded security deposits | Passed |
| 30 | scheduled checks tab lists seeded checks across lifecycle states | Passed |
| 31 | owner reports tab lists pending, verified, and rejected reports | Passed |
| 32 | late fees tab lists paid and unpaid assessments and filters by payment status | Passed |
| 33 | reporting tab shows late fees received from seeded payments | Passed |
| 34 | owners directory lists the seeded client owners | Passed |
| 35 | owner search filters by name | Passed |
| 36 | owner cards show related property counts and bounded previews | Passed |
| 37 | archived filter shows the empty directory state | Passed |
| 38 | ownership status filter keeps current owners in All | Passed |
| 39 | opening an owner and returning to the directory | Passed |
| 40 | properties directory lists the seeded demo portfolio | Passed |
| 41 | property search filters by name and address | Passed |
| 42 | portfolio status counts link to matching property filters | Passed |
| 43 | review status filter isolates the property needing status review | Passed |
| 44 | property cards disclose ownership shares and rental units | Passed |
| 45 | archived filter excludes seeded active properties and shows empty searches | Passed |
| 46 | opening a property and returning to the directory | Passed |
| 47 | create property opens the portfolio create workflow | Passed |
| 48 | providers directory lists the seeded demo providers | Passed |
| 49 | provider search filters by name | Passed |
| 50 | category filter shows the plumbing providers | Passed |
| 51 | provider cards show categories, services, areas and preference | Passed |
| 52 | empty search shows the no-providers state | Passed |
| 53 | opening a provider and returning to the directory | Passed |
| 54 | provider categories link opens the catalog | Passed |
| 55 | tenant directory shows search controls and validates short searches | Passed |
| 56 | tenant search finds a demo tenant by name | Passed |
| 57 | tenant search matches every demo tenant | Passed |
| 58 | tenant directory lists the full demo roster by default | Passed |
| 59 | opening a tenant and returning to the directory | Passed |
| 60 | tenant search shows the empty state for unknown names | Passed |

- 9. lease status filter narrows the directory. Error: expect(locator).toBeVisible() failed Locator: getByText('0 matching leases', { exact: true }) Expected: visible Timeout: 5000ms Error: element(s) not found Call log: - Expect "toBeVisible" getByText('0 matching leases', { exact: true }) with timeout 5000ms - waiting for getByText('0 matching leases', { exact: true })

Leasing detected one draft from the historical-occupancy test setup. The exact draft was voided after verifying its label and archived property. The test runner now checks owner reports within the three seeded properties, so retained synthetic review history cannot change the expected seed counts.

### Final full UI run

**60 passed, 0 failed, 0 skipped.**

| ID | Case | Result |
| --- | --- | --- |
| 1 | home page shows the day heading, work queue tabs and actions | Passed |
| 2 | day heading summarizes items needing action | Passed |
| 3 | work queue tabs switch panels | Passed |
| 4 | filters button discloses the home filter form | Passed |
| 5 | side collections link to full collection views | Passed |
| 6 | inventory summary links vacant and unknown occupancy | Passed |
| 7 | recorded money shows metrics and the money period | Passed |
| 8 | leasing directory lists the seeded signed leases | Passed |
| 9 | lease status filter narrows the directory | Passed |
| 10 | maple house lease shows terms and participants | Passed |
| 11 | office lease cards read commercial | Passed |
| 12 | lease detail links to its money records | Passed |
| 13 | back to leasing returns to the directory | Passed |
| 14 | create lease draft opens the lease workflow | Passed |
| 15 | birch townhome lease detail shows its late-fee policy and paid assessment | Passed |
| 16 | maintenance directory lists the seeded active demo issues | Passed |
| 17 | issue cards show status, priority, category and property | Passed |
| 18 | category and priority filters narrow the issue list | Passed |
| 19 | status filter shows the empty state when nothing matches | Passed |
| 20 | opening an issue shows its quotes and returns to maintenance | Passed |
| 21 | owner concerns tab lists seeded concerns and filters to an empty state | Passed |
| 22 | report issue opens the maintenance create workflow | Passed |
| 23 | money workspace shows its views and rent filters | Passed |
| 24 | rent tab lists the seeded expectations | Passed |
| 25 | payment status filter separates paid, partial, and unpaid rent | Passed |
| 26 | birch townhome shows its rent expectations including unpaid current month | Passed |
| 27 | willow house prepayment is a paid future expectation | Passed |
| 28 | expenses tab lists the seeded paid expenses | Passed |
| 29 | deposits tab lists the funded security deposits | Passed |
| 30 | scheduled checks tab lists seeded checks across lifecycle states | Passed |
| 31 | owner reports tab lists pending, verified, and rejected reports | Passed |
| 32 | late fees tab lists paid and unpaid assessments and filters by payment status | Passed |
| 33 | reporting tab shows late fees received from seeded payments | Passed |
| 34 | owners directory lists the seeded client owners | Passed |
| 35 | owner search filters by name | Passed |
| 36 | owner cards show related property counts and bounded previews | Passed |
| 37 | archived filter shows the empty directory state | Passed |
| 38 | ownership status filter keeps current owners in All | Passed |
| 39 | opening an owner and returning to the directory | Passed |
| 40 | properties directory lists the seeded demo portfolio | Passed |
| 41 | property search filters by name and address | Passed |
| 42 | portfolio status counts link to matching property filters | Passed |
| 43 | review status filter isolates the property needing status review | Passed |
| 44 | property cards disclose ownership shares and rental units | Passed |
| 45 | archived filter excludes seeded active properties and shows empty searches | Passed |
| 46 | opening a property and returning to the directory | Passed |
| 47 | create property opens the portfolio create workflow | Passed |
| 48 | providers directory lists the seeded demo providers | Passed |
| 49 | provider search filters by name | Passed |
| 50 | category filter shows the plumbing providers | Passed |
| 51 | provider cards show categories, services, areas and preference | Passed |
| 52 | empty search shows the no-providers state | Passed |
| 53 | opening a provider and returning to the directory | Passed |
| 54 | provider categories link opens the catalog | Passed |
| 55 | tenant directory shows search controls and validates short searches | Passed |
| 56 | tenant search finds a demo tenant by name | Passed |
| 57 | tenant search matches every demo tenant | Passed |
| 58 | tenant directory lists the full demo roster by default | Passed |
| 59 | opening a tenant and returning to the directory | Passed |
| 60 | tenant search shows the empty state for unknown names | Passed |

## Targeted verification

| Case | Result | Evidence |
| --- | --- | --- |
| HOME-SESSION | Pass | Both named Home collection links opened and Back returned to Home. The full Home read and the session returned HTTP 200 without a visible sign-in interruption. |
| MAINTENANCE-PAGES | Pass | The active-only Maintenance browser request sent both statuses and returned 9 matching issues. A two-row API cursor returned a second page with no duplicates or terminal statuses. |

### Intermittent Home full-read latency

1. In a fresh signed-in browser context, open `/home` and wait for the Calendar and appointments collection link.

**Expected result** The workspace stays signed in, and the appointment and information-review links appear within five seconds.

**Actual result** On one run, `GET /api/hosted/session` returned HTTP 200 in 229 ms and `GET /api/operator/home/attention` returned HTTP 200 in 2.57 seconds. `GET /api/operator/home` had no completed response by the five-second assertion. The browser showed the loading state and recorded no sign-in interruption. Another run completed the link checks within the 15-second limit. Read-only.

## Manual checklist matrix

Closed **7 of the 15** previously open manual cases. **8 remain open.**

| ID | Case | Result | Evidence |
| --- | --- | --- | --- |
| G-01 | Landing & Redirect | Pass | Carried from the prior report. **Dec 1.** Root redirected to the canonical Home filters and showed hosted connection. |
| G-02 | Keyboard Shortcut & Search | Pass | Carried from the prior report. **Dec 1.** Both shortcuts and complete search flow worked. |
| G-03 | Unfinished Forms / Draft Recovery | Pass | Carried from the prior report. **Dec 1.** The labeled draft survived resume and was explicitly discarded. |
| G-04 | Theme Persistence | Pass | Carried from the prior report. **Dec 1.** The persisted appearance survived reload. Original preferences are restored after S-02. |
| G-05 | Responsive Narrow Nav & Overflow | Pass | Carried from the prior report. **Dec 1.** Drawer opened, navigated, closed, and fit at both widths. Desktop More was tested in S-02. |
| G-06 | Invalid Route Fallback | Pass | Carried from the prior report. **Dec 1.** Both intentional 404s returned to Home. |
| H-01 | Filters & URL Sync | Pass | Carried from the prior report. **Dec 1.** Maple House scope, both horizon changes, changed reporting end date and canonical defaults verified through browser URL. |
| H-02 | Manual Refresh | Pass | Carried from the prior report. **Dec 2.** Both Home reads returned HTTP 200. The button stayed focused, blocked reactivation while in flight, then re-enabled. Selected tab, 90-day horizon and dates survived. |
| H-03 | Work Queue Sub-tabs & Record Links | Pass | Keyboard Enter opened exact issue, payment, and upcoming records. Returning restored the active queue and original 90-day horizon. |
| H-04 | Full Collection Drill-downs | Pass | Carried from the prior report. **Dec 2.** Early Needs action opened a fresh 30-day collection without a stale cursor. Later all five collection links preserved the 30- and 90-day scopes and November dates. Back restored the scoped Home URL. |
| H-05 | Recorded Money & Inventory Links | Pass | Carried from the prior report. **Dec 1.** Reporting scope and vacancy filter verified. |
| P-01 | Portfolio Filters & Quick Links | Pass | Search, the five filter dimensions, four portfolio quick links, and the 14-property reset passed. Keyboard focus revealed About availability help explaining the difference from occupancy. |
| P-02 | Create Property (Validation + Happy Path) | Pass | Carried from the prior report. **Dec 1.** Required fields kept the form open; the synthetic property was created and opened. Cleanup archives it. |
| P-03 | Property Detail Sub-tabs (all 8) | Pass | Carried from the prior report. **Dec 1.** Initial browser verified all eight tabs on both seeded and synthetic properties, including Documents. This run confirmed Rent opens with the selected property and date range. The live automated suite also verified navigation back to the property directory. |
| P-04 | Units / Spaces CRUD | Pass | The suite added through Property setup was renamed, archived and restored. The property read and Suite card retained the same rental identity and active status. |
| P-05 | Property Setup Edit, Ownership & Archive/Restore | Pass | Carried from the prior report. Expense-seed release. Property name, secondary address and notes persisted. The browser changed synthetic ownership from 60/40 to 50/50, archived the property, and verified it appears only in Archived. |
| P-06 | Information Review / Coverage Flow | Pass | Carried from the prior report. Expense-seed release. From the synthetic property overview, opened Maintenance information review, saved a review note, and returned to the same property. |
| O-01 | Directory Filters & Links | Pass | Carried from the prior report. **Dec 1.** Search, all three filters, clear and concerns navigation verified. |
| O-02 | Owner Detail Sub-tabs (all 7) | Pass | Expanded an archived synthetic property’s former relationship and verified a separate retained prior period. The former link opened property history. All seven tabs, current-property activity scope, and the owner/date Money handoff passed. |
| O-03 | Owner Edit & Contact/Identity Lifecycle | Pass | Carried from the prior report. Expense-seed release. A labeled owner attached to a synthetic property appeared in Owners. Browser contact add and edit persisted and were visible after return to Details. |
| T-01 | Default Roster and Search | Pass | Carried from the prior report. **Dec 1.** Default roster, short-query validation, match, include-archived control and reset passed. |
| T-02 | Create Tenant (Validation + Happy Path) | Pass | Carried from the prior report. Expense-seed release. Blank form did not create a record. Browser created a labeled tenant with an email and preference, and the detail and API showed both after reload. |
| T-03 | Edit Tenant, Contact Methods & Official ID | Pass | Carried from the prior report. Expense-seed release. Updated the contact preference and added a synthetic driver’s-license suffix in the browser. Only the masked suffix was displayed after reload. |
| T-04 | Archive & Restore Tenant | Pass | Carried from the prior report. **Dec 1.** Archived-only search visibility, restore and final archive verified. |
| L-01 | Lease List, Filter & Pagination | Pass | Exercised all six statuses, opened a signed lease, and verified Next and First with an actual second API page. |
| L-02 | Create, Edit & Lifecycle Transitions on Lease Draft | Pass | Carried from the prior report. Expense-seed release. Browser rejected an inverted date range, then created a draft linking the synthetic property and tenant. The draft edit persisted on reload. The same browser-created and edited draft was voided from Corrections and voiding and remained in the Voided directory. |
| L-03 | Lease Documents & Inspections | Pass | Used a synthetic signed lease to upload and expose the download of its retained document, then created and opened its linked move-in inspection. |
| L-04 | Inspection Templates | Pass | Carried from the prior report. **Dec 2.** Browser template create, persisted edit and archive passed. The archived template was absent from the active list and Back returned to Leasing. |
| M-01 | `Rent` (`/money?tab=rent`) | Pass | Carried from the prior report. **Dec 1.** Record status including Voided, all six timeliness values, dates and detail payment actions were exercised. The checklist allows inspecting payment actions when using the existing seed. The full UI suite verified paid, partial and unpaid filters and Birch's current rent. |
| M-02 | `Received rent` (`/money?tab=receipts`) | Checklist mismatch | Browser voided the synthetic receipt and recorded a replacement tied to the original. The Voided filter preserved history. The current receipt detail exposes no in-place edit action. |
| M-03 | `Expenses` (`/money?tab=expenses`) | Pass | The expense filters accepted named records, evidence and dates. The browser validated, created, attached evidence to, refunded and voided the uniquely labeled expense. The voided list preserved the exact record. |
| M-04 | `Deposits` (`/money?tab=deposits`) | Follow-up needed | Exercised settlement, deadline and balance filters. The expected lease-term control did not appear in the account creation attempt. |
| M-05 | `Scheduled checks` (`/money?tab=checks`) | Pass | All check-status and eligibility values, the named payer, rental, and its exact rent period worked. A browser-created scheduled check was voided and retained. |
| M-06 | `Owner reports` (`/money?tab=reports`) | Checklist mismatch | Report status and both received dates changed the browser query. The checklist evidence and receipt filters are absent even though the API supports them. |
| M-07 | `Expense categories` (`/money?tab=categories`) | Pass | Carried from the prior report. **Dec 2.** Created, edited and archived a synthetic category in the browser. The detail retains archive history and exposes Restore. |
| M-08 | `Reporting` (`/money?tab=reporting`) | Pass | Carried from the prior report. **Dec 1.** Home and Reporting expenses matched for the explicit November range. An inverted range displayed an alert. All three property states passed in the earlier browser run. |
| MT-01 | `Issues` Filters & `More filters` | Pass | Carried from the prior report. Expense-seed release. All checklist issue filters applied, including the reported-date bounds. Clear filters restored the seeded Work directory. |
| MT-02 | Report Issue & Detail Lifecycle | Pass | Carried from the prior report. Expense-seed release. Blank issue form was blocked. Browser creation, start and resolution succeeded, and the resolved issue retained its reason after reload. |
| MT-03 | Issue Sub-workflows (Quotes, Appointments, Tasks, Evidence, Linked Expenses) | Follow-up needed | Verified a quote, a scheduled appointment, Home appointment parity and creation of the linked follow-up. Completion and the conversation link remain unverified. |
| MT-04 | `Owner concerns` (`/maintenance?tab=concerns`) | Pass | The previously browser-created concern appeared under the exact owner, property, status, priority and date selections. Tenant and type filters updated the URL. Browser dismissal persisted with history. |
| PR-01 | Filters, `More filters` & Pagination | Pass | Verified provider search, preferences, category and all five advanced controls. Next and Back to first page used the actual all-status API cursor. |
| PR-02 | Create, Edit, Preferences, References & Archive Provider | Pass | Browser blocked blank create, created a provider, saved preference, category and reference, verified archived-only directory visibility, and restored it. |
| PR-03 | Provider Categories Link & CRUD | Pass | Carried from the prior report. **Dec 2.** Created and edited a browser-only synthetic category, archived it, verified its reason in the archive history, and restored the original active count. |
| S-01 | Appearance & Home Refresh | Pass | Carried from the prior report. **Dec 1.** Appearance persistence covered by G-04. Browser refresh preference persisted and was restored. |
| S-02 | Navigation Order & Visibility | Pass | Carried from the prior report. **Dec 1.** Reorder saved and Providers was accessible in desktop More. Exact initial preferences restored in cleanup. |
| S-03 | AI Assistance (`/settings/ai`) | Blocked by plan | Carried from the prior report. **Dec 1.** HTTP 200 with the documented Free Pilot restriction. Model and draft mutations cannot run on this plan. |
| P2-OF-01 | Create Office Property & Multi-Suite CRUD | Pass | Browser created the labeled Office and two suites, then added, edited, archived, restored and classified a third suite. The occupancy tab and Owner concerns suite filter showed the correct records. |
| P2-OF-02 | Scheduled Occupancy Lifecycle | Pass | Carried from the prior report. Expense-seed release. Browser scheduled, rescheduled, replaced and cancelled a future suite occupancy. Current occupancy stayed unchanged and the scheduled panel disappeared. |
| P2-OW-01 | `Change ownership` & Share Validation | Pass | Inline owner creation rejected 60/60, then saved 50/50. The browser showed both ownership shares and preserved a deliberately unrecorded share on the owner’s related property. |
| P2-OW-02 | Primary Contact Switching & Removal | Pass | Primary removal was blocked while an alternative existed. The browser switched the primary, then removed and restored the old email. |
| P2-OW-03 | Shared Identity Multi-Role Reuse (`/parties`) | Pass | A single owner identity gained the tenant and provider roles from the browser; all three workspaces displayed the same persisted contact and party ID. |
| P2-PR-01 | Provider Sub-records Lifecycle | Pass | Category assignments were added, archived and restored. Earlier browser tests on this release completed add, edit, archive and restore for services, areas, work history and reputation links. |
| P2-PR-02 | Provider Full Official ID Reveal & Assignment Gate | Pass | A provider without an official ID could not be assigned. The synthetic ID was masked by default and explicitly shown and hidden. The same provider was then assigned and the engagement ended. |
| P2-LS-01 | Draft Rent Terms, Participants & Official ID Gate | Pass | Draft rent and participant add/edit/remove persisted. Signing initially rejected a participant with no ID. A browser-recorded synthetic ID enabled signing, and the future lease was eligible for cleanup. |
| P2-LS-02 | Renewal Options | Pass | A browser-created renewal was edited and declined on the signed synthetic Lease. The choice and notes remained in history and no successor Lease was generated. |
| P2-LS-03 | Inspection Checklist, Correction & Condition Comparison | Follow-up needed | Created and opened the linked move-in inspection. Draft checklist editing stopped at the condition-state selector. Move-out completion requires another property business date or a date-controlled test workspace. |
| P2-LS-04 | `Void lease` Discovery & Execution | Pass | Carried from the prior report. Expense-seed release. Compared historical signed and Draft action menus. Browser voided the labeled draft and the Voided directory retained its record. |
| P2-MN-01 | Partial / Multi-Period Rent Allocation, Timeliness & Void Expectation | Pass | Browser rejected incomplete allocation, then recorded a partial receipt and a multi-period split. Mark missed, clear missed, and void retained the reviewed expectation history. |
| P2-MN-02 | Prepaid Check Deposit, Return & Replace | Pass | A check was scheduled, deposited and returned. Return voided the generated receipt, and replacement retained the predecessor ID. The replacement was voided for cleanup. |
| P2-MN-03 | Expense Context Edit & Expense Refunds | Pass | Category correction blocked a missing reason. With a reason, the category and notes persisted. A $4.27 refund reduced the scoped reporting total by $4.27; voiding it restored the total. |
| P2-MN-04 | Full Deposit Settlement Lifecycle | Follow-up needed | The account setup did not reach a usable settlement. Approval, refund and void remain unverified on the deployed UI. |
| P2-MN-05 | Owner Rent Report Full Lifecycle | Follow-up needed | Created and corrected a labeled owner report and attached evidence. Verification stopped at the receipt allocation controls. Cleanup rejected the report and voided the lease and rent schedule. |
| P2-MT-01 | Edit Issue & Correct Reporter | Pass | A browser edit persisted, a missing reporter correction reason was rejected without changing attribution, and the confirmed staff correction kept the property, report time, and lifecycle state. |
| P2-MT-02 | Quotes, Provider Assignment & Avoided Override | Pass | Two quotes were recorded, one was withdrawn, the other assigned and ended. Direct assignment of an Avoid provider required an explicit checkbox and exception reason and preserved the separate assignment history. |
| P2-MT-03 | Appointments, Cost Context, Linked Expense & Work Journal | Pass | Browser journal entry persisted through the Start work and Return to open transitions. Earlier checks on this release verified appointment reschedule, cost context and void, and expense-link archive without voiding the Finance expense. |
| P2-TK-01 | Tasks Quick Add, Timed Deadlines, Time Zones & DST | Follow-up needed | Verified all-day quick add, rejection and retention of the skipped DST time, the exact corrected UTC deadline and the directory filters. Full lifecycle verification remains open. |
| P2-TK-02 | Waiting Context & Home `Waiting` Tab | Pass | Carried from the prior report. Expense-seed release. Set waiting, verified it on Home, rescheduled, removed the follow-up date, and cleared waiting through the browser. Task stayed open throughout. |
| P2-TK-03 | Task Reminders | Pass | Carried from the prior report. Expense-seed release. On an unlinked synthetic task, both browser-time reminders displayed and were acknowledged and dismissed independently of Task status. |
| P2-TK-04 | Conversations Draft → Record → Correct | Pass | Browser created and edited a draft, recorded it and corrected its subject with a reason. The original was superseded and both records preserved the original occurrence time. |
| P2-TK-05 | Retained Sources (`/conversations?intake=true`) | Pass | Browser retained, imported evidence, corrected, dismissed, reopened and superseded labeled sources. The exact origin filter and Next and First with 26 matching records passed. |
| P2-FL-01 | Attach, Download & Archive Evidence | Pass | Carried from the prior report. Expense-seed release. Browser upload, metadata, exact downloaded bytes, and archive with reason were verified. The archived association and bytes remain in history. |
| P2-CF-01 | Two-Tab Stale Revision Conflict | Pass | Three tabs loaded the same revision. Both first autosave and submission from an already saved stale draft returned the specific HTTP 409 and retained input. Explicit review showed the first tab’s saved title. Confirmation then allowed the second tab to save. The Settings conflict was verified in the previous pass. |

## Cleanup

- CLEANUP-RENT-DEPTH. Pass. The labeled lease, receipts and rent expectations are voided and retained only as history.
- CLEANUP-RENT-TENANT. Pass. Labeled rent fixture tenant archived.
- CLEANUP-RENT-PROPERTY. Pass. Labeled rent fixture property archived.
- CLEANUP-RENT-FORMS. Pass. Remaining forms: 0.
- CLEANUP-PREPAID-LEASE. Pass. Scheduled checks are terminal and the future synthetic lease is voided.
- CLEANUP-PREPAID-TENANT. Pass. Labeled test tenant archived.
- CLEANUP-PREPAID-PROPERTY. Pass. Labeled test property archived.
- CLEANUP-PREPAID-RECOVERY. Pass. Remaining forms: 0.
- CLEANUP-OWNER-REPORTS. Pass. Rejected pending synthetic claims and voided all synthetic receipts, expectations and the future lease.
- CLEANUP-REPORT-TENANT. Pass. Archived the synthetic tenant.
- CLEANUP-REPORT-PROPERTY. Follow-up needed. POST /api/parties/1c5a273f-3a17-4ff6-9ae0-c134f542ca26/archive 409 party_conflict
- CLEANUP-REPORT-FORMS. Pass. Remaining forms: 1.
- CLEANUP-DEPOSIT-LEASE. Pass. Voided the labeled future lease.
- CLEANUP-DEPOSIT-TENANT. Pass. Archived the synthetic tenant.
- CLEANUP-DEPOSIT-PROPERTY. Pass. Archived the synthetic property.
- CLEANUP-DEPOSIT-FORMS. Pass. Remaining forms: 1.
- CLEANUP-LEASE-EVIDENCE. Follow-up needed. POST /api/leases/122a8bd8-a049-4098-8ddf-b5b13c132be7/void 422 request_validation
- CLEANUP-LEASE-TENANT. Pass. Archived the synthetic tenant.
- CLEANUP-LEASE-PROPERTY. Pass. Archived the synthetic property.
- CLEANUP-LEASE-FORMS. Pass. Remaining unfinished forms: 1.
- CLEANUP-MAINTENANCE-LINKED. Pass. The appointment and issue are cancelled. Test links remain as history on the labeled issue.
- CLEANUP-MAINTENANCE-LINKED-FORMS. Pass. Remaining forms: 1.
- CLEANUP-TASK-b52cdf71. Pass. The remaining labeled Task was cancelled for cleanup.
- CLEANUP-TASK-85702a11. Pass. The remaining labeled Task was cancelled for cleanup.
- CLEANUP-DEADLINE-RECOVERY. Pass. Remaining forms: 1.
- CLEANUP-RETAINED-SOURCES. Follow-up needed. Expected values to be strictly equal: 1 !== 0
- CLEANUP-OWNER-CREATE-FORM. Pass. Discarded the synthetic owner-report creation draft after verifying the exact owner and voided lease linkage.
- CLEANUP-PAGINATION-FIXTURES. Pass. Voided 0 synthetic lease drafts and archived 0 synthetic provider fixtures.
- CLEANUP-PREPAID-LEASE. Pass. Scheduled checks are terminal and the future synthetic lease is voided.
- CLEANUP-PREPAID-TENANT. Pass. Labeled test tenant archived.
- CLEANUP-PREPAID-PROPERTY. Pass. Labeled test property archived.
- CLEANUP-PREPAID-RECOVERY. Pass. Remaining forms: 0.
- CLEANUP-OWNER-REPORTS. Follow-up needed. POST /api/owner-rent-reports/c967b9d3-d85f-49a8-94a0-3aaefd922de6/reject 422 request_validation
- CLEANUP-REPORT-TENANT. Follow-up needed. POST /api/tenants/66fba168-3123-4d42-a359-254a909046fd/archive 409 tenant_conflict
- CLEANUP-REPORT-PROPERTY. Follow-up needed. POST /api/properties/6d3a5a42-cab8-429c-a4ba-de48856dbe40/archive 400 portfolio_validation
- CLEANUP-REPORT-FORMS. Pass. Remaining forms: 0.
- CLEANUP-DEPOSIT-LEASE. Pass. Voided the labeled future lease.
- CLEANUP-DEPOSIT-TENANT. Pass. Archived the synthetic tenant.
- CLEANUP-DEPOSIT-PROPERTY. Pass. Archived the synthetic property.
- CLEANUP-DEPOSIT-FORMS. Pass. Remaining forms: 0.
- CLEANUP-PREPAID-LEASE. Pass. Scheduled checks are terminal and the future synthetic lease is voided.
- CLEANUP-PREPAID-TENANT. Pass. Labeled test tenant archived.
- CLEANUP-PREPAID-PROPERTY. Pass. Labeled test property archived.
- CLEANUP-PREPAID-RECOVERY. Pass. Remaining forms: 0.
- CLEANUP-LEASE-EVIDENCE. Pass. The labeled lease is historical and its evidence remains attached to the synthetic record.
- CLEANUP-LEASE-TENANT. Pass. Archived the synthetic tenant.
- CLEANUP-LEASE-PROPERTY. Pass. Archived the synthetic property.
- CLEANUP-LEASE-FORMS. Pass. Remaining unfinished forms: 1.
- CLEANUP-OWNER-REPORT-LIFECYCLE. Pass. Rejected the pending report, voided the scoped rent expectations and future lease, and archived the synthetic property and tenant. The linked owner history remains.
- CLEANUP-MAINTENANCE-TASK. Pass. The linked synthetic task is terminal.
- CLEANUP-MAINTENANCE-LINKED. Pass. The appointment and issue are cancelled. Test links remain as history on the labeled issue.
- CLEANUP-MAINTENANCE-LINKED-FORMS. Pass. Remaining forms: 1.
- CLEANUP-DEPOSIT-LEASE. Pass. Voided the labeled future lease.
- CLEANUP-DEPOSIT-TENANT. Pass. Archived the synthetic tenant.
- CLEANUP-DEPOSIT-PROPERTY. Pass. Archived the synthetic property.
- CLEANUP-DEPOSIT-FORMS. Pass. Remaining forms: 1.
- CLEANUP-PAGINATION-FIXTURES. Pass. Voided 0 synthetic lease drafts and archived 20 synthetic provider fixtures.
- CLEANUP-TASK-bc129619. Pass. The remaining labeled Task was cancelled for cleanup.
- CLEANUP-TASK-713fba8f. Pass. The remaining labeled Task was cancelled for cleanup.
- CLEANUP-DEADLINE-RECOVERY. Pass. Remaining forms: 2.
- CLEANUP-OWNER-REPORTS. Pass. Rejected pending synthetic claims and voided all synthetic receipts, expectations and the future lease.
- CLEANUP-REPORT-TENANT. Pass. Archived the synthetic tenant.
- CLEANUP-REPORT-PROPERTY. Pass. Archived the synthetic property. The linked synthetic owner remains as historical identity because its audit relations prevent archiving.
- CLEANUP-REPORT-FORMS. Pass. Remaining forms: 1.
- CLEANUP-INSPECTION-CHECKLIST-FORM. Pass. Discarded the unfinished inspection checklist after verifying the exact report and voided synthetic lease.
- CLEANUP-BLOCKED-INSPECTION-LEASE. Pass. Voided the synthetic draft left by the historical-occupancy rejection. The Lease directory now has zero drafts.
- CLEANUP-TASK-e6aeae90. Pass. The remaining labeled Task was cancelled for cleanup.
- CLEANUP-TASK-12a20c89. Pass. The remaining labeled Task was cancelled for cleanup.
- CLEANUP-DEADLINE-RECOVERY. Pass. Remaining forms: 0.

```text
Forms 0 []
Final active property, tenant, and provider counts 14 12 20
```

## Open cases

### M-02 `Received rent` (`/money?tab=receipts`)

1. Test the date range and `Payment status`. Open a receipt card using its received-date title; on a `[UI-TEST]` receipt, test edit/replace/void lifecycle

**Expected result** The default `Recorded` view excludes voided receipts. Selecting `Voided` shows only voided receipts.

**Actual result, attempt 1** Date and receipt-state filters updated the URL and the selected receipt opened. Synthetic edit, replacement and void remain open.


**Actual result, attempt 2** Browser voided the synthetic receipt and recorded a replacement tied to the original. The Voided filter preserved history. The current receipt detail exposes no in-place edit action.


### M-04 `Deposits` (`/money?tab=deposits`)

1. Test `Settlement state`, `Recorded deadline state`, and `Unresolved deposit balance`. Open `More filters` to select a `Home, unit or suite` by name; click `Create deposit account`, create `[UI-TEST]` deposit account, open detail view, test record transaction / settlement draft / void if supported

**Expected result** Deposit account creation and balance calculations render accurately.

**Actual result, attempt 1** `/money`. expect(locator).toBeVisible() failed Locator: locator('#workspace-content').getByText('Home, unit or suite', { exact: true }) Expected: visible Timeout: 5000ms Error: element(s) not found Call log: - Expect "toBeVisible" locator('#workspace-content').getByText('Home, unit or suite', { exact: true }) with timeout 5000ms


**Actual result, attempt 2** `/money`. expect(locator).toBeVisible() failed Locator: getByLabel('Settlement state', { exact: true }) Expected: visible Timeout: 5000ms Error: element(s) not found Call log: - Expect "toBeVisible" getByLabel('Settlement state', { exact: true }) with timeout 5000ms


**Actual result, attempt 3** `/money`. locator.selectOption: Timeout 9000ms exceeded. Call log: - waiting for locator('select[name="spaceId"]') - locator resolved to <select name="spaceId" aria-busy="true">…</select> - attempting select option action 2 × waiting for element to be visible and enabled - did not find some options - retrying select option action - waiting 20ms


**Actual result, attempt 4** `/money`. locator.selectOption: Timeout 9000ms exceeded. Call log: - waiting for getByLabel('Lease term id (required)', { exact: true })


### M-06 `Owner reports` (`/money?tab=reports`)

1. Click `Record owner rent report`, test validation, create a `[UI-TEST]` owner report, filter by `Report status` and received date, test evidence and linked receipt filters under `More filters`, then verify or reject the report

**Expected result** Report appears in list and transitions status cleanly.

**Actual result, attempt 1** Report lifecycle status and dates updated the URL. Evidence and linked receipt filters are absent; synthetic create/verify/reject remains open.


**Actual result, attempt 2** `/money`. locator.selectOption: Timeout 9000ms exceeded. Call log: - waiting for getByLabel('Report status', { exact: true })


**Actual result, attempt 3** The owner report lifecycle was exercised separately. Report status and both received dates changed the browser query. The checklist evidence and receipt filters are absent even though the API supports them.


**Actual result, attempt 4** Report status and both received dates changed the browser query. The checklist evidence and receipt filters are absent even though the API supports them.


### MT-03 Issue Sub-workflows (Quotes, Appointments, Tasks, Evidence, Linked Expenses)

1. Inside `[UI-TEST] Leaky Faucet`, add a quote, schedule an appointment, create/complete a follow-up task (`/tasks`), log a conversation (`/conversations`), and verify cross-links back to Home (`Upcoming` / `Calendar and appointments`)

**Expected result** Each sub-workflow saves, updates the issue journal, and reflects on Home when scheduled.

**Actual result, attempt 1** `/home`. /api/operator/home 422 !== 200


**Actual result, attempt 2** `/tasks`. expect(locator).toBeVisible() failed Locator: locator('.saved-item, section[aria-label="Committed result"]') Expected: visible Timeout: 12000ms Error: element(s) not found Call log: - Expect "toBeVisible" locator('.saved-item, section[aria-label="Committed result"]') with timeout 12000ms


### P2-LS-03 Inspection Checklist, Correction & Condition Comparison

1. Create a move-in inspection draft, run `Edit inspection checklist`, attach evidence, finalize; run `Correct finalized inspection` and finalize the correction (confirm original is retained); create a move-out inspection and run `Review condition comparison`

**Expected result** Checklist edits, correction lineage, and condition comparison decision save cleanly without auto-creating deductions.

**Actual result, attempt 1** `/leasing`. locator.selectOption: Timeout 9000ms exceeded. Call log: - waiting for getByLabel('Condition state (required)', { exact: true })


### P2-MN-04 Full Deposit Settlement Lifecycle

1. On a `[UI-TEST-P2]` deposit account with a held receipt, run `Prepare deposit settlement` → `Add`/`Edit`/`Delete` settlement deduction, credit, and deduction source (file/inspection/expense/expectation) → `Approve deposit settlement` → `Record deposit refund` (partial, then remainder) → `Complete deposit settlement`; also test `Void deposit receipt` / `Void deposit settlement` on a second test deposit

**Expected result** Frozen approval, partial vs full refund tracking, zero-balance completion guard, and void lineage work without errors.

**Actual result, attempt 1** `/money`. No synthetic settlement was available


**Actual result, attempt 2** `/money`. No synthetic settlement was available


**Actual result, attempt 3** `/money`. No synthetic settlement was available


### P2-MN-05 Owner Rent Report Full Lifecycle

1. On an owner-managed property (`[UI-TEST-P2] Harbor Plaza`), run `Record owner rent report` → `Edit owner rent report` → `Verify owner rent report` (test adopting existing receipt vs creating receipt); create a second report and `Reject owner rent report` with explanation

**Expected result** Pending reports do not inflate received income; verified report counts the Finance receipt exactly once; rejected report retains explanation.

**Actual result, attempt 1** `/money`. locator.selectOption: Timeout 9000ms exceeded. Call log: - waiting for getByLabel('Payment method kind (required)', { exact: true })


**Actual result, attempt 2** `/money`. locator.selectOption: Timeout 9000ms exceeded. Call log: - waiting for getByLabel('Expectation id (required)', { exact: true })


**Actual result, attempt 3** `/money`. locator.fill: Timeout 9000ms exceeded. Call log: - waiting for getByRole('textbox', { name: /Amount minor\|Amount/i }).last()


### P2-TK-01 Tasks Quick Add, Timed Deadlines, Time Zones & DST

1. On `/tasks`, test Quick add (all-day) and `Optional Task details` (`Due at` timed + `Due time zone`, plus a DST-skipped local time like `2026-03-08 02:30 America/Los_Angeles`); test status/priority/due-window filters, `Start`, `Edit`, `Cancel`, `Reopen`, and `Delete task`

**Expected result** DST-skipped time is rejected without losing form input; all task lifecycle states and filters work cleanly.

**Actual result, attempt 1** `/tasks`. expect(locator).toBeVisible() failed Locator: locator('.saved-item, section[aria-label="Committed result"]') Expected: visible Timeout: 12000ms Error: element(s) not found Call log: - Expect "toBeVisible" locator('.saved-item, section[aria-label="Committed result"]') with timeout 12000ms


**Actual result, attempt 2** `/tasks`. expect(locator).toBeVisible() failed Locator: getByRole('checkbox', { name: /I confirm this/ }) Expected: visible Timeout: 8000ms Error: element(s) not found Call log: - Expect "toBeVisible" getByRole('checkbox', { name: /I confirm this/ }) with timeout 8000ms


**Actual result, attempt 3** `/tasks/12a20c89-c6eb-4036-b59d-b122077020c5`. locator.click: Timeout 9000ms exceeded. Call log: - waiting for getByRole('button', { name: 'Start task', exact: true })


## Local quote and assignment baseline failure

1. Run `MaintenanceWorkflowTests.test_quote_and_assignment_http_contract` against the release source or clean `6569d8dd`.

**Expected result** The test expects HTTP 200 from quote withdrawal immediately after assignment.

**Actual result** `POST /api/maintenance-quotes/{quote_id}/withdraw` returned HTTP 409 with `quote_assigned` on both revisions. The API requires ending or replacing the current assignment before withdrawing the quote. This local fixture left no Demo A records.

## Earlier open items

The [previous report](live-interaction-test-results-2026-12-02-task-conflict.md#earlier-investigations) tracks the Free Pilot AI restriction and earlier navigation investigations.

## Release source

The image was packaged from the committed baseline plus the Home session and Maintenance filter changes. Concurrent workspace edits to Inspections, Tasks and other views were excluded from the candidate. The later UI test adjustments changed the test runner only.
