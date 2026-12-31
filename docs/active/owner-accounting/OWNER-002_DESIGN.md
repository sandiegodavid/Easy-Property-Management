# OWNER-002 · Owner funding and disbursements

**Release C · planned.** [Sequence](README.md) · [Backlog](../../FEATURE_BACKLOG.md) · [Financial rules](FINANCIAL_INVARIANTS.md) · [Accounts](OWNER-007_DESIGN.md) · [Fees](OWNER-005_DESIGN.md) · [Cutover](../onboarding/ONBOARD-003_DESIGN.md)

The manager calculates, reserves and records distributions. **Approval moves no external money.** PAY-002 owns any later electronic execution. An internally approved distribution cannot authorize an owner's bank debit.

## Funding and restrictions

Manage these records through Owner money and the relevant owner or property. Show purpose, effective date, owner, property, amount, before/after position, method or funding context, reference, authorization and source evidence. Recheck account and restriction revisions at commit.

| Action | Effect |
|---|---|
| Contribution or replenishment | Confirm actual receipt and intended use. Increase held funds. Apply any earmark once. Return unused money as a separate payment. Opening positions and promises to contribute are not receipts. |
| Operating reserve | Confirm no reserve, fixed property amount or amount per applicable rental unit. Track target, funded portion and shortfall. No pooled reserves. Normal authorized maintenance may use the reserve. Eligible later receipts replenish it first. |
| Earmark or expense hold | Record purpose, source, amount, start, remainder, approved uses and release history. Manual commitment may reference a repair, invoice or evidence. A quote alone has no effect. Expense payment consumes the matching hold and records spending atomically. |
| Reserve exception | Primary confirms amount, reason, authority and effective window. Bind a one-time release to the intended operation. Cancellation restores unused restriction. Permanent changes require agreement amendment. |
| Manager advance | Record only a confirmed reimbursable business-funded cost. Reimbursement reduces held funds and the advance once. Never create a second expense. Adjust for refunds and earlier repayments. |
| Transfer | One authorized owner, two distinct eligible property accounts, available source funds and explicit purpose. Approve exact paired movements in one transaction. No cross-owner transfer or automatic offset of deficits. |

Example: $800 held with a $500 target and $600 authorized repair leaves $200 held, $300 reserve shortfall, $0 available and no automatic bill to the owner. With $600 held, $500 reserve and $150 fee due, ordinary withholding is capped at $100. Explicit zero-net completion leaves $500 held and $50 outstanding.

## Monthly review and payout screen

Open **Money → Owner money → Disbursements** or **Monthly owner review**. Monthly and on-demand schedules determine attention only. Twice-monthly and quarterly are subsequent extensions. Separate accounting period, cutoff, calculation timestamp, approval, initiation, actual completion and statement dates.

1. **Review payout.** Show owner and confirmed recipient, property allocations, carried funds, receipts and spending through cutoff, subsequent activity, current commitments, reserve and shortfall, reimbursable advances, individual fee balances and resulting net. $1,500 carried from May plus $2,000 June availability gives $3,500 before subsequent effects. July receipts stay separate until explicitly changing cutoff. Use the lower currently eligible amount under the [financial rules](FINANCIAL_INVARIANTS.md).
2. **Resolve exceptions.** Link unknown entitlement, missing material openings, unclassified activity, insufficient eligible cash, mismatched terms, disputed charges, unresolved returns and stale calculations to their source. Isolate unaffected accounts. Unpaid rent, upcoming work and optional missing evidence are warnings unless they affect a required fact.
3. **Select the payment.** Default to maximum permitted after deductions. Require a reason for a smaller payment. Retained unrestricted money remains available. Below an optional minimum threshold, carry forward with explanation or record a deliberate exception. No generic override. A larger new payment requires resolving the underlying restriction first.
4. **Combine where compatible.** One economic owner and confirmed recipient per payout. Default to combined payment with explicit property amounts, allow separate payments. Never pool owners. A deficit at another property requires an approved transfer. Alternate recipients require future effective-dated authorization and independent obligations. No authority inferred from family or contact details.
5. **Approve.** Ordinary Editors may prepare. Administrator or Primary reviews and verifies the exact action. Example: “Approve $6,200 payout to John Smith. This reserves $6,500 including $300 in fees. No money will be transferred.” Record preparer and approver. Where the agreement requires owner authorization, require its evidence before approval. Reserve gross funds and associated fee/advance claims in the same transaction. Drafts reserve nothing. Show confirmation in place.
6. **Record payment.** Prefill reviewed amounts. Confirm actual recipient, date, method, property split, masked reference and evidence or explanation. Support ACH/bank transfer, wire, check, cash, external service and explained other. Distinguish operator-confirmed evidence from bank or processor confirmation. Keep raw credentials out. Expose **Record check issued**, **Record payment completed** and **Check payment status** according to state.

## Obligations, attempts and corrections

Keep obligation, approval and payment attempt histories separate. Derive the displayed state from their current effects.

| Transition | Required guard and effect |
|---|---|
| Draft → awaiting approval → approved | Immutable reviewed revision and current funds. Deny overlapping commitments. Return for edits before approval. |
| Approved → review required | Default seven-day configurable validity before initiation. Recheck funds, fees, recipient, terms and affected sources. Expiry or material adverse change blocks initiation. Preserve reservation until explicit cancellation or replacement. Unrelated receipts or notes need no automatic cancellation. |
| Approved → pending | Record actual issuance including check date or qualified future processor initiation. Distinguish manual confirmation from bank or provider verification. A check remains committed until clearance, stop or return is confirmed. |
| Pending → unknown or failed | Unknown retains funds and blocks replacement until explicit external reconciliation. Definitive failure retains attempt and commitment. Revalidate before another attempt. Resolve a lost application response separately by operation key. |
| Approved or pending → partially paid → completed | An externally confirmed transfer can complete directly. Each confirmed payment consumes only its net portion with exact property attribution. Check clearance uses confirmed date. At full completion post remaining reimbursements and fee applications with reservation releases in one transaction. No new cash for a zero-net settlement. |
| Cancel or reduce | Cancel only uninitiated or confirmed unsent amounts. Preserve actual completed payments. Reapprove any reduced settlement and resulting deductions. Never abandon unresolved attempts. |
| Completed → returned | Record actual money returned on return date. Reopen the corresponding obligation with matching property allocation, re-reserve as appropriate and surface review. Preserve valid deductions. A replacement pays only the unresolved amount. |
| Correction | Audit note/reference amendments. For wrong financial entry, reverse affected postings, reconcile withholding and replace with an approved version. Leave original history visible. A real event is never erased through data correction. |

Partial example: $3,000 gross includes $2,700 payable and $300 fees. Paying $1,000 consumes $1,000, leaving $2,000 committed and no fee collected. A final $1,700 payment consumes the remainder including $300 fee settlement. If that $1,700 later returns, restore $1,700 and reopen only that amount. The prior fee stays settled unless separately invalidated. A lost bank response never permits automatic reissue.

**Record previous owner payment** accepts an actual earlier payment without inventing prior approval. Capture actual dates and current recording authority, run duplicate checks and review allocation. If $1,800 left against $1,500 eligible, require Primary approval, evidence or explanation, classify the $300 shortfall and raise reconciliation. Preserve real emergency spending even if it consumes a reservation. Block an affected uninitiated payout and surface exposure on initiated payments. Record both actual duplicates, wrong-payee losses and owner repayments as distinct facts. Only confirmed recovery restores money.

On relationship end, stop inappropriate future charges. Provide a former-owner view for outstanding credits, reserves, commitments, fees, advances, returns and final payments. Keep issues visible until resolved. Block ordinary financial closure with unresolved obligations. Archival cannot hide exposure or transfer a balance to a successor.

## Contracts and storage

Expose funding, restrictions, releases, advances, transfers, distribution previews, proposals, approvals, attempts, confirmations, exceptions, return/correction, register and recovery resources under the [shared command contract](FINANCIAL_INVARIANTS.md#3-command-and-concurrency-contract). Reuse Finance for actual expense/refund events and fee ports for collection. Maintain distinct stable records for:

- Funding and paired transfer instructions, effective allocations and movement links. Restriction amount, releases and consumed source must reconcile. Advance obligation references confirmed expense funding.
- Distribution obligation, review period, cutoff, immutable calculation, revisions, owner, recipient, proposed property breakdown, approval version, validity, authority, reservation balances and reason. Persist fee, advance and restriction references separately.
- Payment attempt, method, actual recipient, issue and completion dates, verification source, reference, evidence, outcome and immutable events. Require per-property application for each partial payment. Enforce unique authoritative external identifiers. Review plausible duplicates by recipient, amount, dates, method, allocations, pending and historical attempts. Never assume a matching amount proves duplication.
- Recovery interval, restore generation, reconciliation findings, clearance evidence and authorized acknowledgment. Keep PAY-002 execution identifiers separate from business operation keys.

Reporting separates approved, pending, completed, returned and corrected effects. Show gross settlement, fees withheld, advances reimbursed and net paid. Date net payments individually and deductions at settlement. Provide a scoped, audited CSV payout register with allocation detail, method and masked references, approval, payment, return and correction states. Avoid summing repeated gross headers. Reuse spreadsheet-safe formatting. This operational register has a separate authorization from workspace portability.

## Recovery after restore

Compare the live hosted restore generation with the cleared generation. If changed or uncertain, suspend ordinary new payout execution across potentially affected accounts. Include the possibility of payments absent from the restored business store. Identify backup cutoff through recovery time and extend review to earlier pending attempts. Show the operator affected periods, restored payouts and unresolved commitments.

Require external comparison using bank evidence, independent registers where available and, later, PAY-002 processor history. Allow narrowly authorized recovery entries, confirmation of previously unknown outcomes and actual returns while fenced. Capture missing payments even when an obligation must be reconstructed. Require explicit Primary review and an audited clearance bound to the live generation. Recheck at commit. Repeated restores invalidate old clearance. Never send, retry or infer external payment from restored local state.

## Ordered slices and validation

| Slice | End-to-end proof | Sessions |
|---|---|---:|
| 10 | Contributions, reserve and hold controls, releases, partial consumption and shortfall visibility. | 4–6 |
| 11 | Advances, refund handling, authorized paired transfers, property and owner reconciliation. | 3–5 |
| 12 | Cutoff review, scheduling, grouping, partial proposal, step-up, reservation and stale approval UI. | 5–7 |
| 13 | Attempts, clearance, partial payment, previous payments, zero-net and atomic fee settlement. | 5–7 |
| 14 | Failure, uncertainty, historical correction, external returns and former-owner closure. | 3–5 |
| 15 | Monthly workflow, batch receipts, register, Home, restore fence and hosted qualification before release. | 3–5 |

| Boundary | Required tests |
|---|---|
| Capacity | Same money across two months, simultaneous approvals and direct fee payment race. One reservation wins. No double deduction. |
| Lifecycle | Partial/zero payment, stale recipient, insufficient post-approval funds, check not cleared, overpayment exception and former-owner settlement. |
| Atomicity | Inject failure after payment before fee posting, transfer half or audit. No partial records. Reconcile external reality separately. Replay original result. |
| Recovery | Lost command response versus unknown bank result. Restore before a completed transfer, exercise missing-payment and repeated-generation fences. Validate historical correction and reservation chains. |
| UI and scale | Role restrictions, filters and safe register, mobile approval, grouped attention and fixed query counts per page across portfolios. |
