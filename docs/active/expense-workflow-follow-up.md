# Expense workflow follow-up

Proposed December 5, 2026 for FIN-002 and its Maintenance and Money handoffs. The [audit and verification matrix](../ui/expense-workflow-test-results-2026-12-05.md) distinguish reproduced defects, source findings, and checks still needed. Keep actual paid spending, separately dated refunds, evidence, and estimates as distinct records.

| Priority and batch | Improvement | Acceptance criteria |
| --- | --- | --- |
| P1 · Payment integrity | E1. Bind duplicate confirmation to the payment reviewed | Reset the decision and candidate list when property, payee identity, paid date, or normalized amount changes. Recheck fresh candidates at commit, including a payment created in another tab since review. Retain valid draft input and require a new decision on changed facts. |
| P1 · Payment integrity | E2. Make Maintenance record-and-link recoverable · [Implemented](#e2-implementation-checkpoint) | Use durable command receipts to recover the payment and link. After a lost expense response or failed link, identify the one committed expense, link directly to it, and continue linking after reload. Recover a lost link response independently. Keep payment inputs locked after the expense commits. Show a clear result for each step. |
| P1 · Payment integrity | E3. Review possible duplicate refunds | Compare separately recorded refunds on the same expense by date and amount. Show the matching records and require explicit acknowledgment for a distinct refund. Preserve original results on replay and keep the total capped by the original payment. |
| P1 · Record context | E4. Use the property's calendar | Default Paid on and Received on to the property's local today on Money and Maintenance. Follow property changes until manually edited. Preserve deliberate backdates, recovered values, and the original date when preparing a replacement. Explain invalid ranges before submit. |
| P1 · Record context | E5. Scope payer and archival choices | Offer client owners eligible on the paid date and You. Revalidate after property/date changes, with support for former and archived owners who were eligible historically. Distinguish showing archived choices from confirming a historical entry. Apply the same archived-reference rule across the form and service. |
| P1 · Record context | E6. Clear dependent filters reliably | Changing property clears the old suite before requesting records. Keep valid filters and per-property paging. Resolve deep-linked selections by name and let operators find properties beyond the first page. Make filter failures retryable, with a clear difference between unavailable choices and no matches. |
| P1 · Correcting records | E7. Show only available refund, void and replacement actions | Show the remaining refundable amount and why void is unavailable while refunds are active. For an already replaced expense or refund, link to the replacement. Give direct or stale entry points the same guidance and keep those cases recoverable. |
| P1 · Correcting records | E8. Show truthful, linked correction history | Show lifecycle badges separately from the record being viewed. Expose the reason and original/replacement links throughout expense and refund chains. Preview which reporting periods and associations are affected before confirming. Make direct context editing and operator actions agree for voided records. Keep the existing correction audit and immutable financial history. |
| P2 · Recording | E9. Keep the record-payment flow short and contextual | A known property or issue carries its eligible rental and context. Offer whole property and a named rental whenever both are meaningful. Keep merchant versus saved provider clear, use USD and field-level validation, collapse optional notes, and allow category/provider setup to return to the same draft with the new item selected. |
| P2 · Recording | E10. Make category changes and catalog actions clearer | Show the recorded category and reason only for an actual change. Give archive/restore context, linked expense counts, and an explanation when a newer active category prevents restoration. Match UI input ceilings to the API and preserve existing historical entries. |
| P2 · Refunds | E11. Show what a refund changes | Show paid, refunded, remaining refundable, and net amounts before and after the entered refund. Label the shortcut as the remaining balance. Give separate date and amount feedback for invalid entries. Confirm with the received date, amount, report period and direct link to the refund row. |
| P2 · Evidence | E12. Make evidence follow-through explicit | Keep a paid expense saved if attachment fails and retry the attachment alone. Show evidence by availability, archive association history on request, and allow a replacement to link relevant retained evidence with confirmation. Consider refund-specific evidence and reference context without treating a source document as a financial write. |
| P2 · Source records | E13. Make cross-record links useful | In Maintenance, search eligible expenses by date, amount and payee. Explain or exclude a different suite, a voided expense, and an already linked expense. Prefer an explicit link transfer to a replacement after review. Avoid an extra read per linked expense card by using a bounded summary or loading detail on demand. Give issue, provider, task and deposit-deduction links contextual labels, return navigation and retry where a source read fails. |
| P3 · Review | E14. Make lists and reports easier to reconcile | Keep property grouping and stable paging. Make description, refund status, net value and evidence availability easy to scan. Add an explicit refund-date path into Reports and preserve the date and scope when returning from a contribution. Explain that Expense list net is lifetime per record, while Reports subtract refunds received in the selected period. |
| P3 · Verification | E15. Repair and extend browser coverage | Update maintained selectors and fixtures for current Money and Maintenance forms. Verify recovery, no duplicate writes, filters beyond the first page, archived and former references, all correction states, report parity, and narrow keyboard flows. Confirm canceled/rejected writes leave no additional payment, report contribution, or association. Remove the unused earlier Expense form after checking callers. |

## Acceptance test matrix

| Area | Checks |
| --- | --- |
| Happy paths | Record as operator or eligible owner, merchant or provider, whole property or suite; use archived context deliberately; attach and archive evidence; edit classification and notes; refund partly and in full; void and replace both types of records; archive/restore a category; start from Maintenance and link an existing expense; navigate through report sources. |
| Invalid combinations | Future date in property zone, refund before payment or beyond balance, duplicate after form edits or a concurrent commit, former owner outside ownership period, stale or invalid scope, void with active refunds, replacement already recorded, ineligible Maintenance link, unavailable evidence. |
| Recovery and atomicity | Interrupt before/after payment, refund, evidence or link commit. Reload, reconcile immutable receipts and retry only the pending step. Reject changed payloads and stale revisions. Verify rollback and reporting after each failure. |
| Persistence and reads | Restore an encrypted backup containing payments, evidence, refunds, category history and link corrections. Check exact contribution totals across paid/refund periods, bounded and stable reads, filter reset, name availability, and long history. |
| Usability | Keyboard-only and narrow viewport for record, inline review, refund, correction and linked documents. Check validation announcements, contextual return and focus, and no silent empty state when a read fails. |

Bank feeds, payables, recurring expenses, and payment initiation have separate backlog scope. This follow-up improves recording and reconciliation of actual payments.


## E1 implementation checkpoint

Money and Maintenance now show the candidates for the current payment and clear the visible review and confirmation when its property, payee, paid date, or normalized amount changes. Finance binds the decision to the normalized payment identity, candidate preview, and match count and validates it inside the serialized write. A newly recorded match can require another decision even after preflight. Lost responses continue to reconcile the original command receipt. This checkpoint covers finding 1.

Verified with four focused Chromium cases and 32 focused backend checks. Coverage includes a changed merchant on both forms, a concurrent match recorded between preflight and write, a fresh approval after the conflict, and original-result recovery. The bounded duplicate preview still uses one SQL query.


## E2 implementation checkpoint

Maintenance persists the identifier for the original Finance command and the Maintenance link attempt in the current browser tab, scoped to the workspace and issue. Payment details stay on the server. Reloading the workflow restores the link-only controls and offers the saved expense as a direct link. If the payment response was interrupted, the form checks the Finance command receipt before attempting the association. If the link response was interrupted, retry uses the original link key and issue revision. After a stale revision rejection, the form prepares a new link attempt against the reported revision and asks the operator to retry.

The continuation survives reload in the same tab. The existing **Link existing expense** action can find a recorded payment when the original tab is unavailable.

Five focused Chromium tests passed. They cover rejected linking, lost link and payment responses, a changed issue revision, and duplicate review. The recovery cases check that each issue ends with one linked expense and that the browser sent only one payment write. The packaged build, lint, formatting, and frontend type checking passed.


## E3–E15 implementation checkpoint

| Items | Delivered |
| --- | --- |
| E3, E11 | Separate-refund review compares active refunds on the same expense, with the expense revision guarding against intervening changes. The form shows the refund impact, specific amount and date feedback, and a saved refund link and reporting shortcut. |
| E4, E5 | Payment and refund defaults follow the selected property's date. Historical and replacement dates can be retained. Named owner choices use the ownership periods effective on the paid date. Showing archived choices and confirming an archived reference are separate actions. |
| E6, E14 | Expense filters support property-name search, standalone selected-property resolution, retry, and clearing dependent rental filters. Cards show description, net expense, refund and evidence status. Refund reporting opens with its received date and property's scope. |
| E7, E8, E10 | Refund and void actions reflect current balances and active refunds. Replacements are linked from their predecessors, and viewing markers are separate from lifecycle states. Correction forms preview reporting impact. Category forms show linked counts and name conflicts. |
| E9 | Money records paid spending in USD with named property/rental and payer controls. Reference and notes are optional and collapsed. Category and provider setup return to the saved expense draft with the new choice selected. |
| E12, E13 | Evidence upload remains independent of payment. Replacement expenses can link an available original file, without uploading it again. Refund supporting files stay on the expense. Maintenance searches eligible unlinked expenses by payee, date and amount. A confirmed link transfer archives the original association and links the replacement in one transaction. Linked payment details load when opened. |
| E15 | Updated the maintained Expense browser selectors and added coverage for duplicate refund review, setup return, dependent rental reset, retained evidence, and replacement link transfer. Removed the unused earlier Expense form. |


Validation passed in 24 focused Chromium cases across Money and Maintenance, including a concurrent matching refund, property-local defaults, property search beyond the first page, and an unconfirmed link transfer that left the original association intact. The 69 selected Finance and Operator backend tests and three Maintenance expense tests passed, including encrypted restore and command recovery. Five owner-report cases from the wider financial-batch run failed in lease fixture setup because the fixture selected a future signing date. The Expense verification excludes those cases. The packaged build, Ruff, frontend lint, formatting, and type checks passed.
