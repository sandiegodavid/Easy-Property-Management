# OWNER-005 · Management fees

**Release B · planned.** [Sequence](README.md) · [Backlog](../../FEATURE_BACKLOG.md) · [Foundation](OWNER-007_DESIGN.md) · [Required invariants](FINANCIAL_INVARIANTS.md) · [Settlement integration](OWNER-002_DESIGN.md) · [Existing reports](../../modules/finance.md)

Owner Accounting owns charges and collections. A charge establishes a management cost. A receipt or completed withholding settles an obligation. Keep those dates and amounts separate. B works with direct payments. C adds actual withholding through the same fee application operation.

## Agreement editor and calculation

In Owners → Agreements choose the applicable property and effective interval, preview the resolved rule and example bill, then confirm the version. Reject missing authority, overlapping recurring rules, invalid rates, negative minimums, invalid unit bases, impossible intervals and unsupported categories. Allow explicit no-fee terms. Use typed policies, no custom scripts.

| Policy | Calculation |
|---|---|
| Collected base rent | Agreed percentage of confirmed eligible components. Choose explicitly whether to include owner-direct collections. |
| Fixed property | Monthly amount once per managed property. |
| Fixed unit | Monthly amount per active managed or confirmed occupied rental unit as agreed. Subscription metering is independent. |
| Percentage with minimum | Greater of percentage result and applicable prorated minimum, once per agreed property or unit scope. Show top-up separately. |
| One-time service | Reviewed fixed or manually agreed amount for setup, inspection, placement, renewal, coordination or another explained service. Link the service event or expense. |

Base rent is the initial percentage basis. Parking, pet rent, storage, utilities and late fees default to excluded. Include additional categories only with explicit terms and qualified Finance component attribution. Exclude security deposit receipts, unapplied credit, contributions, expense refunds and management fees. A $1,500 partial payment against $2,000 rent plus $250 extras cannot establish its own base-rent component. Request Finance resolution. Do not calculate on scheduled unpaid rent.

Show zero-collection treatment for occupied units separately from vacancy. Require choice of suspension during confirmed vacancy or continuation of the normal applicable fixed/minimum policy. Percentage alone generates zero without eligible receipts. Unknown occupancy blocks only dependent calculations. For office property rules define full vacancy as all applicable suites confirmed vacant. Require explicit terms if partial vacancy changes the property charge. Do not infer a discount.

### One service period, many events

1. Identify the service month, covered property or unit, management interval and responsible interests. Split the period at confirmed rule, ownership and applicable occupancy boundaries. Use actual calendar days for fixed amounts and minimums. A June 16 start at $150/month gives $75. A June 16 switch from $150 to $200 gives $175. Stop on ambiguous coverage.
2. Resolve each eligible receipt component to its service period and applicable service terms. Use actual amounts without another proration. If a payment spans differently priced segments, require evidence-backed allocation. Recognize eligibility only after collection and application, no earlier than the applicable period. A $6,000 January prepayment equally covering January–March at 8% generates $160 in each month.
3. Apply each segment's rate to its eligible basis. Combine exact contributions and applicable prorated minimums within the confirmed monthly scope. Apply one monthly floor. Preserve component inputs, agreement versions, day counts, rounding and residual decisions. Split the property charge once by confirmed fee responsibility. A $150 charge at 60/40 yields $90 and $60.
4. Compare the recomputed obligation with already assessed net formula amounts for that service scope. Carry separately authorized manual adjustments and waivers without automatically cancelling or duplicating them. Propose only the remaining difference. New or changed basis requires review even after a prior batch.
5. Record service period, original rent allocation, receipt, eligibility, assessment and collection dates separately. June rent received in July uses June terms even when July rates differ. A June $100 minimum already posted against $2,000 subsequently collected at 8% produces a $60 supplemental charge in July. Preserve the June statement. An earlier data error instead triggers correction review. Do not infer fees for pre-activation rent, expired agreements or a predecessor manager.

Review on demand and during monthly review. Show overdue preparation through Home. No cron requirement. For later expansion add reduced vacancy pricing, fixed or percentage-of-one-month placement calculation and source-linked renewal proposals. A $2,400 base at 50% yields $1,200 once. No auto-posting. Preserve the actual $500 repair separately from a $50 reviewed service charge. Defer automatic markups, taxes, owner-wide minimums, interest and bad-debt write-offs.

## Charges, collections and corrections

Money → Owner money → Management fees and the scoped owner screen show calculated, posted, collected, outstanding and overdue separately. Filter by owner, property, service period and status. Show eligible receipts, exclusions, agreed rate, minimum adjustment, agreed split and collection method. Compare $2,000 manager rent plus $1,000 direct rent at 8% with $240 including direct versus $160 excluding it.

- **Post selected fees.** Review exceptions separately. Assign due on assessment, month-end, agreed days after assessment or next applicable distribution. Keep an event-based due date pending until its trigger is known. No invented overdue date. Batch confirmation uses [shared guards](FINANCIAL_INVARIANTS.md#4-authority-and-execution). Charge approval never authorizes distribution.
- **Record fee payment.** Confirm owner, amount, received date, method, masked reference and stated property/service purpose. Suggest oldest eligible liabilities with editable allocations across the same owner's properties and periods. An unapplied receipt can precede a charge. Preserve its remaining credit. Matching later never creates another receipt. Do not reduce client funds for a direct payment.
- **Withhold at settlement.** Offer direct, withholding or flexible collection as agreed. Provide transaction-aware reserve, release and apply operations for C. Only apply on completed settlement including explicitly confirmed zero-net. Revalidate remaining charge and reservation under lock. A direct receipt against a reserved charge stays unapplied pending revised settlement. No cross-owner allocations. Require authorized inter-property transfer before using another property's held funds.
- **Correct or waive.** Keep calculated amount, signed adjustment and mandatory reason separately. A mistake uses correction, intentional forgiveness uses waiver. Recompute after returned rent against original terms. If $200 paid is reduced to $150, establish $50 owner credit. Applying or refunding that $50 settles the credit without another cost reduction. Preserve actual collection and refund histories. No autonomous netting or refund.
- **Payment corrections.** Reversing an erroneous payout posting coordinates its linked withholding reversal. An actual external return of only the net payment leaves a valid fee collected. Future PAY-002 reconciliation links one settlement to one effective collection, including an already recorded manual payment.

## Contracts and slice plan

Proposed resources under `/api/owner-accounting` include fee rules, calculation previews, assessments, collections, allocations, credits, adjustments and refund confirmations. Follow [common command and recovery rules](FINANCIAL_INVARIANTS.md#3-command-and-concurrency-contract).

Persist rule version and scope, immutable basis lines with source component IDs, cumulative service-period assessment revision, signed charge entries, obligation per liable owner, due rule and trigger, collection method and status, application rows, settlement reservations, credit and refund lineage. One calculation event per scope and reviewed basis revision. A second command key cannot repost the same delta. One-time charges bind a unique service occurrence. Reject a duplicate or stale allocation sum before effects. Unapplied receipts and charge credits are different sources of value. Link each application or refund to the source it consumes.

For period reporting use assessment dates for charges and effective receipt/settlement dates for collections. Show refunds and credits independently. Display due balances as of capture time. Every figure opens source rows. Preserve FIN-003 operating totals. Keep collections visible as management business receipts, excluded from property operating revenue. Owner-facing calculation details must be restricted to the recipient's authorized share.

| Slice | Deliverable and gate | Sessions |
|---|---|---:|
| 06 | Typed terms, validation, agreement editor and deterministic calculation preview including boundaries and component gaps. | 4–6 |
| 07 | Reviewed posting, minimum reconciliation, supplemental charges, due status, manual services and exception handling. | 3–5 |
| 08 | Direct receipts, partial and unapplied balances, multi-property allocations and settlement ports with independent concurrency tests. | 4–6 |
| 09 | Corrections, waivers, refunds, Home and report drill-down, audit and recovery proof. Defer visible withholding to C. | 3–5 |

### Acceptance matrix

| Area | Evidence |
|---|---|
| Formulas | Test zero collections, unknown occupancy, partial vacancy, amendments, office suites, equal and uneven splits and exactly one monthly floor. |
| Timing | Advance release, June/July delta, arrears under changed rates, excluded openings and deducted versus directly paid charges. |
| Recovery | $300 assessed less $120 direct and $100 completed withholding leaves $80. A lost response or concurrent allocation cannot consume the balance again. Test full integration at C. |
| Integrity | Roll back failed allocations, detect orphan credits and duplicate service events, validate restored balances and exact report parity. |
| Browser and scale | Preview a normal batch and an exception, preserve stale inputs, drill into components and verify bounded set reads across 100 units. |
