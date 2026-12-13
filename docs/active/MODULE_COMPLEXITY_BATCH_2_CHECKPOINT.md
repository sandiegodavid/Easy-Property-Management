# Batch 2 · Finance and owner accounting

2026-12-13 · Base `ddeb94b0` · [Remediation plan](MODULE_COMPLEXITY_REMEDIATION_PLAN.md)

## Complexity results

The [Finance](MODULE_COMPLEXITY_INVENTORY.md#2--finance-185-warnings) and [owner accounting](MODULE_COMPLEXITY_INVENTORY.md#2--owner_accounting-9-warnings) tables identify the 136 original definitions. Finance cleared 185 warnings and owner accounting cleared nine.

| Rule | Batch before | Batch after | All modules after |
| --- | ---: | ---: | ---: |
| C901 complexity | 66 | 0 | 158 |
| PLR0912 branches | 27 | 0 | 56 |
| PLR0915 statements | 18 | 0 | 41 |
| PLR0913 arguments | 83 | 0 | 161 |
| Total | 194 | 0 | 416 |

## Changes

1. **Finance writes.** Separated retained rent result checks in `_rent_result` by event and audit history. Split schedule generation, credit routing, allocation checks, duplicate detection, late-fee assessment, deposit settlement, carryover and expense validation into smaller operations. Grouped command identity and transaction inputs. Added regression coverage for inconsistent retained rent periods and unknown query filters.
2. **Reads and routes.** Grouped route registration by operation and introduced typed query filters. Internal keyword groups retain call-site names and validate unknown keys. Home passes the existing transaction into `_summary` so the totals and contributing records share a snapshot.
3. **Owner accounting.** Separated verification checks, query inputs, schema validation and endpoint registration. Updated Playwright expectations for the adoption confirmation, prefilled deposit receipt amount and deposit count wording.

No database, public contract, deployment or operator manual changes were needed.

## Focused verification

| Check | Result |
| --- | --- |
| Isolated four-rule scan of both modules and per-file comparison with `ddeb94b0` | Passed with no new violations or rule increases |
| Ruff lint and format checks | Passed on all 39 changed Python files |
| Route comparison and `npm run contracts:check` | All 109 route names, decorators and ordering matched across six routers. OpenAPI and TypeScript reproduced |
| Finance and owner accounting tests plus Operator Home money, finance forms, coverage integration, money form recovery and synchronization recovery | 288 passed |
| Owner accounting rerun with Operator financial batches and coverage attention | 87 passed, overlapping the first run |
| Frontend lint, format check and typecheck | Passed |
| Focused Playwright across Money, Home drill-downs and late fees | 17 passed initially. The remaining test passed on focused rerun. Both Home checks passed. Rent, expenses, checks, late fees, deposit carryover, interest and duplicate refund paths passed |

## Owner report evidence archival · Resolved 2026-12-13

The archive form in `application/apps/web/src/workflows/expense-context.tsx` now reads the typed report’s `files` collection. It checks that another available, unarchived file will remain after removing the selected link. Previously it read a nonexistent `evidence` field and blocked even the first of two attachments.

After rebuilding the packaged UI, `npm run test:web -- apps/web/tests/money.spec.ts -g "Owner report evidence archival"` passed (1/1). The test uses the current confirmation and directory filters. It verifies the archive reason remains visible in history, the final attachment is protected before submission, and the verified report remains financially effective with one attachment and an active receipt.

All 18 selected browser cases have now passed across runs. No Batch 2 blockers remain. Batch 3 targets 122 warnings in leasing, property and identity.
