# Deposit workflow checkpoint

[Workflow design](deposit-workflow-remediation.md) · [Operator instructions](../../manual/money.md#security-deposits-and-settlement) · [Remaining improvements](deposit-workflow-follow-up.md)

| Area | Delivered |
| --- | --- |
| Deposit account and move-out | The account shows named property and lease context, collection shortfall or overage, settlement state, and the action appropriate to the current balance. Move-out opens the account or its current settlement, offers account setup if needed, and provides retry on an unavailable read. Returning to the lease restores focus to the move-out link. |
| Deposit payments | Receipt and refund dates default to the property's effective local date. Refunds use named recipient selection, show recorded deposit payers first, and offer the remaining approved amount. Saved payments show the current balance. A fully refunded approval offers the separate completion form. |
| Settlement review | The detail shows the draft calculation or approved amounts, recorded refunds, the remaining refund, and receipts added after approval. Draft credit and deduction actions sit beside the corresponding sections. Deduction rows indicate whether evidence has been recorded. |
| Corrections | The account shows current activity in date order and keeps voided payments under a separate disclosure. Void forms explain their balance effects. A voided settlement continues to show money already refunded. |

The existing Finance rules continue to govern eligibility overrides, evidence, refund limits, zero-refund confirmation, and corrections.

## Contextual settlement guidance

- Preparation and edit forms explain the deadline and its source. Early preparation and deadline exceptions have field-level guidance. Deduction and credit forms explain what the entries represent, and the refund form explains which date to enter.
- The settlement shows a next step for its current state. Approval blockers lead back to the affected deduction. Approval, sending and recording the refund, completing the settlement, and printing the statement have distinct instructions.
- Saved drafts and deductions lead back to the settlement to finish review or add evidence. Approval and completion confirmations explain what to do after saving.
- Seven focused Playwright tests passed, covering accessible field hints, evidence and approval, interest credits, partial refunds, zero-refund completion, and void and replacement. The tests used disposable workspaces.

### Fully received deposits

An account shows **Deposit fully received** when recorded receipts equal the agreed deposit. **Record deposit receipt** applies to a shortfall. Once the agreed amount is covered, **More deposit actions** offers **Record extra deposit payment** through the existing confirmation and reason for an overage. The focused Playwright settlement scenario passed, including the collection action, the fully received status, and the extra-payment form.

## Directory cards

Each account card uses the rental name as its heading and shows the lease start and last covered day or “Month-to-month,” plus the agreed deposit. The deposit directory response supplies this context using the lease and rental reads it already performs.

## Verification

Eight focused Playwright tests passed. They cover missing, unavailable, and existing move-out deposit records, Back navigation and focus from the lease and the filtered directory, duplicate payments, replacements, draft deductions and evidence, interest overrides, zero-dollar closure, and partial refunds through completion. The web package build and the frontend lint, format, and type checks also passed.

The directory-card follow-up passed two focused Playwright scenarios for a fixed-term suite and a month-to-month home, including the fixed term’s last covered day. The focused demo test passed against all nine seeded deposit accounts in a disposable workspace. The deposit HTTP contract test, web build, frontend checks, and Python lint and format checks also passed.


## Settlement action readiness and correction handoff

- The account, settlement and refund confirmation share the refund and completion rules. An approved balance can lead to recording a refund. A fully fulfilled approval can lead to completion when no additional receipts need to be reviewed. A zero-dollar closure has its own confirmation wording.
- A captured receipt links to its settlement correction, and a refund tied to a completed settlement explains why correction starts at the settlement. Voiding preserves the original settlement and recorded refunds. The replacement form shows the original reason, deadline and previously approved refund, and links back to the original.
- Settlement replacement availability uses the current account and provides a retry when that read fails. After saving, the confirmation links to the voided or newly prepared settlement. Calculation and lifecycle commands still use Finance validation and the existing revision and recovery paths.

Six focused Playwright tests passed for move-out navigation, duplicate review, zero-dollar closure, partial refunds, captured-receipt correction, replacement retry and retained refunds. Three Finance tests passed for settlement state, completed-refund correction and HTTP response shape. The web package build, frontend checks, and Python lint and format checks passed.


## Deposit work queue

Money → Deposits groups accounts by the next step. Each card identifies the property, rental and lease, and displays the relevant amount, recorded settlement deadline and action. Finance derives the group, reason and amount from current receipts, refunds, settlement and lease facts. Counts cover the filtered result across pages. Within each group, earlier recorded deadlines sort first. The queue uses the existing three-card display per group and preserves filters, page and focus on return.

Four focused workspace Playwright tests and the seeded demo test passed. Coverage includes next-step transitions, the recorded deadline and due-today badge, three-card paging, filtered cursor counts, and return focus. Three focused Finance tests, the web build, frontend lint/format/type checks, and Python lint/format checks passed.


## Deposit payment form choices and balance preview

- Receipt forms put named lease tenants, previous payers and previous recipients above the payment fields. You remain the default recipient when recording a payment you received. Refund forms put recorded deposit payers and other named lease participants above the amount and date. Search remains available for other people and businesses.
- While typing a dollar amount, the receipt shows the balance still to collect or the amount of the overage. The refund shows the balance still due or the amount above the approval. The preview uses exact cents and is linked to the amount field. Current balances and amount suggestions remain visible before entry.
- Duplicate checks compare normalized amounts. Changing the payment amount, date, or payer/recipient requires a fresh confirmation when the edited payment matches a recorded one. Existing Finance validation governs the write.

Five focused Playwright tests passed. They cover named-first field order, exact-dollar partial and over-limit previews, duplicate review, receipt/refund replacements, zero-refund completion, and the settlement correction handoff. The web build and frontend lint, format, and type checks passed.


## Deduction evidence and approval readiness

The deduction source form lists named expenses, rent periods, inspection observations and inspection comparisons for the account’s property or lease. It excludes records from other rentals when the source has a specific rental, preserves historic-source review, and keeps preview and confirmation separate from saving.

Draft settlements and the approval form identify each deduction with missing, unavailable or ineligible evidence. Finance shares source eligibility checks with the approval command. An unavailable extra attachment can be shown without blocking approval when other eligible evidence supports the deduction. Archiving an association leaves the retained file and draft history available.

Four focused Playwright tests passed, covering named expense, rent period and inspection observation choices, unavailable-file presentation, stale expense eligibility, blocked approval, and approval after replacement. Five focused Finance tests passed, including actual file quarantine and the source preview query budget. The web build, frontend lint/format/type checks, and Python lint/format checks passed.

## Settlement review and workflow follow-up

- Settlement review shows the property, rental, move-out, deadline, proposed or approved refund, included receipts, payments already made, and remaining balance. Approval blockers point to affected deductions, and the queue gives blocked drafts a review step. Approved totals and captured receipts remain visible alongside later payments and reconciliation.
- Receipt and refund forms show payment context, named parties, balance effects, inline Save guidance, exception reasons, and a side-by-side duplicate check. Corrections show the original, balance effect, affected settlement, and replacement links. Deposit activity keeps payment and settlement events together, with voided payments available in a separate disclosure.
- Account setup from Money finds leases by property, rental, and tenant, checks for an existing account, and shows the agreed deposit. Queue filters include property-scoped rentals and recorded deadline presets. Lease terms and move-out link to the corresponding account or settlement.
- Home shows a bounded deposit work list with source links. Reports label deposit activity and current obligations and name each account by property, rental, and lease dates. A printable statement uses operator-selected evidence references and identifies the settlement version.
- Finance still validates every write. The read contracts add context and derived status without changing the database schema.

### Focused verification

| Area | Checks exercised |
| --- | --- |
| Approval and evidence | Exact interest review, named deduction sources, evidence eligibility and history, approval blocking, saved draft recovery, and zero-dollar completion |
| Payments and corrections | Named payer and recipient, duplicate confirmations, partial refunds, receipt/refund replacement lineage, and captured receipts after settlement correction |
| Navigation and presentation | Lease move-out handoff, queue deadlines and return focus, Home-to-queue navigation, named reporting drill-down, and print preview |
| Backend | Finance rules for deductions, receipts, refunds, approvals, corrections and deposit reporting |

Nine focused Playwright tests and 19 focused Finance tests passed. The web package build, contract check, frontend lint, formatting and type checks, and Python lint and formatting checks also passed.

## Approval changes, correction confirmations, and statements

- Approval compares the opened or last reviewed proposal with the latest read before sending an approval command. The comparison shows changed totals, dates, receipts, refunds, deductions, credits, and evidence. Accepting the latest proposal refreshes the displayed calculation and clears the approval checkbox. Finance continues to validate the revision, evidence, and totals in the write transaction.
- Receipt, refund, and settlement correction confirmations reload the recorded account balance and offer the applicable next action. Voided payments can lead to a replacement or to the affected settlement. Replacement confirmations show the recorded result and current balance. A balance read failure leaves the successful save visible and offers a read retry.
- Printable statements show lease dates, recorded move-out, and the approval or latest version timestamp in the property time zone. Selected evidence appears under its deduction. Receipts outside the approval have their own section and total, separate from the captured receipt list and approved refund.

Eight focused Playwright tests passed, including concurrent changes at approval, unavailable evidence, fresh confirmation, void and replacement handoffs, and statement content in print mode. Sixteen focused Finance tests, the web package build, contract reproducibility, frontend lint, formatting and type checks, and Python lint and formatting checks also passed.

## Shared Home queue

- The Home preview, live summary, and View all use the same Finance-backed deposit source on the Home capture. One account yields one row with its next step, property, rental, and relevant date or amount. The row links to the settlement when available and the deposit account otherwise.
- A future settlement deadline appears in Upcoming while it is the only reason to act. Refunds, completion, preparation, and reconciliation stay in Needs action when actionable. Unresolved obligations on archived properties stay visible with an Archived badge.
- Standalone undated tasks appear under Needs review, after actionable work. Due tasks, reminders, and follow-ups keep their existing priority. Explicit linked follow-ups under active issues or owner concerns count with their parent.
- Deposit balances, location, and revision are read together. Finance's draft evidence review is reused where it affects the next step. Each Home read reuses location names across its collections.

Seven focused Playwright cases passed across the packaged run and the linked-task rerun. They cover the shared count and drill-down, one-row paging, linked task deduplication, future deposit deadlines, and the existing Home latency gates. One hundred Home contract, composition and API tests passed, plus the archived-property refund regression and 16 focused Finance tests. Build, contracts, lint, formatting and type checks passed.

## Retained settlement command receipts

The settlement review release added lease, receipt and evidence context to the live view. Startup validation incorrectly required that context in earlier immutable command receipts. Finance now validates both recorded settlement shapes and can return the original receipt on an idempotent replay or command recovery. The current settlement view still requires the review context. Validation still checks receipt fingerprints, account scope, and correlated audit history. Existing settlement records and the database schema require no changes.

The corrected image initialized the workspace runtime on an isolated copy of Demo A. Ruff lint and formatting, frontend lint, formatting and type checking, and contract reproducibility passed. The Demo A deployment request skipped the smoke and UI suites.
