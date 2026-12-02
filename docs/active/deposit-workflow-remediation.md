# Security deposit workflow improvements

This plan covers security deposit collection, move-out settlement, and refunds in the operator workspace. It builds on the current [Finance rules](../modules/finance.md#security-deposits) and [Money workflow](../../manual/money.md#security-deposits-and-settlement).

Implementation and verification are recorded in the [deposit workflow checkpoint](deposit-workflow-remediation-checkpoint.md).

See the [remaining deposit workflow improvements](deposit-workflow-follow-up.md) for the current design and delivery order.

## 1. Make the deposit account the starting point

The account page offers **Record deposit receipt** and **Prepare deposit settlement** side by side. The current settlement link comes after receipt and refund history. Put the balance and next action together so operators can work from one page.

- Use property, rental, and lease context to distinguish accounts. On the directory card and account page, show the agreed deposit, received amount, and amount still to collect when there is a shortfall. Show a collected overage separately. Once settlement is underway, lead with the refund or settlement status and keep the original collection figures available.
- Give the account one prominent action based on its current state. Use **Record deposit payment** during collection, **Prepare settlement** when eligible, **Continue settlement** for a draft, **Record refund** when an approved settlement has an outstanding refund, and **Review settlement** when closed. Keep lawful exceptional and historical entries accessible through their existing reviewed paths. Use Finance facts and guards to determine which actions apply, and show unavailable with retry when a required read fails.
- From a specific lease or completed move-out, open the existing account or current settlement directly when available. Keep one contextual Back link and preserve the selected filters, page, and focus on return.

## 2. Simplify recording deposits and refunds

- Show the lease and relevant balance above a short form. Use USD dollar entry consistently and default the editable date to today in the property's time zone. Offer the amount still to collect or remaining approved refund as a suggestion. Keep partial amounts easy to enter and distinguish a suggested amount from money actually received or refunded.
- Show eligible lease participants and the recorded payer or recipient first where the current rules support them. Make the selected name visible, then offer lookup for other allowed people or businesses. Preserve the required confirmation and reason for exceptional dates, historical people, overages, and recipient changes.
- After saving, show the committed amount, date, person, and resulting balance with a clear return to the account or settlement. For a partial refund, show **Refund still due**. When fully refunded, offer **Complete settlement** as the next action. Keep duplicate review separate from a partially completed form and reconcile an unknown save before another payment can be entered.

## 3. Make the settlement draft easy to review

- Show one calculation in order: **Deposit received + Credits − Deductions = Proposed refund**. Use the stored approval amounts once approved. Show **Refunded** and **Refund still due** separately. Flag late receipts, over-refunds, or missing sources for review instead of folding them into the approved refund.
- Put **Add deduction** and **Add credit** beside their lists. Show each deduction's description, amount, and evidence status. Let operators attach or review its evidence from the row. Keep inspections, expenses, rent records, and files as source links for the operator's decision.
- Give approval one review step with the proposed refund, missing evidence, and the recorded deadline together. Identify the exact deduction that needs evidence or another correction. The deadline is entered by the operator and shown in the property's date context. Keep approval, recording a refund, and completion as distinct steps, including explicit confirmation for a zero-refund closure.

## 4. Make correction and history consequences clear

- Keep current receipts and refunds easy to scan by date, amount, person, and status. Put voided records, replacement links, reasons, and archived evidence in History. Show what voiding a receipt or refund will change and which record will still be available afterward.
- Show a guided return to the account or settlement after a correction. Keep funds already refunded visible when a settlement is voided, and surface any balance that requires reconciliation.

## Focused acceptance checks

| Area | Verify |
| --- | --- |
| Entry and navigation | Open from Lease, move-out, and a filtered Deposits directory. Distinguish multiple rentals, missing account, shortfall, exact collection, overage, in-progress settlement, and unavailable reads. Verify keyboard and narrow-screen layout, then Back restores scope and focus. |
| Receipts and refunds | Verify property-local date defaults, exact USD entry, partial and full amounts, duplicate and recipient review, original-result recovery, and accurate post-save balances. |
| Evidence and approval | Create a draft without evidence, see the affected deduction, attach an eligible source, and approve with exact totals. Test stale or unavailable evidence, invalid deductions, and rejected writes without partial changes. |
| Completion and corrections | Verify partial refund, exact fulfillment, explicit zero-refund completion, late receipts, void/replacement history, and settlement void with previously recorded refunds. |

Start with the account and move-out handoff, then streamline receipt and refund forms. Follow with settlement review and correction history. Use the current financial model, evidence rules, and recovery paths.
