# OWNER-007 · Owner financial foundation

**Release A · planned.** [Sequence](README.md) · [Backlog](../../FEATURE_BACKLOG.md) · [Required invariants](FINANCIAL_INVARIANTS.md) · [Portfolio](../../modules/portfolio.md) · [Finance](../../modules/finance.md) · [OWNER-003](../../modules/owner-accounting.md) · [SEC-002](../SEC-002_DESIGN.md)

A manager who collects $2,000 and verifies another $1,000 paid directly to the owner reports $3,000 in property receipts. Only $2,000 entered the manager's custody. If the owner paid a $500 repair separately, the property result falls to $2,500 and custody remains $2,000. This distinction must survive every filter, correction and change of ownership.

## Set up an account

From Owners → owner → Agreements, select **Set up owner money**. Show current and former properties, coverage dates, conflicts and missing facts. Link from Portfolio setup, property relationships, Money and reconciliation issues. Setup may follow ordinary rent or maintenance activity.

1. Choose the client Party and property. Establish a durable account per pair with separate active intervals. Do not erase balances when a relationship ends or an owner later returns. Separate registration date, relationship effective dates, financial start and distribution cutoff. No synthetic client Party for the operator.
2. Start prospectively with an explicitly confirmed zero opening, or preview supported recorded activity from a selected boundary. Never assume prior receipts are still held. Record source coverage, inclusions and exclusions. Deduplicate overlapping source events. If earlier exposure exists, require [S12C](../onboarding/ONBOARD-003_DESIGN.md) reconciliation before releasing affected funds.
3. Create a draft agreement, optionally copy terms without identities, assignments, balances, signed files or payment details. Identify signatories, covered properties, effective intervals, service terms, owners, payees and economic interests separately. Allow a signed document or confirm recorded terms with evidence pending. Unconfirmed terms cannot generate obligations.
4. Propose 100% for a sole client with no other interest. For co-owned and mixed portfolios propose known Portfolio shares, then explicitly confirm income, expense and fee responsibility separately. Include operator economic interest where applicable. Never pay the operator's personal share as a client distribution. Missing allocation blocks only affected activity. Record the confirmed rule and context for any exceptional split.
5. Preview terms per property, including overrides, then confirm. Show remaining gaps and links to resolve them. Ordinary defaults for combined payment, reminder channel or report presentation live separately from contractual terms.

A confirmed version may be scheduled, active or ended according to local dates. Allow cancellation of unused drafts. A successor supersedes its predecessor only from its approved date. One agreement may cover several owners and properties. Apply an explicit applicable override before a default. Reject ambiguous coverage, duplicate fee responsibility or overlapping rules for the same interest. Distinct responsibilities may coexist. Preserve historical versions, decisions and evidence. Never recalculate posted movements on agreement edit.

Ownership changes split effective intervals. Determine the applicable economic beneficiary per underlying agreement, service and transaction dates. If an interval spans owners or the payment recipient differs, require review. Preserve prior funds and obligations with the former owner. Do not transfer them on sale. No closing or real-estate proration engine. For a 50/50 contract where one owner takes $2,000 directly, show each $1,000 share, the actual recipient and a $1,000 external imbalance. Require documented resolution without inventing a manager liability or inter-owner transfer.

## Source contracts

Finance supplies bounded typed facts and a normalized posting request on its active connection. Bootstrap wires the port to Owner Accounting. No calls back into top-level Finance services. OWNER-003 adopting an existing receipt attaches provenance only. Creating a receipt through verification triggers the same Finance posting as ordinary entry. Support manager-collected, owner-collected, either payer arrangement and mixed portfolios in one workspace.

| Source | Required extension or treatment |
|---|---|
| Rent and late fees | Capture actual recipient, allocation, covered period, receipt and application dates. Keep combined payment components distinct. Exclude pending claims, estimates, unprocessed checks and assessed but unpaid fees. |
| FIN-011 | An expectation allocation alone cannot distinguish base rent and extras. Finance must persist reviewed component splits for partial payments, additions, concessions, application and reversal. Enforce exact sums against payment, outstanding components and remaining credit. No new separate tenant allocation logic in Owner Accounting. |
| Advance rent | Track future eligibility by period. Release at the later of receipt, confirmed application and relevant period start. Do not recognize a second receipt. Keep unapplied money restricted. Use dated eligibility records and a consistent as-of read, including after downtime. Future eligibility cannot bypass current return and allocation checks. Represent the dated release once, linked to its restricted source. Inclusion on the applicable date needs no new receipt or scheduled writer. |
| Additional receipts | Base rent defaults to confirmed owner allocation. Late fees, utilities, pet charges, parking, NSF and unsupported add-ons require explicit beneficiary and supported source. An unresolved component is never available. |
| FIN-002 expense | Record actual payer separately from funding. Distinguish held owner money, reimbursable business advance, manager-absorbed cost, owner-direct and unresolved other Party. Keep personal workflows simple. An absorbed cost creates no client obligation. Display the cost and bearer distinctly. |
| Expense refund | Add actual recipient, received date and original funding reference. Restore applicable owner funds, disclose owner-direct recovery or reduce an outstanding advance. Block unexplained or excessive recovery. A refund after reimbursement requires classification of who benefits. |
| Deposits | FIN-008/013 owns custody and settlement. Confirm release, actual holder and economic destination before owner posting. Tie a deduction to the same rent or repair effect so a deposit application, rent adjustment and repair reimbursement cannot count twice. |
| Changes | Differentiate an erroneous record from an actual dated return. Post linked reversals and replacements, preserve prior cash history, mark fee and payout impact and identify statement dependencies. |

For unresolved source decisions, record a typed exception in the original transaction. Resolution attaches an audited decision to the same event and posts only the missing effect. Distinguish outside coverage, pending eligibility and unsupported classification. If there is no customer relationship or relevant historical exposure, ordinary personal Finance paths continue independently. A failed required posting rolls back the source.

## Persistence and operations

Use relational records under `owner_accounting`. Names below express logical contracts for implementation.

| Record | Keys and retained facts |
|---|---|
| Account and coverage | Unique owner Party/property, tracking interval, opening source, coverage state, revision and closure facts. Opening components identify cutoff, authority, evidence and economic type. |
| Agreement and version | Stable agreement ID, version, predecessor, effective range, status, signatories, evidence, confirmation and property-specific terms. Typed rule references for B/C. |
| Entitlement | Version, property, category and effective scope, beneficiary, weight and residual order. Enforce the full applicable denominator and no duplicate beneficiary. |
| Posting group and allocation | Canonical source event, financial revision, stable component identity, gross amount, currency, eligible/excluded/deferred/exception breakdown and applied rule versions. |
| Movement | Immutable ID, group, allocation, account, type, dimension, signed cents, business date, UTC timestamp, actor, correlation, explanation, evidence and reversal lineage. |
| Exception and adjustment | Reason, scope, amount at risk, blocking effect, owner action, resolution evidence, reviewer and revision. Adjustments use closed categories and linked effects. |

Provide account, agreement/version, entitlement, activation/preview, position, activity, classification, exception and correction-impact resources through the [shared API contract](FINANCIAL_INVARIANTS.md#3-command-and-concurrency-contract). Return grouped source details and separate manager custody, property economics and individual amounts. Prohibit direct balance edits. Allow confirmed correction, documented reimbursement, transfer, contractual relief or justified exceptional adjustment only through the applicable owning operation. Historical changes preview affected lines, approvals, statements and downstream balances before authorized reversing entries.

## UI and sequential slices

| Slice | Deliverable and gate | Sessions |
|---|---|---:|
| 01 | Owner-account identity, read/prepare permissions, scoped navigation, setup readiness and coverage. Verify hidden personal-only state and retained history. | 4–6 |
| 02 | Agreements, effective versions, copies, property overrides, entitlement confirmation, opening primitives and change-impact UI. | 5–8 |
| 03 | Finance input and read extensions for funding, refund recipient, receipt components, custody and dates. Include correction, export and existing Money UI tests. | 6–9 |
| 04 | Atomic posting port, owner-direct adoption, eligibility releases, idempotent replay, exception resolution and retained audit proofs. | 5–8 |
| 05 | Position, owner activity, source drill-down, filters, exception queue, Home integration and hosted release proof. | 4–5 |

Consolidate Money into Rent, Expenses, Deposits, Owner money and Reports. Route existing `late_fees`, `checks` and `reports` under Rent with **Owner-reported rent** as the label. Keep `categories` under Expenses and `reporting` for Reports. Introduce distinct `owner_money` state. Preserve bookmarks, date filters, form recovery and Home links. Show scope and dates explicitly. Whole-property FIN-003 figures cannot stand in for the client's account.

In activity show direct receipts, restrictions and fees with descriptive effects. A chronological unfiltered history can show authoritative running held balances with verified opening. Omit misleading running balances from filtered results. Show actionable links for missing terms, conflicts, undetermined payer or unresolved return. Later releases add available amounts, fee and payout actions only when qualified.

### Acceptance matrix

| Boundary | Evidence |
|---|---|
| Ownership | Sole, mixed, 60/40, unequal cost split, unknown interests, owner transfer mid-period, reactivation and archived sources. |
| Posting | Both receipt verification paths count once. Partial mixed rent, overpayment, delayed release, refund and deposit application reconcile. Notes-only changes post no money. |
| Failure | Unresolved classification persists with source. Failed posting, audit or allocation rolls back. Same economic event under another key cannot post again. |
| Recovery | Restore and offline validation reproduce balances and detect duplicate groups, orphans and invalid shares. Confirm degraded authority blocks required writes. |
| UI and scale | Old routes, search/back, tablet and phone, hidden destinations, owner isolation, preserved filters and bounded queries at 100 units. |
