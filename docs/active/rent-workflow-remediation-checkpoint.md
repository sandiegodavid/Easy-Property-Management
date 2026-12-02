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
