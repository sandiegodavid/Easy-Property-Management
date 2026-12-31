# ONBOARD-003 · Financial cutover and reporting coverage

**Accepted subsequent MVP design · planned.** [Journey and gates](README.md) · [Backlog](../../FEATURE_BACKLOG.md) · [Forward tracking](ONBOARD-002_DESIGN.md) · [Finance](../../modules/finance.md) · [Owner accounting](../../modules/owner-accounting.md) · [Coverage in exports](../DATA-004_CSV_CONTRACT.md)

A cutover records confirmed positions when tracking starts. It cannot recreate earlier transaction history. Customers can manage maintenance and start forward rent tracking before this item. Do not offer comprehensive financial migration or complete owner accounting while the relevant milestones are unavailable.

## Customer workflow

1. In **Portfolio setup → Financial handoff**, group units by owner and property. Show the proposed local cutoff, actual first tracked periods, exceptions and ownership dates. Confirm different dates per lease as necessary. Use one clearly identified boundary per reviewed position, immediately before its first included activity. Resolve overlap with recorded transactions before posting.
2. Review rent owed, advance rent or credit, deposits and applicable owner funds separately. For each choose **No outstanding balance**, **Enter opening position**, **Unknown · review later** or **Outside tracking scope** with reason. Never preselect zero. Retain a distinction between an unresolved fact and an intentional exclusion. Show resolved versus expected coverage by type.
3. Require a source reference or explicit explanation, relevant parties, payer or holder, positive amount and effective date for each position. Show existing activity and likely duplicates. Confirm that no prior receipt or overlapping opening is counted again. An uncertain match blocks the affected component. A specialist can explain the screen. Only the Primary confirms opening entries.
4. Preview the resulting balance and effect on tracked cash. Require fresh authorization for the exact revision. Post through the owning module and show links to records, exceptions and next actions. Permit independent units to proceed. Preserve reviewed gaps on return.
5. In Money, show **Tracked since**, prior-position coverage and outstanding reconciliation separately. Only show complete totals for a fully covered scope. Before these features ship, offer a first-cycle review of recorded property activity. Historical expenses can be entered individually through ordinary expense workflows for the reporting period.

## Accounting contract

Onboarding coordinates review. Finance owns tenant and deposit positions, allocations, reversals and reports. Owner Accounting owns owner balances, management context and disbursements. Never calculate a second balance in onboarding or the browser. Use existing integer USD cents and property-local dates. Emit monetary totals through typed owning reads. Keep registration, effective ownership, agreement start, tracking start and recording time distinct.

| Position | Required treatment | Example |
|---|---|---|
| Tenant receivable | Associate lease, responsible tenant and prior responsibility. Allocate a later real receipt explicitly. No automatic prior schedule, fee or invented payment. | $1,200 owed before cutover, $500 received afterward gives $700 left and $500 tracked cash. |
| Advance or credit | Preserve origin and intended periods. Use a dedicated noncash opening source and explicit allocation to eligible expectations. Existing receipt-derived credit keeps its own source. | $1,000 prepaid before tracking covers $1,000 August rent with $0 August cash. |
| Deposit held | Confirm deposit type, current amount, holder and custody. Capture original requirement and receipt date if known. Link to the obligation and subsequent settlement without fabricating original cash. | $800 held before tracking remains $800 in custody, with $0 rental income. |
| Owner position | Identify owner, property, effective relationship, period, funds held, amounts payable and authorized reserves where representable. Separate classifications that overlap, reconcile component totals and avoid counting the same funds twice. | A reserve within funds held restricts distribution. It cannot be added again to cash held. |

Preserve separate gross positions. No automatic offset of arrears against credits or deposits. No treatment of an unpresented check as cash. Never infer payment direction, custody or distribution shares from ownership percentages. Keep disputed or unsupported facts unresolved. Collection and late-fee evaluation must not invent earlier delinquency dates. Require explicit reviewed eligibility before any opening debt enters follow-up.

### Owning operations and reconciliation

- Proposed coverage record identifies source kind and scope, boundary, state, revision, actor, timestamp and explanation. A monetary opening additionally has stable ID, component identity, amount, source reference, related business revisions and correction lineage. Unresolved and excluded states carry no monetary assertion. A confirmed zero is explicit.
- Preview uses a consistent read of opening positions, relevant ledger revisions, existing allocations, ownership and deposit obligations. Return typed conflicts, current coverage and proposed effects. Exclude source PII from diagnostics. Permanent evidence requires a separate authorized FILE operation.
- Recheck authority, source revisions, cutoff, duplicate claims, currencies, active relationships and overlapping coverage within the owning transaction. Prevent two active versions of the same component, including races across different command keys. Bind approval and idempotency key to the exact payload. Commit positions, affected coverage, receipt and audit together. On uncertain delivery resolve the original result. No blind replay after restore.
- Enforce remaining amount and allocation ceilings transactionally for both source and target. A real payment contributes cash once regardless of allocation. Opening credits reduce outstanding charges without creating income. Correct via audited void/replacement. Require dependent allocations or settlements to be explicitly reconciled before reversal. Invalidate affected readiness and stale previews.
- Before releasing each monetary type, extend Finance or Owner Accounting source reads, dashboards, reports, shared validators and dictionary. Define current-snapshot coverage in DATA-004 including stable relationships and noncash semantics, or document an explicit exclusion. Reject presentation as a cash transaction. No historical correction export through DATA-004.

## Financial authority for owner cutover

[OWNER-007](../owner-accounting/OWNER-007_DESIGN.md) owns account activation, confirmed zero opening and owner position primitives. Finance retains tenant and deposit authority. [OWNER-005](../owner-accounting/OWNER-005_DESIGN.md) supplies outstanding charges and credits. [OWNER-002](../owner-accounting/OWNER-002_DESIGN.md) integrates reserves, commitments and advances. S12C coordinates those operations and evidence for existing customers. Do not double-count a historical receipt, include an opening as new income or create a second balance. Block affected cutover payouts until S12C passes. New accounts with verified zero openings can qualify independently.

## Owner statement gate

For each owner, property and period, check effective relationships throughout the scope, included leases, income coverage, expenses reviewed, opening positions resolved or explicitly outside the stated scope, disbursements reconciled and current source revisions. Identify exclusions in the preview. Never let an exclusion conceal a material missing amount. A partial period can support a clearly scoped activity review. An unknown material balance blocks finalization.

[OWNER-001](../owner-accounting/OWNER-001_DESIGN.md) owns statement generation and final approval. OWNER-002 owns disbursements. Use their authoritative checks again when approving. Preserve traceability from every reported component to a source. Changes after review require a new preview. A confirmed pending payment can be shown separately. Material unknown outcomes block approval. Only promise a verified first statement after these dependencies and S12D pass. No autonomous distribution or payment.

## Implementation and acceptance

| Slice | End-to-end gate | Sessions |
|---|---|---:|
| S11A Tenant positions | After 002, FIN-001, FIN-003 and FIN-011. Coverage states, arrears and credit entry, allocation, correction, cash separation and Money/lease summaries. | 7–12 |
| S11B Deposit custody | After S11A and FIN-008. Opening holdings, obligations, custody review, settlement and reconciliation without false receipts. | 5–8 |
| S12C Owner positions | After S11B and OWNER-007 → OWNER-005 → OWNER-002. Effective owner and property context, held/payable/reserve review, correction and payout impact. | 4–8 |
| S12D Statement readiness | After S12C and OWNER-001. Source checklist, qualified preview, stale-state blocking and first approved statement. | 4–8 |

S11 can ship before owner accounting. These estimates assume the owning accounting foundation is available. Confirm exact posting, reversal and reporting contracts with each owning module before its schema work.

| Validation | Required evidence |
|---|---|
| Reconciliation | Reproduce the examples above, explicit zero versus unknown, current period already paid, partial coverage and staggered owner and lease dates. Check cash and outstanding totals independently. |
| Invalid combinations | Overlapping coverage, over-allocation, unsupported custody, reserve double-count, duplicate receipt, unconfirmed shares, missing ownership interval, specialist post and stale statement. |
| Retry and rollback | Concurrent allocations, lost acknowledgment, duplicate keys, failed source write or audit, reversal with dependencies and changed cutoff leave no partial monetary effects. |
| Persistence and recovery | Shared audits detect orphaned allocations, invalid amounts and broken lineage. Restore reproduces positions and reports without replaying approvals. |
| Operator and budget | Drill from warning to source and back. Validate period and owner isolation, accessible partial states and bounded aggregate reads across 100 units without one query per ledger. |
