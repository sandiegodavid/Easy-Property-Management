# Demo A Home readiness and Task deletion verification

**Date** December 2, 2026 (Pacific)  
**Target** https://demo-a.epmdemo.xyz/  
[Previous release and manual checklist](live-interaction-test-results-2026-12-02-home-latency.md) · [Remediation checkpoint](../active/DEMO_A_FRESH_RELEASE_REMEDIATION_2026-12-01.md#home-readiness-and-task-deletion-checkpoint)

## Release and qualification

Demo A reached readiness on `pilot0-20261202-598a739c-home-ready-r3` (`sha256:3d8f685a77c77f44b0eb06a4c2a67cdeb77a3b5d04f981e3ff6c2e3aa6cf4e02`) after verification of off-host recovery point `4921aa45-a196-4a50-a605-2dde4636d4a9`.
The release archive SHA-256 was `9f8c8515b63884478419fe2445bcd9e0b1cfa1f052455828b38ceaab16d522e1`. The existing Demo A workspace and seed were retained.

Frontend lint, format checking and type checking passed.

Four packaged browser checks passed for Home performance, Home links while the summary is pending, Task deletion, and recovery after a lost Task deletion response. The local measurement was 864 ms initial p95, 347 ms collection p95, 263 ms refresh p95 and 30 ms shell feedback p95.

All five pre-rollout smoke checks passed in an isolated local Operator container. The first run caught stale SMOKE-05 selectors for the appointment outcome radio, cancellation reason and lifecycle confirmation. The same container build passed after the selectors were updated.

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
| 29 | deposits tab lists the funded security deposits | Failed |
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

- 29. deposits tab lists the funded security deposits. Error: expect(locator).toHaveCount(expected) failed Locator: getByRole('region', { name: 'Deposits records', exact: true }).getByRole('heading', { name: /^USD [\d,]+\.\d{2} agreed deposit$/ }) Expected: 9 Received: 12 Timeout: 5000ms Call log: - Expect "toHaveCount" getByRole('region', { name: 'Deposits records', exact: true }).getByRole('heading', { name: /^USD [\d,]+\.\d{2} agreed deposit$/ }) with timeout 5000ms - waiting for getByRole('region', { name: 'Deposits records', exact: true }).getByRole('heading', { name: /^USD [\d,]+\.\d{2} agreed deposit$/ }) 5 × locator resolved to 0 elements - unexpected value "0" 9 × locator resolved to 12 

### UI-01 · Seeded deposit assertion

**Steps to reproduce**

1. Open [Money → Deposits](https://demo-a.epmdemo.xyz/money?tab=deposits) on Demo A after the retained manual deposit checks.
2. Run the original test that counts all agreed-deposit headings.

**Expected** The list contains all nine named seed deposits and displays the funded Maple House amount.

**Actual** The original assertion expected 9 cards and found 12. The list contained all nine seed deposits and three prior synthetic history records. The page and `GET /api/security-deposits?pageSize=24` returned HTTP 200. The test now checks each seed deposit by lease and amount.

### Full live UI rerun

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
| 29 | deposits tab lists the nine seeded security deposits | Passed |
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

## HOME-01 · Collection link readiness

**Steps to reproduce**

1. Open a new signed-in Chromium context for Demo A.
2. Navigate to [Home](https://demo-a.epmdemo.xyz/home) and time the Calendar and appointments link from navigation. On the candidate, also check the Information review link.
3. Record the full `GET /api/operator/home` duration separately. Repeat 12 times serially per release.

**Expected** Both collection links are usable within five seconds. The full read completes with HTTP 200 and supplies the Home summary.

**Baseline** The Calendar link exceeded five seconds in one sample despite a successful response. The longest observed request was 3.72 seconds and the latest request start was 3.45 seconds after navigation. The baseline exceeded the link budget without an HTTP error.

| Release | Successful full reads | Calendar link median / max | Full request median / max |
| --- | --- | --- | --- |
| Previous | 12 | 2701 / 5409 ms | 1551 / 3723 ms |
| Updated | 12 | 548 / 1101 ms | 1219 / 1854 ms |

**Actual** Both links were visible by 1,102 ms in the slowest of 12 candidate samples. The focused held-response regression also opened the appointments collection while the full read was still pending. The latest successful full-read completion from navigation fell from 5,135 ms to 2,426 ms.

| Updated sample | Calendar link | Both links | Full Home GET |
| --- | --- | --- | --- |
| 1 | 619 ms | 620 ms | 1854 ms |
| 2 | 478 ms | 479 ms | 1190 ms |
| 3 | 565 ms | 566 ms | 1222 ms |
| 4 | 527 ms | 530 ms | 1137 ms |
| 5 | 486 ms | 487 ms | 1174 ms |
| 6 | 565 ms | 567 ms | 1228 ms |
| 7 | 539 ms | 542 ms | 1303 ms |
| 8 | 688 ms | 689 ms | 1154 ms |
| 9 | 502 ms | 503 ms | 1376 ms |
| 10 | 1101 ms | 1102 ms | 1216 ms |
| 11 | 556 ms | 558 ms | 1134 ms |
| 12 | 512 ms | 514 ms | 1385 ms |

## TASK-01 · Task and reminder reads after deletion

**Steps to reproduce**

1. Create a labeled synthetic Task and open its detail at `/tasks/<task-id>`.
2. Choose **Delete**, confirm and choose **Save delete task**.
3. Wait for **Delete task — complete**, then follow **Back to Tasks** while recording browser requests and console errors.

**Expected** The confirmation returns to the Task directory. The page makes no request for the deleted Task or its reminders. An explicit API request to verify absence returns HTTP 404.

**Baseline** The return link opened `/tasks/fd420acb-e5bf-4856-ac0b-09fe748f1af2`. Both `GET /api/tasks/<task-id>` and `GET /api/tasks/<task-id>/reminders` returned HTTP 404. The page showed “Current record unavailable” and “Reminders unavailable.” Chromium logged two “Failed to load resource” errors.

**Actual** The Task directory opened and neither detail endpoint was fetched by the page. An explicit API check confirmed deletion with HTTP 404. The browser recorded no error attributable to the deleted Task.

## Cleanup

The synthetic Task was deleted and left zero unfinished forms.

```text
Forms 0 []
Final active property, tenant, and provider counts 14 12 20
```

## Open issues

No open defect remained in the two requested workflows or the live suite. The 12 fresh navigations measure this release; longer-running Home timing remains unmeasured.

Earlier open items remain tracked in the [previous findings](live-interaction-test-results-2026-12-02-home-latency.md#earlier-open-items) and the [remediation plan](../active/DEMO_A_FRESH_RELEASE_REMEDIATION_2026-12-01.md#batches-and-acceptance-criteria). This run did not separately reproduce or close them.
