# Money Reports layout remediation

**Status** Completed on December 3, 2026. See the
[live layout findings and validation matrix](../ui/money-reports-live-layout-2026-12-03.md).

| Priority | Slice | Acceptance | Status |
| --- | --- | --- | --- |
| 1 | Filter panel | Report, Period, and Property share one panel. Selecting Custom opens and focuses the date range. Invalid ranges retain the values and display validation. | Passed |
| 2 | Income and expense totals | Receipts, expenses, and remainder are easy to compare. The breakdown still links to exact records. | Passed |
| 3 | Property comparison | Show the three key figures with property and metric links. Keep narrow-screen table overflow inside its region. | Passed |

Frontend lint, formatting, and type checking passed. The scope was the
Reports layout and its existing interactions.
