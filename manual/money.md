# Money

[Manual contents](README.md)

**Money** separates Rent, Late fees, Expenses, Deposits, Scheduled checks, Owner reports, Expense categories and Reports. Check Property/Lease filters before entering anything. The app records external activity; it does not move money or connect to a bank account.

On a property-filtered Rent periods or Expenses list, use **Clear filters** to reset the property and the other list filters.

Property groups appear alphabetically. Each rent status list shows up to three periods at a time and has its own page controls. Paging through Upcoming keeps Overdue on its current page. Rent periods show overdue and upcoming work before paid history. Other paged property groups show up to three records at a time, generally starting with the newest date.

Common filters stay visible. Where **More filters** is available, its count shows how many of those filters are applied, even when the section is closed.

From a property's **Money** tab, choose a period and select **View transactions** to see rent periods with those due dates. Select a linked total in the summary, such as **Rent received**, to see the records that contributed to that number using the report's date basis.

From an owner's **Money** tab, **View transactions** opens **Money → Owner reports** for that owner with the same dates in **Received from** and **Received to**.

## Set up rent expectations

Choose **Update rent schedule** on Lease Details or lease-scoped Rent to fill the ordinary billing window. A payment form without recorded rent offers the same action. If the lease started before tracking began, use **Review schedule options** to choose a starting period. If the update could not be confirmed, retry it to check the original result.

1. Execute/review the Lease and select its applicable term.
2. Open **Set up rent schedule** or **Extend rent schedule** from the Lease, or **Rent → Synchronize rent schedule**.
3. Preview the schedule. Check the anchor, due dates, covered periods, prorated first/final amounts and property time zone.
4. Confirm the exact reviewed schedule. Changed inputs require another preview; responsibility overrides require their own reason/confirmation.
5. Save synchronization, then inspect Expected, Money received and Still due.

If a proposed schedule overlaps recorded rent, use **Review before synchronizing** to see the affected periods, payments already received, and any linked prepaid checks. Open those records to review or correct them, then preview the schedule again.

**Money → Rent** shows each covered period, payment status, and any amount still due. Office suite names distinguish periods within the same property. Open a period to review applied payments and the linked prepaid check. **More actions** contains payment-timing review and the option to void the rent charge. To find voided charges, choose **Voided** under **Payment status**.

Use **Rent timing** to narrow the list to **Overdue** or **Due today**. Timing uses each property's local date. For an overdue period, open **Rent follow-up** to review related work, create a task, or log a conversation. Completing a task leaves the rent balance unchanged. If you know the date or amount of a payment, open **Find a payment** and choose the matching receipt.

Future lease changes do not rewrite old expectations. Review changed terms and synchronize explicitly. Use **Void rent expectation** only when appropriate; inspect payment allocations before correcting obligations. **Review rent timeliness** records mark-missed/clear-missed decisions with dates/reasons and does not make a legal determination.

## Record actual rent received

1. Open the rent period and choose **Record payment**. Its still-due amount and allocation are filled in for you.
2. Confirm the amount in USD dollars, **Received on** date and payment method. The date starts at today in the property's time zone; change it for a different payment date.
3. For a partial payment, change the amount. The prefilled allocation follows it up to that period's balance. Editing an allocation directly or adding a period switches to manual allocations. Resumed forms preserve their saved allocations. To cover more periods, check their boxes and adjust the amounts, or use **Allocate remaining…** when offered. You can save an unfinished form before the totals match. Allocate the complete payment or choose **Keep remaining as tenant credit**. You can also keep the entire receipt as credit by leaving all rent periods unselected.
4. Review any matching receipts before confirming a separate payment. The candidate link opens in a new tab so the entered payment stays in place. Review the projected balance on each selected period. If no eligible period can take the remainder, review the schedule before recording the payment.
5. Save and review the amount, received date, method, and balance after this payment. Choose **View receipt** to see the saved record, **View rent due** to open a single affected period, or **Back to rent** to return to the lease's rent list. **Record another payment** opens a new form.

“Automatic bank payment” describes an arrangement outside the app; it does not authorize a debit. A prior receipt may suggest an editable method. Optional method descriptions, references and notes are under **Additional details**. Enter only safe masked references, such as `Check •••• 9182`, not raw bank/account/check identifiers. Other payment method requires an explanation.

An early payment actually received and allocated to a future expectation is received money. A scheduled undeposited check is not.

### Apply tenant credit or adjust rent

Use **Apply tenant credit** from Lease Details, the lease's Rent page, or a receipt confirmation that shows a retained balance. Add the periods to cover, enter a dollar amount for each, and review the receipts used and credit left. The application date must be on or after the source receipt date. A receipt that already funded a period cannot be applied to it again. Income continues to use the original receipt date.

Use **Record rent adjustment** on a rent period for a concession, other credit, or one-off charge. Enter the amount, effective date and reason, and review the resulting balance. The effective date can be today or earlier in the property's time zone. Use **Void rent adjustment** to correct an entry. If payments already cover a charge that you want to void, review the linked payments first.

### Correct a receipt

**Money → Rent → Rent periods** includes paid, overdue, and upcoming periods. Open a period and choose **View receipt** under **Applied payments**. Open **Payment and timing history** to find a voided receipt. A replacement receipt also links to the original payment.

Open the receipt and choose **Correct payment**. The void form shows how much will be removed from each affected rent period. Enter the reason and confirm, then choose **Record replacement** from the confirmation if you need to record the corrected payment. If another window changed the ledger, review the latest facts while retaining your input. If the submission outcome is unknown, choose **Check submission** before entering another receipt.

For a check or bank payment returned unpaid, choose **Record bank return** and check the periods that will reopen. Return a deposited prepaid check from its check record. A combined payment keeps the linked late-fee receipt accessible for separate review. Use **Check submission** after an interrupted adjustment, credit application, or bank return.

The original and replacement receipts link to each other. A receipt can also link to its prepaid check, verified owner report, or the late-fee portion of a combined payment. Use **Printable receipt** to print a copy. In Lease Details, use **Rent statement** to choose a range of rent due dates and print itemized rent, adjustments, active allocations, and current balances. The statement distinguishes credit application dates from receipt dates and identifies returned payments in history.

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

### Review, waive or void a charge

- With write access, opening **Manage late fees**, **Rent due** or the first
  **Money → Late fees** page checks for eligible charges under confirmed rules.
  The page shows whether the check completed and how many fees were assessed.
  Select **Retry check** after an incomplete check. Saved fees remain visible.
  Automatic assessment can skip a
  period because of a processing payment, a waiver, or a rent payment correction.
- Review a saved charge in **Assessed late fees**, **Rent due** or **Money →
  Late fees**. The calculation is frozen at assessment. **Source drift warning**
  means new or corrected rent receipts may warrant review. Leave the charge in
  place, choose **Waive** to reduce or forgive the unpaid balance, or choose
  **Void assessment** to remove an eligible charge assessed in error. Voiding is
  final. The assessment stays in history and automatic assessment skips the rent
  period. Waiver and void actions require a reason. Existing allocations or payment
  reservations can block voiding.
- To pause automatic fees across the lease, choose **Waive late fees at lease
  level** under **Automatic assessment & lease-level waiver**. You can also
  request waiver of all currently unpaid fees in the same operation. A processing
  reservation can block that bulk waiver. **Resume auto-assessment** requires a
  reason and resumes future assessment without charging waived days.
- **Money → Late fees** lets you filter by named property, lease and **Payment status**.
  From owner-scoped Money, select a property or lease or explicitly open the workspace queue.
  The default list excludes voided assessments. Select **Voided** under
  **Payment status** to see them.
  Use **View late-fee activity** from a lease or policy to open the relevant
  filtered list.

### Record a payment and inspect reporting

Choose **Record late-fee payment** for fee-only money, or select **Include
assessed late fees** in **Record rent receipt** for a single payment covering
both. Enter the date the payment was received. If it covers several fees on the
lease, add each fee and its allocation. Review the rent and fee subtotals, then
check **I confirm the split between rent and late fees** to enable **Save combined
payment**. If you change an allocation, confirm the split again.
The confirmation shows how much was applied to rent and late fees, the total received, and links to both receipts. For corrections, open the fee receipt, void with a reason and choose **Record replacement late-fee payment**. Review the previous receipt date and allocations before saving. A linked rent receipt has its own correction action.
**Reports → Income & expenses → Late fees received** drills into fee receipts separately from rent.

### Check nightly status in hosted workspaces

When nightly assessment is enabled, **Money → Late fees** shows the latest
recorded attempt. If it failed, timed out or is unavailable, review the eligible
periods through the usual workflow. **Settings → Data and backup** shows backup
health separately.

## Scheduled prepaid checks

In **Money → Scheduled checks**, look under **Ready to deposit** and **Needs review** for current work. Future-dated checks appear under **Upcoming**. Deposited, returned, voided, and replaced checks appear under **Check history**. The queue shows checks whose printed date has arrived first. Use **Next results** when more checks are available. Open a check and choose **View rent due** to see the rent period and its balance.

Open **More filters** to choose a payer by name. For a property with several rentals, choose the property first, then select a home, unit, or suite. The **Rent period** filter lists periods with recorded checks in that scope. **Clear filters** resets the list and keeps the selected lease when opening from a lease.

1. Schedule one check for exactly one full eligible rent-expectation period and a payer who qualifies on the property's local date. Choose **Load more rent periods** if the period is on a later page.
2. Verify its future deposit date and reminder. Scheduling is not receipt of rent.
3. Once the check is eligible and you have deposited it at the bank, choose **Deposit prepaid check** to record a new receipt, or **Link existing receipt** and confirm it came from this check. Compare the recorded date and masked reference in the review. If they differ, open the receipt and correct it before linking. The deposit date must match the existing receipt date.
4. If it is returned, **Return prepaid check**; inspect the linked receipt's reversal and reopened balance.
5. Void an unused instrument or **Replace prepaid check** using the permitted predecessor state. Keep lineage/history rather than duplicating a scheduled instrument.

Depositing here records your external action; the app does not deposit funds at a bank.

When a payment or rent change blocks deposit, the reminder links to the check and Home and Task detail explain what needs review.

When **Record payment** warns that a selected rent period has a scheduled check, open **View prepaid check** if the payment came from that check. If rent was paid another way, continue recording the payment.

## Paid expenses, refunds and categories

**Money → Expenses** shows active expenses by default. Choose **Voided** under **Record status** to see voided expenses.
Search for a property by name. Open **More filters** to select a rental, provider, or payer by name, or to filter by evidence. Choosing another property clears the previous rental. To see expenses you paid yourself, use **Paid by → Local operator**.

1. Open **Expenses → Record paid expense**.
2. Select the property and an optional rental. **Paid on** starts with today in the property’s time zone. Enter the amount and select a category, a payee, and who paid. You can choose an owner who owned the property on the paid date. To add a category or provider, use its setup button and choose **Return to expense draft** after saving.
3. Record only confirmed paid spending. A quote, estimate or unpaid invoice is not an expense. If possible duplicates appear, review the links. Choose **Record separately** only for a separate payment, then save. Changes to the payment details or new matching expenses require another review.
4. Save, then attach evidence. A failed evidence upload leaves the paid expense recorded; retry only that upload.
5. Use **Edit expense context** to update notes or correct the category. Select an active category and give the reason for the correction. Use void and replacement when correcting the financial record itself.

Record each refund with its received date and amount. Review **Refund impact** for the current and resulting balance. Confirm a separate refund when another refund on the same expense matches its date and amount. **View refund in Reports** opens the refund’s reporting date for that property. The Expenses list includes lifetime refunds in each net amount. Reports include refunds received during the selected period.

Void an incorrect refund through its own action. An expense with active refunds can be voided after its refunds are voided. Use the replacement link in the correction history to open a correction already recorded. On the replacement, open **Link evidence from the original expense** to reuse an available file. The original association stays in history.

Use **Expense categories** to create, edit, archive, or restore classifications. Check the linked expense count before archiving. Existing expenses keep their classification. If a newer active category uses the same name, rename that category before restoring the older one.

## Security deposits and settlement

In **Money → Deposits**, accounts are grouped by what needs to happen next. Each card shows the property, rental, lease dates, amount relevant to the next step, and recorded deadline if available. Use **Next step** and **Property** to narrow the queue. Open **More filters** to choose a rental by name or find overdue, due-today, and upcoming deadlines. Home includes actionable deposits in **Needs action** and future deposit deadlines in **Upcoming**. Open the row to continue in the deposit account or settlement. Unresolved obligations on archived properties remain available.

From owner money, choose a property to see its whole-property deposit queue. Use **Back to owner money** to return or **Open workspace deposits** to see the workspace queue. Use **Next page** to see more cards in a group and **Next results** to fetch the next set of accounts. If the queue changes while paging, choose **Restart with these filters** to refresh it from the beginning.

Open the **Deposit account** from the lease or from **Money → Deposits** to see the agreed deposit, recorded receipts, and any difference.

Use **Record deposit receipt** while part of the agreed deposit is still due. When recorded receipts equal the agreed amount, the account shows **Deposit fully received**. If you receive another payment after that, choose **More deposit actions → Record extra deposit payment** and confirm the overage with a reason.

1. Set up the account from the lease term if it does not exist. From Money, find the lease by property, rental, or tenant. Review its dates and agreed deposit, or open the existing account if one is already set up.
2. Choose who paid and who received the deposit, then enter the date and actual amount. The date starts at today in the property’s time zone. The amount field previews what will still be due or how much the payment exceeds the agreed deposit.
3. After recording move-out, open the deposit account from **Move-out recorded** and select **Prepare deposit settlement**. If a settlement already exists, the move-out section opens it directly. Use the timing confirmation and reason when preparing before the normal move-out step. After move-out, keep working in the same draft. The saved draft shows where to review the proposed refund and add deductions, credits, or evidence.
4. Add/edit/delete draft deductions and credits. For each deduction, enter the operator-reviewed amount and attach files or choose a named inspection observation, inspection comparison, rent period, or paid expense. Preview and confirm the chosen record before attaching it.
5. Enter the settlement deadline and its source or rule notes. Before approval, review the included receipts, credits and deductions, the proposed refund, and any money already refunded.
6. Use **Next step** on the settlement to see what needs attention. Evidence blockers link to the affected deduction, where you can compare the entered amount with current rent or expense evidence. With no recorded receipts, confirm that separately before approving. If the proposal changed while the approval form was open, compare what changed, choose **Use latest proposal**, then confirm approval again. Approval freezes the reviewed amounts, evidence and receipt membership. Send any refund separately, then record the actual payment.
7. Choose the refund recipient, then enter the amount and date of the actual refund. The amount field previews the remaining refund. The confirmation shows the current refund balance and offers **Complete deposit settlement** once the recorded payments match the approved amount.
8. **Complete deposit settlement** after actual refunds exactly fulfill the approved amount, or confirm that no refund is due. An older completion link shows the current blocker and next step if the account has changed.

The settlement shows the next payment or completion action. If you record a new receipt after approval, the settlement shows the amount that needs review. Open **Settlement corrections** to void the settlement and review the current receipts in a new settlement. Use **Prepare replacement settlement** to link the correction when useful, or explain it with the void reason and settlement notes. The replacement preview shows current receipts and money already refunded. Select any deductions, credits, and eligible evidence to copy into the new draft, then review and approve the replacement separately. If a move-out correction is blocked, open the specific records listed on the lease. Keep accurate payments in place. Use the settlement correction link on a captured receipt. When a completed settlement counted a refund, void that settlement before correcting the refund.

Delete a draft deduction/credit/source only through its matching action and confirmation. Find voided payments in **Voided payment history** on the deposit account. Use void and replacement actions to correct approved or financial records. Money already refunded remains recorded after voiding a settlement. A later receipt or negative reconciliation value needs explicit review. A zero balance alone does not close a settlement.

After voiding or replacing a payment or settlement, use the confirmation to check the current balance and open the next available correction. Use **Deposit activity** to follow payments, settlement changes and replacements.

On a settlement, open **Preview deposit statement**. The statement identifies the lease parties and settlement reference. It separates the calculation recorded at approval from account activity as of the displayed time. Account activity lists current refunds, who received them, which settlement authorized them, and any receipts outside this approval. Choose which evidence references to print under their deductions. Use your browser to print or save a PDF.

## Owner-reported rent

1. Open **Owner reports → Record owner rent report** for the specific client owner, Lease and received-payment context.
2. Record amount, **Received on** date, payment method, reporter and evidence. The report time is recorded automatically when you save, including replacement reports; editing a pending report keeps its original report time. Pending claims do not increase received income.
3. Edit a pending report or reject it with an explanation when appropriate.
4. To verify, compare source evidence with Finance receipts. Explicitly adopt one compatible existing receipt or create one through verification with reviewed allocations.
5. Review both report and ledger changes if a conflict appears. Verify the final Finance record is counted once.

A verified report can retain historical verification even if its linked receipt is later voided; inspect that receipt's current state. Use ordinary Finance receipts for self-owned property money rather than inventing a client-owner report.

Open **More filters** in Owner-reported rent to filter by supporting evidence or an active or voided linked receipt. Report status and received dates can be combined with these filters.

## Reports

Open **Money → Reports** to see **Income & expenses** for this month to date. Choose **Last month**, **Year to date**, or enter a custom inclusive range. Presets use your device’s calendar. Transactions use the property’s business dates. Search by property name if you don’t see a property in the list. Choosing **Custom** opens the dates under **More filters**, and the applied period is shown beside the results. For income and deposit reports, use **More filters** to include all retained, active, or archived properties. Whole-property totals include all recorded activity for the property, including when you arrive from an owner or lease.

- **Income & expenses** shows rent and late-fee receipts separately, expenses paid, expense refunds, net expenses, and operating receipts less net expenses. Open a total or a property row amount to see its contributing records. Combined payments contribute the rent and fee portions to their own categories. Choose **Operating receipts** in the **Report** dropdown, or open it from Home, to list rent and late-fee receipts for the selected filters. Choose **Back to Income & expenses** to see expenses for those same filters.
- **Security deposits** shows deposit receipts, refunds, and settlement activity for the period. **Current deposit obligations** reconcile funds across all recorded dates. Open the accounts for a property, funds held, approved refunds awaiting payment, negative balances, or unresolved accounts. A partially paid approved refund shows the amount still due.
- **Outstanding balances** shows rent already due and unpaid assessed late fees, including partial balances. Totals cover all matching records, including archived property history. Choose **Rent due today** or **Overdue rent** to filter the rent list, then open a balance to review the original rent period or fee assessment. The totals and the two record lists show when they were read.

Under **Home → Needs action**, an overdue rent row shows **Overdue rent**, **Unpaid late fees**, and **Total due** for the same period. Use **Review late fee** to open the fee record or **Record late-fee payment** there to record a payment already received. A fee with no matching overdue rent row appears separately. Payments and waivers reduce the balance shown on Home.

The Home **Money snapshot** shows operating receipts, net expenses, and current security deposit obligations. Choose **Operating receipts**, **Net expenses**, or **Security deposit obligations** under **Money snapshot shortcuts** to open the same view as its Home tile. The dates filter receipts and expenses. The deposit obligations view shows a current balance across all recorded dates. Opening a figure carries its property scope and period into Reports. Use **View reports** to open the summary. If a read fails, retry the same report. When the source records have changed, restart the view with the same filters to see updated figures.

Amounts describe recorded property activity. Owner statements, management fees, payouts, and bank reconciliation have their own workflows as those capabilities become available.

On a signed renewal, at least one responsible tenant or business signatory must continue from the end of the prior tenancy to the start of the renewal. Otherwise, settle the prior deposit separately. To void a renewal with an active carryover, reverse the transfer first.

**Renewal money review → Carry over prior deposit** moves the held amount to the renewal deposit account. The transfer appears on both accounts and in the current deposit obligation report. Cash receipts and refunds keep their original amounts.

To correct a carryover, open **Deposit carryovers** on the renewal deposit account and choose **Void carryover**. Enter a reason and confirm the reversal. If the renewal has an approved settlement, refund, or further carryover, correct those records first. When the original deposit check was returned by the bank, record the return on the original account after voiding the carryover. Use the bank’s actual return date.

### Lease proration and deposit suggestions

In a rent schedule preview, review the applied method and the covered dates. **Actual days in the billing period** charges for the fraction of the normal interval. **30-day month** uses a denominator of 30 for partial monthly periods and caps a partial charge at the regular rent. **No proration — charge full period** charges the regular rent for the first covered portion even when it is partial. A later extension may add covered dates without another charge. Rent preview shows those dates as coverage only.

When preparing a deposit settlement, review any deadline or clause reference suggested from the lease. The deadline starts from the recorded first vacant day and uses the days recorded on the lease term linked to the account. Change or clear the suggested values as needed. For an interest credit, **Use lease rate** fills the suggested rate. Enter and review the remaining calculator inputs, or record a reviewed amount directly.
