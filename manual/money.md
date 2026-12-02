# Money

[Manual contents](README.md)

**Money** separates Rent, Received rent, Late fees, Expenses, Deposits, Scheduled checks, Owner reports, Expense categories and Reports. Check Property/Lease filters before entering anything. The app records external activity; it does not move money or connect to a bank account.

Each Money property group shows up to three records at a time and has its own page controls. Dated records start with the newest date. When records share a date, named records sort A–Z by their displayed names. Property groups appear alphabetically.

Common filters stay visible. Where **More filters** is available, its count shows how many of those filters are applied, even when the section is closed.

From a property's **Money** tab, choose a period and select **View transactions** beside the summary. This opens **Money → Rent** for that property with the same dates in **Due from** and **Due to**.

From an owner's **Money** tab, **View transactions** opens **Money → Owner reports** for that owner with the same dates in **Received from** and **Received to**.

## Set up rent expectations

1. Execute/review the Lease and select its applicable term.
2. Open **Set up rent schedule** or **Extend rent schedule** from the Lease, or **Rent → Synchronize rent schedule**.
3. Preview the schedule. Check the anchor, due dates, covered periods, prorated first/final amounts and property time zone.
4. Confirm the exact reviewed schedule. Changed inputs require another preview; responsibility overrides require their own reason/confirmation.
5. Save synchronization, then inspect Expected, Money received and Still due.

**Money → Rent** shows each covered period, payment status, and any amount still due. Office suite names distinguish periods within the same property. Open a period to review applied payments and the linked prepaid check. **More actions** contains payment-timing review and the option to void the rent charge. To find voided charges, choose **Voided** under **Payment status**.

Future lease changes do not rewrite old expectations. Review changed terms and synchronize explicitly. Use **Void rent expectation** only when appropriate; inspect payment allocations before correcting obligations. **Review rent timeliness** records mark-missed/clear-missed decisions with dates/reasons and does not make a legal determination.

## Record actual rent received

1. Open the rent period and choose **Record payment**. Its still-due amount and allocation are filled in for you.
2. Confirm the amount in USD dollars, **Received on** date and payment method. The date starts at today in the property's time zone; change it for a different payment date.
3. For a partial payment, change the amount. The prefilled allocation follows it up to that period's balance. Editing an allocation directly or adding a period switches to manual allocations. Resumed forms preserve their saved allocations. To cover more periods, check their boxes and adjust the amounts, or use **Allocate remaining…** when offered. You can save an unfinished form before the totals match. Allocate the complete payment before submitting.
4. Inspect likely duplicates and existing receipts before confirming another receipt.
5. Save and review the amount, received date, method, and balance after this payment. Choose **View receipt** to see the saved record, **View rent due** to open a single affected period, or **Back to rent** to return to the lease's rent list. **Record another payment** opens a new form.

“Automatic bank payment” describes an arrangement outside the app; it does not authorize a debit. A prior receipt may suggest an editable method. Optional method descriptions, references and notes are under **Additional details**. Enter only safe masked references, such as `Check •••• 9182`, not raw bank/account/check identifiers. Other payment method requires an explanation.

An early payment actually received and allocated to a future expectation is received money. A scheduled undeposited check is not.

### Correct a receipt

**Money → Received rent** shows recorded receipts by default. Choose **Voided** under **Payment status** to see voided receipts. Use the received date range to narrow the list. Open a receipt to check who received it or follow its link to the original voided payment when it replaces one.

Open the receipt and choose **Correct payment**. The void form shows how much will be removed from each affected rent period. Enter the reason and confirm, then choose **Record replacement** from the confirmation if you need to record the corrected payment. If another window changed the ledger, review the latest facts while retaining your input. If the submission outcome is unknown, choose **Check submission** before entering another receipt.

## Late fees

Start with the signed lease or addendum. EPM requires you to confirm the
contractual rule and supplies no default rate. Fee assessment records a charge
in the ledger. Record payment only after receiving the money.

### Set or change a policy

1. Open **Lease details → Lease terms → Late fees**. Choose **Set up policy**
   or **Change policy**.
2. Enter the effective date, contractual basis, grace period, calculation basis
   and formula. Choose the applicable rounding and proration settings under
   **Additional settings**. Confirm the policy matches the signed terms and save.
3. Review the **Late-fee terms** summary. Use **Other policy versions** to see
   retained versions. Changing a policy creates a new effective version.
   Existing assessments keep their original calculation.
4. To correct a version entered in error, open **Policy actions → Void policy**
   and confirm with a reason. If active assessments reference it, open the
   linked Money list to review them before correcting the policy.

| Formula | How the fee accrues |
| --- | --- |
| Fixed flat fee | A single fixed amount per rent period. |
| Percentage once | A single percentage of the selected rent basis, rounded to cents. |
| Daily flat fee | The configured amount for each eligible day. |
| Initial flat + daily flat | The initial amount on day one, then the daily amount on each later eligible day. Later accrual does not repeat the initial fee. |

Grace includes the due date and the configured number of extra calendar days in
the property's time zone. Daily policies require a per-period cap, a maximum
number of accrual days, or both.

### Preview, assess or waive a charge

- With write access, opening **Manage late fees**, **Rent due** or the first
  **Money → Late fees** page checks for eligible charges under confirmed rules.
  Check the relevant view after grace expires. Processing payments, an active
  waiver and certain payment corrections require review.
- In **Manage late fees**, choose a property-local review date and optionally
  a specific rent period. Select **Preview eligible late fees** and expand the
  period to review the exact calculation and payment warnings. Future previews
  are available up to 31 days ahead. To create a charge from an eligible current
  preview, choose **Assess late fee** and confirm. Refresh the preview after
  changing its inputs or when the ledger changes.
- Review a saved charge in **Assessed late fees**, **Rent due** or **Money →
  Late fees**. The calculation is frozen at assessment. **Source drift warning**
  means new or corrected rent receipts may warrant review. Leave the charge in
  place, choose **Waive** for a partial or full reduction, or use **Void
  assessment** and the linked replacement flow to correct an eligible unpaid
  assessment. Waiver and void actions require a reason. Existing allocations or
  payment reservations can block voiding.
- To pause automatic fees across the lease, choose **Waive late fees at lease
  level** under **Automatic assessment & lease-level waiver**. You can also
  request waiver of all currently unpaid fees in the same operation. A processing
  reservation can block that bulk waiver. **Resume auto-assessment** requires a
  reason and resumes future assessment without charging waived days.
- **Money → Late fees** lets you filter by property, lease and **Payment status**.
  The default list excludes voided assessments. Select **Voided** under
  **Payment status** to see them.
  Use **View late-fee activity** from a lease or policy to open the relevant
  filtered list.

### Record a payment and inspect reporting

Choose **Record late-fee payment** for fee-only money, or select **Include
assessed late fees** in **Record rent receipt** for a single payment covering
both. Review the rent and fee subtotals, then check **I confirm the split between rent and late fees** to enable **Save combined payment**. If you change either allocation, confirm the split again.
The confirmation shows how much was applied to rent and late fees, the total received, and links to both receipts. For corrections, open the fee receipt, void with a reason and use **Record replacement** where offered.
**Reports → Income & expenses → Late fees received** drills into fee receipts separately from rent.

### Check nightly status in hosted workspaces

When nightly assessment is enabled, **Money → Late fees** shows the latest
recorded attempt. If it failed, timed out or is unavailable, review the eligible
periods through the usual workflow. **Settings → Data and backup** shows backup
health separately.

## Scheduled prepaid checks

In **Money → Scheduled checks**, look under **Ready to deposit**, **Upcoming**, or **Needs review** for the next step. Deposited, returned, voided, and replaced checks appear under **Check history**. Open a check and choose **View rent due** to see the rent period and its balance.

In **Money → Scheduled checks**, open **More filters** to choose a home, unit, or suite and a payer by name.
The **Rent period** dropdown lists periods with recorded checks. Choosing a home, unit, or suite narrows the periods to that rental.

1. Schedule one check for exactly one full eligible rent-expectation period and payer.
2. Verify its future deposit date and reminder. Scheduling is not receipt of rent.
3. When eligible and actually deposited, **Deposit prepaid check** and explicitly create/adopt the compatible receipt.
4. If it is returned, **Return prepaid check**; inspect the linked receipt's reversal and reopened balance.
5. Void an unused instrument or **Replace prepaid check** using the permitted predecessor state. Keep lineage/history rather than duplicating a scheduled instrument.

Depositing here records your external action; the app does not deposit funds at a bank.

When **Record payment** warns that a selected rent period has a scheduled check, open **View prepaid check** if the payment came from that check. If rent was paid another way, continue recording the payment.

## Paid expenses, refunds and categories

**Money → Expenses** shows active expenses by default. Choose **Voided** under **Record status** to see voided expenses.
Open **More filters** to select a home, unit, suite, category, provider, or payer by name, or to filter by evidence. To see expenses you paid yourself, use **Paid by → Local operator**.

1. Open **Expenses → Record paid expense**.
2. Select property and optional rental unit, paid date, amount, category, payee and who paid; link the provider when applicable.
3. Record only confirmed paid spending. A quote, estimate or unpaid invoice is not an expense.
4. Save, then attach evidence. A failed evidence upload leaves the paid expense recorded; retry only that upload.
5. Use **Edit expense context** to update notes or correct the category. Select an active category and give the reason for the correction. Use void and replacement when correcting the financial record itself.

Record a received expense refund separately with its received date/amount. Void an incorrect refund through its own action. A refund received in a later month belongs to that later reporting period.

Use **Expense categories** to create/edit/archive/restore the catalog. Category changes do not rewrite historical expenses. This catalog is separate from provider and issue categories.

## Security deposits and settlement

In **Money → Deposits**, accounts are grouped by what needs to happen next. Each card shows the property, rental, lease dates, amount relevant to the next step, and recorded deadline if available. Use **Next step** and **Property** to narrow the queue. Open **More filters** to choose a rental by name or find overdue, due-today, and upcoming deadlines. On Home, **Deposit work** links to the records that need review or follow-up within the selected scope.

Open the **Deposit account** from the lease or from **Money → Deposits** to see the agreed deposit, recorded receipts, and any difference.

1. Set up the account from the lease term if it does not exist. From Money, find the lease by property, rental, or tenant. Review its dates and agreed deposit, or open the existing account if one is already set up.
2. Choose who paid and who received the deposit, then enter the date and actual amount. The date starts at today in the property’s time zone. The amount field previews what will still be due or how much the payment exceeds the agreed deposit.
3. After recording move-out, open the deposit account from **Move-out recorded** and select **Prepare deposit settlement**. If a settlement already exists, the move-out section opens it directly.
4. Add/edit/delete draft deductions and credits. For each deduction, enter the operator-reviewed amount and attach files or choose a named inspection observation, inspection comparison, rent period, or paid expense. Preview and confirm the chosen record before attaching it.
5. Enter the settlement deadline and its source or rule notes. Before approval, review the included receipts, credits and deductions, the proposed refund, and any money already refunded.
6. Resolve approval blockers shown in the review. Evidence blockers link to the affected deduction. If the proposal changed while the approval form was open, compare what changed, choose **Use latest proposal**, then confirm approval again. Approval freezes the reviewed amounts, evidence and receipt membership.
7. Choose the refund recipient, then enter the amount and date of the actual refund. The amount field previews the remaining refund. The confirmation shows the current refund balance and offers **Complete deposit settlement** once the recorded payments match the approved amount.
8. **Complete deposit settlement** only when actual refunds exactly fulfill the approved amount, or the explicit zero-refund closure is confirmed.

The settlement shows the next payment or completion action. If you record a new receipt after approval, the settlement shows the amount that needs review. Open **Settlement corrections** to void the settlement and then **Prepare replacement settlement**. The replacement reviews current receipts and counts money already refunded. Re-enter any deductions and credits you want to use. Use the settlement correction link on a captured receipt, or start at the completed settlement when correcting a refund it authorized.

Delete a draft deduction/credit/source only through its matching action and confirmation. Find voided payments in **Voided payment history** on the deposit account. Use void and replacement actions to correct approved or financial records. Money already refunded remains recorded after voiding a settlement. A later receipt or negative reconciliation value needs explicit review. A zero balance alone does not close a settlement.

After voiding or replacing a payment or settlement, use the confirmation to check the current balance and open the next available correction. Use **Deposit activity** to follow payments, settlement changes and replacements.

On a settlement, open **Preview deposit statement** to review the lease dates, move-out date, version timestamp, and itemized activity. Choose which evidence references to print under their deductions. Receipts outside the approval are listed separately. Use your browser to print or save a PDF.

## Owner-reported rent

1. Open **Owner reports → Record owner rent report** for the specific client owner, Lease and received-payment context.
2. Record amount, **Received on** date, payment method, reporter and evidence. The report time is recorded automatically when you save, including replacement reports; editing a pending report keeps its original report time. Pending claims do not increase received income.
3. Edit a pending report or reject it with an explanation when appropriate.
4. To verify, compare source evidence with Finance receipts. Explicitly adopt one compatible existing receipt or create one through verification with reviewed allocations.
5. Review both report and ledger changes if a conflict appears. Verify the final Finance record is counted once.

A verified report can retain historical verification even if its linked receipt is later voided; inspect that receipt's current state. Use ordinary Finance receipts for self-owned property money rather than inventing a client-owner report.

Open **More filters** in Owner-reported rent to filter by supporting evidence or an active or voided linked receipt. Report status and received dates can be combined with these filters.

## Reports

Money opens **Income & expenses** in the **Reports** tab for this month to date. Choose **Last month**, **Year to date**, or enter a custom inclusive range. Select a property to narrow the results. Choosing **Custom** opens the dates under **More filters**. Use the same panel to include all retained, active, or archived properties.

- **Income & expenses** shows rent and late-fee receipts separately, expenses paid, expense refunds, net expenses, and operating receipts less net expenses. Open a total or a property row amount to see its contributing records. Combined payments contribute the rent and fee portions to their own categories. Choose **Operating receipts** in the **Report** dropdown, or open it from Home, to list rent and late-fee receipts for the selected filters. Choose **Back to Income & expenses** to see expenses for those same filters.
- **Security deposits** shows deposit receipts, refunds, and settlement activity for the period. **Current deposit obligations** reconcile funds across all recorded dates. Open **View deposit accounts** to see the property, rental, lease dates and any recorded reason for review.
- **Outstanding balances** shows rent already due and unpaid assessed late fees, including partial balances. The lists show when they were read. Open an amount for payment detail, waivers, or other follow-up.

Under **Home → Needs action**, an overdue rent row shows **Overdue rent**, **Unpaid late fees**, and **Total due** for the same period. Use **Review late fee** to open the fee record or **Record late-fee payment** there to record a payment already received. A fee with no matching overdue rent row appears separately. Payments and waivers reduce the balance shown on Home.

The Home **Money snapshot** shows operating receipts, net expenses, and current security deposit obligations. Choose **Operating receipts**, **Net expenses**, or **Security deposit obligations** in the **Report** dropdown to open the same view as its Home tile. The dates filter receipts and expenses. The deposit obligations view shows a current balance across all recorded dates. Opening a figure carries its property scope and period into Reports. Use **View reports** to open the summary. Refresh a changed or expired view to get current totals.

Amounts describe recorded property activity. Owner statements, management fees, payouts, and bank reconciliation have their own workflows as those capabilities become available.
