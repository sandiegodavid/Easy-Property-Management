# Scheduled checks workflow verification

December 5, 2026. Audited FIN-007 against the [Finance contract](../modules/finance.md#prepaid-checks), [original design](../archive/designs/FIN-007_DESIGN.md), and [operator manual](../../manual/money.md#scheduled-prepaid-checks). See the [prioritized follow-up](../active/scheduled-check-workflow-follow-up.md). Packaged Chromium and Finance/Tasks tests ran against disposable local workspaces. Hosted and operator workspaces were outside this pass. No application or test code changed.

The [delivery checkpoint](../active/scheduled-check-workflow-follow-up.md#delivery-checkpoint) records changes and verification after this audit.

## Branch matrix

| Branch | Result |
| --- | --- |
| Schedule a full check, select the rent period and payer | Chromium passed scheduling on a full, open period, the reminder handoff, and exclusion of paid, partially paid, prorated or previously linked periods in the scheduling case. Finance covered prohibited schedule and duplicate/predecessor combinations. Browser payer choices use the browser date while Finance uses the property date. Long-lease selection needs a dedicated fixture. |
| Future or ready check, reminders and property day | Chromium verified the future detail, no deposit action, local time-zone display and reminder link before its filter test failed. Chromium also verified ready, upcoming and needs-review groups. Finance verified eligibility flips at property midnight without writes. Seven focused Task tests passed, covering reminder and task lifecycle behavior. A browser left open through midnight and reminder acknowledgement followed by deposit remain open as integrated cases. |
| Deposit and record a receipt | Chromium passed creation of a single correlated receipt and the rent balance change. Finance covered shared-ledger revisions and exact replay. Chromium passed lost deposit response reconciliation without a second dispatch. A service probe confirmed early and future dates were rejected and a Tasks failure rolled back the check, allocation and revision. Transition dates still need a dedicated UI matrix. |
| Link existing receipt or review other payment | Chromium passed action selection for full check versus full cash receipts. Finance passed explicit adoption. Service probes confirmed adoption with an income date before the printed check date and rejection after a partial payment or voided period. A simulated inactive payer also blocked deposit. Real participant-change, incompatible or previously linked receipt, and typed duplicate handoff still need end-to-end branch checks. |
| Return a deposited check | Chromium passed linked receipt reversal and rent reopening. Finance passed exact create/deposit/return replay. A direct probe confirmed returning an adopted receipt reopens the full rent balance. Direct rent receipt void is guarded in Finance for an actively deposited check. Rollback during the return itself and a browser return after adoption remain open. |
| Void unused and replace | Chromium passed void and replacement with lineage and zero income. Finance covered one successor, exact void/replace replay and restore rejection for broken lineage. A direct probe confirmed replacement after return. The return-to-replace browser handoff and an ineligible replacement after payer or rent changes remain open. |
| Filters, queue and history paging | Chromium passed the basic queue group scope. Two cases failed at advanced disclosure. The deep-link case toggled a disclosure already open by design. The future filter case stalled at the hidden rental control after keyboard activation. Finance probes verified non-overlapping continuation and reproduced hidden actionable work and sparse scope scan growth. |
| Retry, restore and external reporting | Chromium passed lost-response recovery for deposit and the scheduled/deposited/returned rent and income flow. Finance passed an encrypted restore of void/replacement lineage, command receipts and Tasks, and rejected invalid lineage. Extend restore coverage to linked active and reversed rent receipts. Browser lost-response recovery for the other actions, Home reminder parity, and deployed-mode checks remain open. |

## Findings and reproduction

### SC-1. Linking can preserve an income date before the printed check date

1. Schedule a check with received date December 5 and check date December 6.
2. Record a separate check-method rent receipt, dated December 5, for the same lease, whole period and amount.
3. Once eligible, link the receipt using a deposit date on or after December 6.

**Expected** — The operator can reconcile both dates and confirm they describe the same check. An earlier posted income date requires an explicit correction decision before it is attributed to that instrument.

**Actual** — The service accepted the link. The probe retained December 5 on the receipt and January 1 on the check deposit. A second probe linked records with different masked references, then confirmed that returning the check reversed the linked receipt. The picker shows date and amount. The existing adoption test asserts the linked ID and accepts the inconsistent dates. These were direct service runs, so HTTP and browser console results do not apply. Equivalent endpoints are `POST /api/prepaid-checks`, `POST /api/rent-receipts`, and `POST /api/prepaid-checks/{check_id}/deposit`. [Receipt validator](../../application/apps/server/app/modules/finance/application/receipt_handoff.py#L194) · [Deposit](../../application/apps/server/app/modules/finance/application/prepaid_check_service.py#L276) · [Adoption picker](../../application/apps/web/src/workflows/money-command.tsx#L248).

### SC-2. Later-dated checks can hide actionable work on the first queue page

1. Seed one check eligible for deposit today and 25 checks dated tomorrow, across 26 properties.
2. Fetch the same newest-first action-context page requested by `/money?tab=checks`, with a page size of 24.
3. Advance to the next results page.

**Expected** — The operator sees the actionable check on the first view or gets an explicit signal that actionable results exist beyond the current page.

**Actual** — All 24 first-page items were Upcoming. The only ready check was second on page two. The current UI groups the rows already loaded and hides empty groups. There was no duplicate between pages. This was a direct service run. The equivalent read is `GET /api/prepaid-checks?newestFirst=true&includeActionContext=true&pageSize=24`. [Money read](../../application/apps/web/src/workflows/money.tsx#L724) · [Grouping](../../application/apps/web/src/workflows/check-context.tsx#L104).

### SC-3. Sparse property scope scans unrelated checks

1. Keep one matching property check at the end of a newest-first result.
2. Grow the fixture to 1, 5, 10 and 26 total checks and request that property with action context and page size 1.
3. Count SQLite SELECT/CTE statements.

**Expected** — Reads for a single-property lookup track matching records. Unrelated checks should take no projection work.

**Actual** — One result at every size required 11, 33, 56 and 144 SQL statements. Finance batches each loaded chunk, then filters property, rental and date eligibility. It builds actions before rejecting out-of-scope rows. This was a direct service run. The equivalent endpoint is `GET /api/prepaid-checks?propertyId={propertyId}&includeActionContext=true&pageSize=1`. [Service list](../../application/apps/server/app/modules/finance/application/prepaid_check_service.py#L183) · [SQL page](../../application/apps/server/app/modules/finance/infrastructure/unit_of_work.py#L898).

### SC-4. The scheduling payer filter follows the wrong calendar

1. Open the schedule form while the operator's device and property are on different dates.
2. Use a lease with a participant starting on one of those dates or ending on the boundary.
3. Compare the available payer choices with the property date shown by the record and Finance's write rule.

**Expected** — The picker and write use the same property-local participation day.

**Actual by source** — The form uses the browser's current date for participant filtering despite already receiving `effectiveLocalDate` from the rental status read. Finance uses the property's time zone. This exact cross-zone browser fixture was outside the pass. [Picker](../../application/apps/web/src/workflows/money-command.tsx#L146) · [Finance validation](../../application/apps/server/app/modules/finance/application/prepaid_check_service.py#L687).

### SC-5. The deposit reminder stays pending after the check becomes blocked

1. Schedule a check, leaving the generated reminder pending.
2. Record a partial rent payment by another method, or void the unallocated rent period as a separate operation.
3. Read the check and its reminder status, then attempt deposit.

**Expected** — The operator retains an actionable reminder that explains the new review step instead of presenting deposit as the next action.

**Actual** — Finance correctly blocks deposit and reports partial payment or unavailable rent. The original **Deposit prepaid check** reminder remains pending until the operator voids the instrument or otherwise resolves the reminder. Both combinations were reproduced at the service boundary. Home's rendering of the reminder after these changes was outside this pass. [Reminder creation](../../application/apps/server/app/modules/finance/infrastructure/unit_of_work.py#L990) · [Next action](../../application/apps/server/app/modules/finance/application/prepaid_check_service.py#L783).

### Advanced filter test failures

1. Open `/money?tab=checks&expectationId={id}`. **More filters** opens automatically for the active period. Pressing Enter as the current test does closes it, so its Rent period assertion fails. Preserve the auto-open behavior and verify the existing selection before toggling it.
2. Open `/money?tab=checks&leaseId={id}&propertyId={id}` with a future check. Change lifecycle to Scheduled and eligibility to Not yet eligible, then press Enter on **More filters**. The automated run stalled at the hidden rental selector. The trace shows `GET /api/prepaid-checks` responding 200 for the selected lifecycle and eligibility and for the period choices read. The precise distinction between test timing and a disclosure race is unverified.

The two retained failure traces showed no logged page or console errors. Trace endpoints ran on `http://127.0.0.1:18744`; IDs were disposable. [Cases](../../application/apps/web/tests/money.spec.ts#L4409) · [Controls](../../application/apps/web/src/workflows/check-context.tsx#L505).

The schedule-from-lease picker reads up to 100 rent expectations and filters that page for open full periods. Source inspection found no continuation in that picker. A long-lease fixture is needed to confirm that an eligible period beyond the first page can be selected, including when entering from that exact rent period. [Rent expectation source](../../application/apps/web/src/workflows/money-command.tsx#L103).

## Run totals and cleanup

- Finance 10 passed. Tasks 7 passed. Packaged Chromium 8 passed and 2 failed across 10 distinct tests. The failed rental-period case was repeated in the second run with the same result.
- The service probes ran in temporary workspaces cleaned up by the fixtures. The packaged app's loopback servers were owned by the test runs and stopped with them. No live workspace, deployment, or bank action was used.
