# Rent workflow remediation

Operator workflow from signed lease to expected rent, received payments, and corrections. This work uses the existing Finance, Leasing, prepaid-check, late-fee, and owner-report rules. See the [implementation checkpoint](rent-workflow-remediation-checkpoint.md) for delivery and validation status.

The [rent workflow follow-up](rent-workflow-follow-up.md) lists the remaining operator improvements in priority order.

## 1. Make the rent period the place to act

The original Rent tab grouped dates and balances by property. Two rentals could have identical-looking periods. The detail used a generic title and gave routine and corrective actions equal emphasis.

- Put the rental name on Rent cards when the property has more than one rental. Lead with **Still due** when the balance is positive. Keep the due date and payment badge visible, and make the expected and received amounts secondary.
- Give the detail page the covered period as its heading and show property and rental together. Put **Record payment** beside the balance when eligible. Put **Void rent expectation** and **Review payment timing** under **More actions**. Explain the effect of each action in its form.
- Put prepaid-check status, its relevant date, and **View prepaid check** together. Keep the separate **Money → Scheduled checks** queue for deposit work. If rent is paid another way, keep **Paid** and **Scheduled** visible together with the existing warning and a direct way to review the check.
- Display applied rent payments as dated rows with the amount, method when available from the existing read, and **View receipt**. Let the operator scan the period’s receipts without opening each one. Put calculation inputs and correction history behind disclosure.
- Use **Money → Rent → Rent periods** for paid, overdue, and upcoming periods. Retire the separate receipt directory. Preserve direct receipt links from applied payments, payment history, save confirmations, and prepaid checks. Send old receipt-list URLs to Rent periods with their property, owner, or lease scope.
- Use the originating property, lease, or Money filter context for Back navigation, restoring the prior page, scroll, and focus. A direct rent-period URL falls back to the lease-scoped Rent tab.

## 2. Make partial payments as simple as full payments

**Record payment** prefills the target period and balance, uses USD dollars, defaults the date in the property's time zone, and supports splits. Previously, a one-period partial payment required changing two amounts.

- In a targeted receipt with a single automatic allocation, keep that allocation in sync with a valid payment amount up to the period’s outstanding balance. Editing the allocation directly or selecting additional periods switches to manual allocation. Never silently redistribute manual allocations or overwrite them after draft recovery.
- When an amount exceeds that period’s balance, show the unallocated remainder and offer an explicit next-period allocation if eligible. Keep the checklist for intentional splits. Combined payments show the rent subtotal, fee subtotal, and total received. Saving requires explicit confirmation of the selected period, assessment, and amounts. Changing either allocation clears confirmation.
- Put the remaining allocation amount beside Save and keep editing possible when totals differ. Distinguish a possible duplicate, a scheduled-check warning, and an incomplete allocation so each has a specific next step.
- After saving, retain **Rent after this payment** and add **View receipt** for evidence or correction. Offer **View rent due** when there is one affected period and **Back to rent** for multiple periods. Keep **Record another payment** as a secondary action for operators entering more receipts.

## 3. Explain corrections before money changes

A voided receipt already exposes **Record replacement rent receipt**. Make the consequences visible before and after the void so the operator can tell whether a balance has reopened and avoid recording the same payment twice.

- From a receipt, offer **Correct payment** as the entry to the existing void and replacement sequence. Show affected periods and how much payment will be removed from each. Require a reason and confirmation for the void. Offer **Record replacement** after a committed void and retain the link to the original receipt.
- For a returned prepaid check, explain that the linked payment will be reversed and rent may reopen. For a check that was never deposited, explain that voiding clears the scheduled instrument. Keep the original check and any linked receipt accessible through history.
- Keep check status, payment status, and timing review distinct. Surface related late fees as a separate charge with its own balance and receipt links. For an owner-reported payment, link to the report or its verified receipt and use the existing verify/link flow so the amount counts once.
- If a save response is lost, continue using **Check submission** and the original result. After a ledger conflict, keep the inputs and refresh amounts for explicit review before resubmission.

## 4. Simplify rent setup from the lease

The signed Lease links to rent setup. The original preview exposed a recurrence anchor and rendered each existing and new charge as a separate fact list. Surface the next rent step and make the preview easy to compare.

- Lead with **Set up rent**, **Extend rent schedule**, or **View rent** according to authoritative schedule facts and the selected lease. Show unavailable with retry when those facts cannot be loaded. Keep the existing explicit preview and save.
- Label the anchor **First scheduled due date** if it accurately describes the rule for that frequency. Show the existing suggested date as an editable default only where terms determine it unambiguously. Keep the preview end date explicit and keep responsibility overrides with their reason and confirmation.
- Preview new charges in a compact table with period, due date, and amount. Mark prorated periods and give their calculation one expandable detail. Show a count of existing charges and make them available on request. A changed term, date, or ledger revision invalidates the preview and its confirmation.

## Focused acceptance checks

| Area | Verify |
| --- | --- |
| Find and act | Two rentals with the same covered dates, paid and partial periods, voided history, scheduled check on paid rent, and restoration of period, property, pagination, scroll, and focus. Verify phone-width reflow and keyboard actions. |
| Record payment | Exact full payment, partial amount editing only once, overage and split, manual allocation retained through draft recovery, combined fee split, possible duplicate, and one committed receipt with the expected balances. |
| Corrections | Voiding an allocated receipt, replacement lineage, returned and voided checks, verified owner payment that counts once, and unrelated fee activity retained. Rejected writes leave balances and history intact. |
| Setup and data availability | Initial schedule, extension, proration, no new charges, stale preview, unavailable reads, and retry. Existing periods remain intact. Lists use bounded paging and existing bulk reads for display names. |
| Interrupted saves | Recover the original outcome after a lost response, preserve input on source conflicts, and verify no duplicate payment or period is created on retry. |

Start with the Rent tab and period detail, then improve the partial-payment path. Defer new collection queues, bank integration, and automated outreach to their owning designs. Review the [Money manual](../../manual/money.md) and [Finance guide](../modules/finance.md) as each change ships.
