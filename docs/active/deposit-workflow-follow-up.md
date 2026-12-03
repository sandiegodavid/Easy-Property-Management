# Security deposit workflow follow-up

The [implementation checkpoint](deposit-workflow-remediation-checkpoint.md#settlement-review-and-workflow-follow-up) records the delivered changes and validation. The [operator manual](../../manual/money.md#security-deposits-and-settlement) walks through the resulting workflow. The [Finance guide](../modules/finance.md#security-deposits) describes the existing financial rules.

The approval change comparison, correction confirmations, and printable statement refinements are delivered. See the [approval, corrections, and statements checkpoint](deposit-workflow-remediation-checkpoint.md#approval-changes-correction-confirmations-and-statements) for scope and verification.

Saved settlement commands retain the response shape recorded at commit. The [startup recovery checkpoint](deposit-workflow-remediation-checkpoint.md#retained-settlement-command-receipts) describes the restored support for earlier receipts.

Contextual settlement form hints and next-step instructions are delivered. [Guidance checkpoint](deposit-workflow-remediation-checkpoint.md#contextual-settlement-guidance)

Home includes deposit work in the shared queue and count. See the [Home queue checkpoint](deposit-workflow-remediation-checkpoint.md#shared-home-queue).

See the [December 5 audit follow-up](deposit-workflow-audit-follow-up.md) for remaining issues after this delivery.

## 1. Settlement setup and approval

| Improvement | Scope and acceptance |
| --- | --- |
| Set up a settlement in context | Show the property, rental, lease and recorded move-out date above the form. Put the operator-entered **Settlement deadline** and its source or rule notes together. Explain early settlement and early deadline exceptions beside their confirmations. Preserve reasons on resume. |
| Review the whole settlement in one place | Put the recorded deadline beside **Received + credits − deductions = proposed refund**. Show the receipts included, money already refunded and expected amount still to pay. Show what changed when a receipt, credit, deduction, refund or deadline is updated. Keep approval, refund recording and completion as separate actions. |
| Make all approval blockers actionable | Evidence blockers already identify the deduction. Add a single summary that links to those rows and distinguishes other Finance blockers, such as deductions exceeding available money, prior refunds exceeding the proposal, exceptional timing, or required zero-dollar confirmation. Preserve entered work on a stale read and identify the changed fact after refresh. |
| Align the queue with settlement readiness | Give drafts with evidence blockers an explicit evidence-review next step. When new receipts require replacement, make the queue, account and settlement explain the same reconciliation step and whether an approved refund action is still available under the existing rules. |
| Finish the evidence handoff | Link a deduction’s expense, rent period, inspection report or reviewed comparison directly. Show whether it is current, historically reviewed, or a frozen approval snapshot. Put upload, link, review and correction beside that deduction and put remove or archive under lower-emphasis controls. Keep file availability and source eligibility messages distinct. |
| Improve deduction and credit editing | Lead each row with description, amount and evidence status. Let operators recover the exact row after editing or uploading. Present optional interest inputs as a dollar principal, annual percentage and date range. Show the calculation and applied amount together while preserving exact rounding and explicit overrides. |
| Explain post-approval changes | Separate frozen approval totals and captured receipt membership from later receipts, active refunds and any reconciliation balance. Keep the reason and direct correction path visible even after completion. |

[Settlement and evidence UI](../../application/apps/web/src/workflows/money-records.tsx) · [Approval rules](../../application/apps/server/app/modules/finance/application/deposit_service.py)

## 2. Receipt and refund validation and confirmations

| Improvement | Scope and acceptance |
| --- | --- |
| Make the payment context compact | Show property, rental, lease and the relevant balance without the generic account facts block. Use one consistent set of labels for money received, money already refunded, and the effect of the current entry. Keep named choices first and retain editable dates and amount suggestions. |
| Explain missing inputs at Save | Give one short reason next to Save for an invalid amount or date, a missing required recipient, a refund above the approved balance, or an unconfirmed exception. Show amount guidance while editing and avoid presenting partial input as a failed submission. Leave final validation to Finance. |
| Show exceptions where they apply | Put a timing reason beside the date, an overage reason beside the amount, and archived-party or recipient-override reasons beside the selected name. Identify the selected person’s role and group common choices separately from search. Preserve permitted historical and replacement paths. |
| Compare likely duplicates side by side | Show the draft and each recorded candidate with amount, date, person and reference. Open the specific recorded payment from the comparison. Keep explicit **Record separate payment** confirmation. A changed payment identity already invalidates that confirmation. |
| Finish saved results | Use outcome-specific titles such as **Deposit received**, **Refund recorded**, and **Refund voided**. Show the committed amount, date and person, then the freshly read balance. Provide one contextual return and the permitted next action. Keep a failed balance read distinct from a successful save. |
| Clarify stale or interrupted attempts | Name the balance, recipient or source that changed and retain entered values. Keep **Check submission** available for an unknown result and surface the original committed result before offering another payment. |

[Payment forms](../../application/apps/web/src/workflows/deposit-context.tsx) · [Saved results](../../application/apps/web/src/workflows/saved-command.tsx)

## 3. Corrections and activity history

| Improvement | Scope and acceptance |
| --- | --- |
| Preview each correction | Show the original payment, the before-and-after recorded balance, and the affected settlement. Explain the required correction order for captured receipts or refunds authorized by a completed settlement. Keep an explicit reason and confirmation. |
| Make replacements traceable | Add direct original and replacement links for receipt and refund records as well as settlements. Show the current record and why another replacement is unavailable. Carry forward only supported fields; distinguish approvals, evidence and reasons that must be reviewed again. |
| Consolidate history | Put recorded receipts, refunds, approvals, completions, voids and replacements in a date-ordered account timeline. Clearly identify historical authorizations, active account-wide refunds, and archived evidence. Keep voided history reachable without mixing it into ordinary activity. |
| Close the correction loop | After a void or replacement, show the recorded effect and direct the operator to the balance or settlement that needs review. Existing recorded refunds remain visible through settlement replacement. |

[Deposit activity and correction actions](../../application/apps/web/src/workflows/money-records.tsx)

## 4. Account setup, queue filters and lease entry points

| Improvement | Scope and acceptance |
| --- | --- |
| Start account setup with a named lease | From Money, find a lease by property, home or suite, tenant and dates. Show the selected term and agreed deposit before creating the account. Offer the existing account when present and explain the distinction between an optional account and an agreed zero deposit. |
| Make lease context consistent | Show the same deposit state in Lease terms, Move-out and Money. Give each context one prominent destination, distinguish no account from an unavailable read, and identify the original term snapshot when current terms differ. Link supporting inspections from move-out where relevant. |
| Simplify queue filters | Keep **Next step** and property visible. Limit rental choices to the selected property and clear an incompatible selection. Put less-used filters under **More filters**, show the active count, and offer **Clear filters**. Distinguish the queue’s **Needs review** group from the existing **Unresolved deposit balance** filter. |
| Add practical deadline views | Offer **Overdue**, **Due today** and **Due soon** from recorded dates. Keep undated accounts accessible. Use the property-local day, server counts and a stable order across pages. Preserve focus and filters on return. |

[Current queue](../../application/apps/web/src/workflows/deposit-queue.tsx) · [Lease entry points](../../application/apps/web/src/workflows/leasing.tsx)

## 5. Home, reporting and operator statements

| Improvement | Scope and acceptance |
| --- | --- |
| Surface deposit work on Home | Add source-linked work for recorded deadlines, refunds still due and required reconciliation. Deduplicate queued work for the same settlement and use property-local dates and shared Home freshness rules. Treat a missing deadline as an information gap when appropriate. |
| Improve reporting drill-downs | Identify accounts by property, rental and lease. Explain which figures are period activity and which are current obligations across all dates. Replace generic review flags with a reason and an appropriate record link. Preserve report period, scope, page and archived-property selection on return. |
| Offer a printable statement | Provide an operator-reviewed preview with receipts, credits, itemized deductions, actual refunds, the remaining balance, and selected evidence references. Identify draft, approved or corrected versions. Start with print or download. Delivery, disclosure permissions and legal templates require their own design. |

[Deposit reporting](../../application/apps/web/src/workflows/money-reporting.tsx) · [Finance reporting semantics](../modules/finance.md#reporting-semantics)

## Suggested order and acceptance

Start with the unified settlement review and queue alignment. Follow with payment validation and saved results, then correction history and account entry points. Bring the resulting facts into Home and reporting. A printable statement can follow once the approved and corrected record presentations are stable.

| Area | Focused acceptance checks |
| --- | --- |
| Settlement review | Missing, unavailable and ineligible evidence, explicitly reviewed historical sources, changed evidence or deadline, negative proposal, prior refunds exceeding the proposal, zero-dollar closure and a late receipt after approval. |
| Payment and corrections | Partial and exact payments, overages, archived and out-of-role people, property-local dates around midnight, edited duplicate confirmation, two-tab changes, lost response and exactly one committed write. Rejected writes preserve current financial and evidence state. |
| Queue and navigation | Multiple rentals, no account and zero deposit, unavailable reads and retry, keyboard and narrow layout, combined filters, stable counts and pagination, and return scroll and focus. |
| Reporting and Home | Period activity versus current obligations, corrected and archived records, precedence and deduplication for reminders, matching amounts, and bounded reads without per-card network calls. |
| Persistence | For any later storage change, verify schema and audit lineage, transaction rollback and backup/restore with captured receipts, evidence, voids and replacements. |

Keep payment recording, approval, refunds, and completion as distinct operator actions. Statutory deadline calculation, automatic deductions, payment initiation and deposit custody changes are separate product decisions.
