# Deposit settlement workflow follow-up

Status · Implemented. See the [delivery checkpoint](#delivery-checkpoint). Reviewed in the [December 6 deposit settlement verification](../ui/deposit-settlement-verification-2026-12-06.md). The delivered [deposit workflow audit follow-up](deposit-workflow-audit-follow-up.md) remains the record of prior approval, correction, queue, and statement work.

The settlement workflow continues to separate preparation, approval, recording actual refunds, and completion. Keep frozen approvals, posted payments, audit history, and explicit corrections. Keep the settlement deadline operator-entered. Payment initiation, legal deadline determination, and statement delivery are outside this scope.

## Batch 1 · Make timing and action readiness consistent

| Slice | Change | Acceptance criteria |
| --- | --- | --- |
| 1.1 · P1 · Keep early drafts usable after move-out | Evaluate current eligibility independently of the historical early-preparation confirmation. Distinguish a missing current exception from an expired exception. | An early draft survives lease ending and normal edits. The original timing reason stays in history. A changed move-out or deadline still requires the correct confirmation, and a material change invalidates a stale approval. A newly eligible draft needs no void, re-entry, or replacement. |
| 1.2 · P2 · Confirm approval with no receipts | Give the no-receipts confirmation a clear label and show the missing requirement beside Save. Derive it from the same facts Finance uses. | With no active receipts, Save stays disabled until both confirmations are checked. Approval with receipts and zero refund still due follows the normal approval path. Completion with no refund remains a separate confirmation. The server still rejects a direct invalid write. |
| 1.3 · P2 · Gate completion on the current balance | Share the same readiness rules between the settlement, account, action links, direct form, and resume. Show the outstanding refund or receipt correction beside the blocked action and link to the next step. | Pending, partial, completed, voided, replaced, new-receipt, and unresolved reads cannot submit completion. Exact refunds and explicitly confirmed zero-refund closures can. Refresh and retain review input if the state changes during editing. Backend validation remains transactional. |

## Batch 2 · Make blocked corrections and review tasks actionable

| Slice | Change | Acceptance criteria |
| --- | --- | --- |
| 2.1 · P2 · Identify the dependency blocking a move-out correction | Return and display the specific financial or inspection dependencies with safe links. Explain the available correction path or that the date cannot be changed while valid dependencies remain. | A lease blocked solely by an active deposit receipt or settlement displays that dependency without unrelated rent or check text. Multiple blockers are separately identifiable. After a permitted correction to erroneous records, refresh readiness. Accurate payments are preserved. A broader coordinated rewrite of finalized records requires separate design. |
| 2.2 · P2 · Show review context in operator terms | Make the next step and remaining refund visually prominent. Link timing and evidence blockers to their specific resolution. Use readable deadline and inspection states and give a clear handoff when an approved balance is still payable but reconciliation is also needed. | Draft, refund due, ready to complete, replacement needed, and completed each have one clear next step. The next-step explanation distinguishes captured receipts, newly recorded receipts, and already recorded refunds. Timing and total blockers point to the appropriate editor. |
| 2.3 · P2 · Highlight changed balances at the deduction | Compare linked rent and applicable expense amounts with what was reviewed when selecting evidence. Show the changed value next to the affected deduction and link to the source. | A partially paid or fully paid rent period and a partially refunded or voided expense have specific guidance. Editing remains explicit and the existing fingerprint guard prevents stale approval. A valid operator-reviewed deduction remains possible under the existing evidence rules. |

## Batch 3 · Reduce re-entry and clarify statements

| Slice | Change | Acceptance criteria |
| --- | --- | --- |
| 3.1 · P3 · Copy selected lines into a replacement draft | Review the original and replacement side by side. Offer opt-in copy for individually selected deductions, credits, and still-eligible evidence. | Current receipts are recalculated and existing refunds are counted once. Old or unavailable evidence is identified and requires review. The original approval and payments stay intact. Repeated saves of the same copy command create each selected line once. |
| 3.2 · P3 · Identify the settlement and parties on screen and in print | Add a readable reference and named lease parties where available, separate from who paid or received a refund. Show activity empty states and retain visible status, version, and activity date. | A reader can distinguish same-address leases and settlement replacements, even with no receipts or refunds. Verify draft, approved, completed, and voided statements in screen and Chromium print styles. Preserve evidence selection and omit unofficial identity data. |

## Focused validation

| Area | Required cases |
| --- | --- |
| Happy paths | Prepare after move-out, prepare early then end the lease, review deposit-only blockers, approve with and without receipts, record installments to the approved total, complete and print. |
| Invalid combinations | Missing early/deadline confirmation, changed timing while approving, no-receipt confirmation unchecked, stale completion link, partial or excess refunds, new receipt after approval, absent and ineligible evidence, and scope mismatch. Exercise both UI gating and backend rejection. |
| Concurrency, replay, and rollback | Race lease timing or evidence updates against approval, race receipt and refund changes against completion, and retry after a lost copy or completion response. Assert one write, no partial effects, and original result replay. |
| Persistence and restore | Reload direct and resumed forms. For any new stored reference or provenance, validate schemas and round-trip approved, voided, and replacement settlements with existing refunds and evidence through encrypted backup and restore. |
| Query budget and navigation | Confirm set-based dependency and evidence reads on multiple accounts. Verify destination actions from Lease, Money, Home, and saved results, including narrow and keyboard layouts. |

When implementing, update the deposit settlement instructions in [Money](../../manual/money.md) and [operator actions](../../manual/operation-index.md) for the delivered changes.

## Delivery checkpoint

| Slice | Delivered |
| --- | --- |
| 1.1 | Finance keeps the early-preparation reason and evaluates current eligibility and the deadline separately. An existing draft remains editable and approvable after recorded move-out. |
| 1.2 | The approval action waits for both confirmations when the account has no active deposit receipts. The second checkbox is specific to that approval branch. |
| 1.3 | Completion forms use the same balance check as the settlement and account actions. The form points to the outstanding refund or replacement review, and Finance still checks the persisted balance inside the write. |
| 2.1 | Lease move-out readiness names actual financial dependencies through one set-based query. The page links to the affected deposit account, settlement, or scoped Money tabs and explains the correction boundary. |
| 2.2 | The review shows operator-facing amounts, inspection context, timing and evidence links, and next-step instructions for approval, refund, completion, and correction. |
| 2.3 | Deduction review shows the current rent balance or net expense beside the deduction. Rent preserves the amount reviewed when linked, and new expense links record the reviewed net amount in their source summary. The approval fingerprint still tracks current source facts. |
| 3.1 | Replacement creation can copy selected lines and eligible evidence in the same Finance transaction. Copied file links point to the original file content. The recovery request and Finance receipt use the same canonical selection, and active refunds continue to count once. |
| 3.2 | Statements show a readable settlement reference, named lease parties, and a clear empty refund section alongside status, version, and account activity dates. |

The [Money manual](../../manual/money.md) and [operation index](../../manual/operation-index.md) describe the updated operator steps.

### Validation results

- 14 focused Chromium tests passed for the lease handoff and settlement workflow, including the early draft, zero-receipt approval, direct completion, evidence review, replacement copy, and statement regressions.
- 63 focused backend tests passed across Finance, Lease, Inspection, and Operator. The replacement regression also passed after extending it to verify copied rent evidence alongside copied file associations, rollback, exact retry, and encrypted backup and restore.
- Ruff lint and format, frontend lint, format and type checks, contract generation verification, and web packaging passed. The test workspaces were disposable.
