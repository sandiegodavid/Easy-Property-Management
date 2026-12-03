# Money → Reports implementation checkpoint

December 3, 2026. This slice covers the existing operator reports and their record drill-downs. See the [improvement review](MONEY_REPORTS_IMPROVEMENT_REVIEW.md) and [operator manual](../../manual/money.md#reports).

| Area | Delivered behavior |
| --- | --- |
| Scope and filters | Reports describe whole-property scope, including owner and lease entry points. The property picker searches the retained inventory through bounded server reads. Dates show explicit applied bounds, and current balance views omit the period control. Presets follow the device calendar shared with Home. Outstanding balances includes retained archive history. |
| Drill-down and recovery | Filters retain the current metric. A changed revision starts the same view at its first page. A failed request retries in place. Source rows show property and rental names from the paged Finance read and link directly to the contributing record or payment. Report navigation restores summary context when returning to the same scope. |
| Deposits | Property obligation links and scoped account views separate held funds, approved refunds awaiting payment, negative balances, and unresolved accounts. The server calculates the amount remaining on a partial refund. |
| Outstanding balances | Finance returns full-scope totals and counts with rent due today and overdue amounts. The operator can open the corresponding rent list. Rent and fee detail and their errors remain independent. Their capture times may differ from the totals. |

## Validation

| Check | Result |
| --- | --- |
| Finance reporting suite | 25 passed. Includes source reconciliation, partial deposit refund scope, property-local due dates, and a five-query ceiling for the outstanding totals fixture. |
| Packaged Chromium workflows | 8 passed. Covers Home parity, explicit owner and lease scope, preserved metrics on filters and retry, stale revision recovery, current balances, and source navigation. |
| Repository checks | Ruff lint and format, frontend lint, format and type checking, generated contract verification, and application packaging passed. |

## Follow-up decisions

- Broader rent roll, delinquency, occupancy and repair reports remain in RPT-001/002. Historical reconstruction needs a separate report contract.
- Owner money remains gated on OWNER-001/002/005 and qualified records. Other types of receipts require their own recording workflows.
- Period comparisons, expense category rollups and filtered report export or print need explicit report contracts and acceptance. Saved reports, scheduling and published owner dashboards stay with RPT-003 through RPT-005.
- The aggregate endpoint uses set-based reads. The existing open rent drill-down can still scan multiple candidate batches for sparse matches. Large-portfolio sparse-match benchmarking and any change to that read remain follow-up work.
