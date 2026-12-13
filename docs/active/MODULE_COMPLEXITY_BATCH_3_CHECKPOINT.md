# Batch 3 · Leasing, property and identity

2026-12-13 · Base `ddeb94b0` with Batch 2 changes in the working tree · [Remediation plan](MODULE_COMPLEXITY_REMEDIATION_PLAN.md)

## Scope and measurements

The pre-change scan matched the [original inventory](MODULE_COMPLEXITY_INVENTORY.md#3--leases-60-warnings) for all four modules. The isolated Ruff scan now reports zero findings in those modules. No lint settings, exclusions or thresholds changed.

| Module | Definitions flagged before | C901 | PLR0912 | PLR0915 | PLR0913 | Warnings before | After |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Leases | 46 | 22 | 5 | 6 | 27 | 60 | 0 |
| Portfolio | 34 | 18 | 1 | 2 | 18 | 39 | 0 |
| Parties | 9 | 6 | 2 | 2 | 4 | 14 | 0 |
| Tenants | 6 | 3 | 2 | 1 | 3 | 9 | 0 |
| **Batch** | **95** | **49** | **10** | **11** | **52** | **122** | **0** |

The overall count fell from 416 to 294 across 201 definitions. The remaining warnings comprise 109 complexity, 46 branch, 30 statement and 109 argument findings.

## Changes

- **Leases.** Split `action_readiness` into draft signing, continuity, correction, move-out and void decisions. Separated predecessor validation, termination and closure rules, command target checks and result construction. The transaction still controls the mutation, audit and receipt. Kept required revision and idempotency parameters explicit and added a test for missing and unknown command fields.
- **Portfolio.** Split route registration by resource. Separated archive and restore cascades, ownership changes, occupancy timeline checks, classification, command replay and inventory validation. Grouped directory filters and paging inputs.
- **Parties and tenants.** Separated contact normalization, primary selection checks, receipt validation, audit relationships and tenant profile transitions. Removed the unreferenced tenant `finish` writer. The active path uses `execute_tenant_command`.
- **Owner contact handoff.** The browser test found that **Manage contact details** opened Overview. The link now opens Details and preserves the return to Change ownership. Updated the [operator manual](../../manual/portfolio-and-people.md#people-contacts-and-tenants).
- **Future lease test.** Replaying the original fixture showed that its rolling dates produced a one-day rent period. Finance requires at least two calendar dates and returned a blocked schedule with HTTP 200 and no charges. The void-readiness test now uses a full year of monthly periods beginning on the first of next month and verifies that synchronization created charges before checking the blocker. No Finance rules changed.

## Focused validation

| Check | Result |
| --- | --- |
| Per-file complexity comparison against `ddeb94b0` | Passed. No new warnings in Batch 3 |
| Ruff check and format check | Passed on 31 changed Python files |
| HTTP contract | Matched all 79 route names, decorators and declaration order across the four routers. OpenAPI and TypeScript contracts reproduced |
| Finance date boundary | The separate test for a shortened first period and rejection of a one-day period passed |
| Frontend | Packaged CLI and assets, lint, formatting and type checking passed |
| Playwright | 14 passed across Leasing, property status, ownership shares and tenant directory. Includes historical signing, continuous renewal, termination, scheduled ownership, archive blockers, availability retry and owner contacts |
| Backend | 373 passed in the final selection across the four module test directories, Operator directories and Finance carryover cases. This includes command retries, invalid metadata, rollback, restore, time-zone boundaries, contact resolution, stale revisions and bounded queries |

The separate Finance date test brings the focused backend total to 374. The earlier 352-test run overlaps this selection and is excluded from the total. All Batch 3 gates passed. Batch 4 targets 83 warnings in inspections, files and intake.
