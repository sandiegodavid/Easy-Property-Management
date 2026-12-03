# Rent workflow remediation checkpoint

[Owning design](rent-workflow-remediation.md)

| Priority | Delivered |
| --- | --- |
| 1. Find and act on rent | Rent cards show suite names and emphasize positive balances. The period detail uses covered dates and named property/rental context. Payment actions sit with the balance and timing/void actions sit under More actions. Applied payments show their method and receipt link. Voided payments and timing reviews are available in history. Money returns to the selected property page, scroll position, and focused card. |
| 2. Record partial and split payments | A new period-targeted receipt keeps its single automatic allocation in sync with the amount up to the recorded balance. Allocation edits, changed selections, and resumed drafts use the manual allocations. The form shows any remaining allocation amount near the actions. The saved result links to the receipt and to a single affected rent period when applicable. |
| 3. Explain corrections | Correct payment previews the amount removed from each period and prompts for a reason and confirmation. The saved void offers the replacement flow. Prepaid-check return and void forms explain their effect. Existing check, owner-report verification, late-fee, and reconciliation paths retain their own authority. |
| 4. Review and extend the schedule | Lease detail shows setup, an unavailable retry, or existing rent with an extension link where applicable. The schedule form suggests a monthly billing-cycle start for a first schedule with a single term and reuses an existing period's anchor for that term. The preview compares new charges in a table and puts existing charges in disclosure. A change to the reviewed inputs clears the preview and approval. |

The Finance read model adds property and rental context and receipt method kind through existing set-based queries. See the [Finance guide](../modules/finance.md), [Money manual](../../manual/money.md), and [Leasing manual](../../manual/leases-and-inspections.md).

## Focused verification

- Sixteen Playwright cases passed across Rent, Lease details, receipt confirmation, prepaid checks, and combined-payment recovery. The navigation case covers two suites with the same period and checks the return filter, page, scroll, and keyboard focus.
- Ten focused Finance and Portfolio tests passed, including query budgets, rent projections, synchronization, and prepaid-check receipt adoption.
- The late-fee end-to-end case passed with policy setup on the lease, automatic assessment in Money, a partial waiver on the rent period, and a combined payment through Record payment. It also verified the paid assessment, lease-level waiver, and reporting.
- All five late-fee Playwright cases passed after moving the remaining assessment and payment steps to Money and the rent period. Replacement assessments are created through the Finance API for the browser history check. The retired Lease preview pagination scenario was removed from Playwright, and the existing Finance preview cursor test passed.
- Combined rent and late-fee payments now require confirmation of the displayed split. Editing either allocation clears confirmation. All five late-fee Playwright cases passed with the new step, including the unchecked-submit, changed-split, duplicate-review, and lost-response paths. Frontend lint, formatting, and type checks passed.
- Save now stays disabled until the split is confirmed, with a hint beside it. Four focused Playwright cases passed, including hint removal, confirmation reset after edits, and recovery messaging. Frontend lint, formatting, and type checks passed.
- The combined-payment confirmation shows the committed rent amount, late-fee amount, total received, and links to both receipts. It also appears after reconciling a lost response. All five late-fee Playwright tests and frontend checks passed.
- **Rent periods** replaces **Rent due** in navigation and is the entry point for receipt review. The standalone Received rent tab and its lease shortcut were removed. Direct receipt links remain available from the period, saved results, and prepaid checks. Seven focused browser tests and two disposable-demo browser tests passed, covering the old URL redirect, tab navigation, active and voided receipt links, saved results, and check-to-receipt navigation.

## Rent workflow follow-up

[Design and acceptance criteria](rent-workflow-follow-up.md)

- Rent periods use the server's property-local timing and show three cards per status page within each property. The default property list includes properties with active rent periods, and a separate overdue read surfaces arrears beyond the recent period page. Counts and amounts identify when more source pages remain. Filters include named rentals and due-today and overdue presets.
- **Find a payment** uses receipt dates and exact amounts. Property Money totals link to the corresponding report sources. Duplicate review shows the matching receipt and allocations before a separate-payment confirmation. Selected split allocations show the resulting balances and explain an unapplied remainder.
- Void review shows the resulting rent balances and any affected linked records available from Finance. Original and replacement receipts link to each other. Combined payments use the stored batch identity for both receipt links. Rent receipts link to recorded check and owner-report provenance when present.
- Lease Details identifies the next date to cover, gaps, and complete schedules. Final rent review links directly to affected periods and scheduled checks. Overdue periods show linked tasks and conversations and offer contextual create actions.
- Operators can print the receipt or a lease statement for a due-date range. Statements reflect current corrected balances. Long results ask for a shorter range before printing a complete statement.
- Seventeen focused Playwright tests and 28 focused Finance tests passed. The browser pass covered filtering and return focus, receipt lookup, duplicate review, receipt and statement printing, correction lineage, combined payments, prepaid checks, and linked follow-up from an overdue period. The build, generated contract check, frontend checks, and Ruff checks passed.

### Independent rent status paging

December 4, 2026. Each status section pages its own loaded rent periods. The URL records the page for each property and status, so returning from a detail restores both Overdue and Upcoming pages. Older links with a property-wide page number open the first page of each status. This change uses the existing rent queries and source cursors.

Five focused Chromium checks passed against the packaged build. The paging regression checks both directions, restores both pages from a rent period, and puts the focused card back in view. A separate property-lookup assertion still expects a batch names request that the default property-grouped rent view already skips.

### Property filter cleanup

December 5, 2026. Property-scoped Rent periods and Expenses use **Clear filters** to reset the property and other active list filters. Both show the named property context while scoped. Lease and owner entry points retain their scope controls where the list reset preserves that scope.

Three packaged Chromium tests passed, covering property scope reset on both lists, the named property link, and the existing lease and owner scope controls. Frontend lint, formatting, and type checks passed.

### Leasing hint cleanup

December 5, 2026. Removed the generic Leasing hint from Rent periods and Scheduled checks. The selected lease still links directly to **Lease and rent terms**.

Two focused packaged Chromium tests and frontend lint, formatting, and type checks passed.
