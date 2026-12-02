# Demo A remaining release findings

**Date** December 2, 2026 (Pacific)  
**Target** https://demo-a.epmdemo.xyz/  
[Prior release report](live-interaction-test-results-2026-12-02-home-ready.md) · [Remediation checkpoint](../active/DEMO_A_FRESH_RELEASE_REMEDIATION_2026-12-01.md#lease-directory-and-release-findings-checkpoint)

## Release and qualification

Demo A reached readiness on `pilot0-20261202-5f9fa5d9-release-findings` (`sha256:0964bd80e773e5c21ddf58f977069825baadb5583026d194e4c88d96c025830d`) after verification of off-host point `b0f01292-03e3-45f3-a0a0-b508ce0535bf`. The existing workspace and seed were retained.
The archive was built from `5f9fa5d9` and the scoped Leasing and verification changes. A concurrent Intake edit arrived after the snapshot. The release archive SHA-256 was `0efa8b4f14be9e8cb53ee733bc41ce9b18122f7c802915d5780006f58943a258`. The exact container image completed two isolated seed runs with 219 journal entries and two evidence files in each.

Frontend lint, format checking and type checking passed. The five focused browser checks passed, along with 88 Python cases across AI governance, the Lease directory and quote withdrawal.

All five isolated local Operator smoke checks and the focused Lease-to-Rent browser check passed.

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

## LEASE-01 · Lease directory HTTP 422

**Steps to reproduce**

1. Open [Leasing with empty filters](https://demo-a.epmdemo.xyz/leasing?status=&propertyId=&spaceId=&tenantPartyId=&cursor=) in a signed-in browser.
2. Inspect `GET /api/leases/directory` and wait for the Lease directory.
3. Open the Willow House seeded lease and follow **View rent**.

**Expected** Empty filters act as unset filters. The directory returns HTTP 200, the lease opens, and the Rent view shows records for that lease.

**Baseline** The URL produced `GET /api/leases/directory?status=&propertyId=&spaceId=&tenantPartyId=&cursor=&limit=25`, with HTTP 422 and `request_validation`. The December 1 browser recorded a matching failed-resource console error. Its report captured the endpoint and status only, so the historical response cannot be attributed to this exact query.

**Updated** The same URL sent `GET /api/leases/directory?limit=25` and returned HTTP 200. The packaged browser regression continued to the seeded Rent view. The follow-up probe recorded 0 console errors.

The explicit invalid-status API control returned HTTP 422. These checks were read-only.

## QUOTE-01 · Withdrawal while assigned

**Steps to reproduce**

1. Create a synthetic issue, record a provider quote and assign the quote.
2. Submit `POST /api/maintenance-quotes/<quote-id>/withdraw` with the current revision.
3. End the assignment in the browser, withdraw the quote and open the replacement form.

**Expected** The first response is HTTP 409 with `quote_assigned` and preserves both records. The second withdrawal succeeds. The replacement retains the original schedule fields and links to the withdrawn quote.

**Actual** The updated browser check passed on isolated data. It opens the schedule disclosure and uses the current confirmation labels. It confirmed the exact 409 code and unchanged active state, then verified the completed withdrawal and replacement lineage. No hosted fixture was needed.

## PROVIDER-01 · Historical navigation timeouts

**Steps to reproduce**

1. Open [Providers](https://demo-a.epmdemo.xyz/providers) through an authenticated document navigation.
2. Open Clearwater Plumbing and verify its detail heading.
3. Open Providers again and follow **Manage provider categories**.

**Expected** Both document loads return HTTP 200 and both routes render without retry.

**Historical result** The archived traces show two document requests starting at 12:17:37.558 and 12:18:07.459 UTC on December 2. Chromium reported `net::ERR_TIMED_OUT` after about 29 and 26 seconds, with no HTTP response. GCP records during that window include `context canceled` for the Demo A hostname and a nearby `/providers` event. They do not establish the origin of both losses.

| Release | Complete samples | Provider detail median / max | Category catalog median / max | Lease to Rent median / max | Unexpected browser events |
| --- | --- | --- | --- | --- | --- |
| Previous | 16 / 16 | 931 / 1356 ms | 414 / 427 ms | 1911 / 2074 ms | 0 |
| Updated | 16 / 16 | 920 / 1130 ms | 405 / 417 ms | 1410 / 1931 ms | 0 |

The updated probe recorded 32 HTTP 200 Providers document responses with a median 70 ms and maximum 163 ms to response start.

Samples time the route flow through its visible content assertions. They are read-only and use no transport retries.

## AI-01 · Free Pilot boundary

**Steps to reproduce**

1. Open [AI Assistance](https://demo-a.epmdemo.xyz/settings/ai) on Demo A.
2. Verify the plan notice and check the read-only `GET /api/ai/settings` boundary.

**Expected** Free Pilot shows an explanation and the hosted transport denies the AI API.

**Actual** The page showed the Free Pilot notice with HTTP 200. The API returned HTTP 403. Isolated browser and service cases exercised settings, provider disclosure, draft filtering and review. Full hosted AI lifecycle remains unavailable on Demo A under the existing transport policy.

## Extended Home timing

Across 30 fresh signed-in navigations, both collection links appeared in a median 587 ms and a maximum 886 ms. All 30 full Home requests succeeded. The latest full-read completion was 3,643 ms from navigation.

The full GET took a median 1,318 ms. One request took 3,107 ms, above the three-second screen-read objective in the smoke design. Both links were already available at 601 ms in that sample. The five-second collection-link criterion passed in every sample.

## Cleanup

```text
Forms 0 []
Final active property, tenant, and provider counts 14 12 20
```

## Open issues

- **P2 Providers transport**. The earlier timeout remains unclassified. Capture a fresh browser trace and matching gateway and Operator access timing on recurrence. Passing samples do not verify a transport fix.
- **P3 Earlier Lease directory occurrence**. The empty-parameter failure is fixed on Demo A. Reopen diagnosis if a well-formed directory request returns 422. Capture the exact query and validation code.
- **P3 Home full-read timing**. The sample captures one full request above three seconds. Continue tracking request duration separately from link readiness.
- **S-03 hosted AI coverage**. Free Pilot deliberately blocks hosted AI. Running the hosted lifecycle requires an environment where hosted AI transport is enabled.
