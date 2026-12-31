# Owner accounting · three-month qualification

**Planned acceptance fixture, not executed.** [Sequence](README.md) · [Financial rules](FINANCIAL_INVARIANTS.md). Run the relevant assertions at every release. Complete slices 21 and 22 before claiming full manual owner accounting. All people, properties and amounts are synthetic. Tables show USD. Test integer cents.

## 21 · Financial proof, 4–7 sessions

Use a new hosted test workspace, one verified Primary, an Administrator, ordinary Editor and Reader, and a separately tested restricted specialist. The operator manages eight properties for three clients A, B and C. P3 and P6 are offices with three suites each, all others have one rental unit. Twelve units total. Confirm zero openings on June 1, 2027 and all required coverage. Local dates use America/Los_Angeles. Record rent for the current month. Each office collects $1,000 per suite. Assume no other activity beyond the specified fixtures.

### June · ordinary close

P1–P3 charge A 8% of collected base rent including direct rent. P4–P7 each charge $100 per month. P8 charges one $150 monthly fee, with A/C splitting rent, fees and reserve 60/40. Each property retains $100 except P2 with confirmed zero reserve. P2 rent goes directly to A and A pays its fee separately. Manager receives all other rent. P1 and P4 repairs use funds held. All fees posted and all settlements completed June 30.

| Account | Manager rent | Direct rent | Funded repairs | Withheld fee | Direct fee | Net paid | Closing held |
|---|---:|---:|---:|---:|---:|---:|---:|
| A/P1 | 2,000 | 0 | 300 | 160 | 0 | 1,440 | 100 |
| A/P2 | 0 | 1,000 | 0 | 0 | 80 | 0 | 0 |
| A/P3 | 3,000 | 0 | 0 | 240 | 0 | 2,660 | 100 |
| A/P8 | 1,200 | 0 | 0 | 90 | 0 | 1,050 | 60 |
| B/P4 | 1,500 | 0 | 200 | 100 | 0 | 1,100 | 100 |
| B/P5 | 1,200 | 0 | 0 | 100 | 0 | 1,000 | 100 |
| B/P6 | 3,000 | 0 | 0 | 100 | 0 | 2,800 | 100 |
| C/P7 | 1,600 | 0 | 0 | 100 | 0 | 1,400 | 100 |
| C/P8 | 800 | 0 | 0 | 60 | 0 | 700 | 40 |
| **Total** | **14,300** | **1,000** | **500** | **950** | **80** | **12,150** | **700** |

- Confirm three combined payments A $5,150, B $4,900 and C $2,100. No additional payment for the $1,000 direct rent. Verify the OWNER-003 adoption path and repeat from a clean fixture using creation. Finance shows $15,300 operating receipts, $14,800 after expenses and $13,770 after $1,030 assessed fees. Manager custody reconciles to $700 retained. No availability beyond reserves.
- Verify A closes at $260, B at $300 and C at $140. Show A only its $1,200 share of P8 where whole-property access is absent. C's fee and payout are absent from A's internal recipient preview, PDF, index, ZIP and manifest.
- Finalize three statements and record manual delivery. Save the exact bytes, source identities and approved versions. One owner's later correction must leave the other artifacts unchanged.

### July · exceptions and partial settlement

Start from June as originally issued. Repeat June rent amounts and terms except P1 pays $1,200 of $2,000. No repeat repairs. Record the following events. Do not use another property's funds to resolve the P4 deficit.

| Account | July changes and expected outcomes | Closing held | Open commitment |
|---|---|---:|---:|
| A/P1 | Manager receives $100 refund for June repair. Manager advances $700 for a new repair. Reimburse $400, withhold $96 and pay $804. Tenant still owes $800 and advance remaining is $300. | 100 | 0 |
| A/P2 | $1,000 direct rent and $80 direct fee as before. | 0 | 0 |
| A/P3 | Approve $3,000 gross including $240 fee. Only $1,000 of $2,760 net clears. No fee collected yet. | 2,100 | 2,000 |
| A/P8 | Withhold $90 and pay $1,110. | 60 | 0 |
| B/P4 | Withhold $100 and pay $1,400. The $1,500 rent then returns NSF. Fixed fee remains valid. Open shortfall review. | −1,400 | 0 |
| B/P5 | Approve $1,200 gross including $100 fee. Outcome of $1,100 payment unknown. Hold full commitment. | 1,300 | 1,200 |
| B/P6 | Withhold $100 and pay $2,900. | 100 | 0 |
| C/P7 | Receive $500 owner contribution earmarked for roof work. Withhold $100 and pay $1,500. | 600 | 0 |
| C/P8 | Withhold $60 and pay $740. | 40 | 0 |
| **Total** | **No further available payment. Signed aggregation must not mask P4.** | **2,900** | **3,200** |

Check $700 opening + $13,500 manager rent − $1,500 return + $100 refund + $500 contribution − $400 reimbursement − $546 collected withholding − $9,454 payments = $2,900. No custody deduction for the initial business-funded repair. Fees assessed $966, collected $626 including $80 direct, outstanding $340. Keep P4's negative $1,400 distinct from its $1,500 gap to reserve target. Block B's consolidated finalization during payment uncertainty. A's documented pending amount may appear on a reconciled statement. C is independent.

### August · transition, recovery and historical correction

Run through August 5 before new August rent or recurring fee assessment. Inspect each transition before advancing.

1. Confirm the July P5 attempt failed with independent evidence. Retain its commitment. Complete a replacement $1,100 payment and $100 fee on August 1. B/P5 returns to $100. A/P3 clears $1,760 and $240 fee on August 1. A/P3 returns to $100. The $340 in July obligations is now settled. Do not count the $340 as July collections.
2. B contributes $1,500 to P4 on August 2. B/P4 returns to $100. No rental income is created. Resolve the funding exception while preserving the tenant's outstanding debt. Total held is now $1,200 with no pending commitments.
3. Effective August 1 transfer C's P7 and its interest in P8 to B with explicitly confirmed new zero positions. Preserve C's $600 and $40. Amend A/P1 to 7% prospectively. A preview of a new $2,000 eligible August rent gives $140 without posting. Prior $96 stays unchanged.
4. Release C's reserve and roof restriction with approval after reconciling all commitments. Capture a verified backup immediately before C's final external payment. Pay C $640 on August 3. Held becomes $560. C closes at zero. Prepare C’s final statement with the $640 payment and zero retained balance. Confirm former-owner archive readiness only after clearing all outstanding obligations. Restore the earlier snapshot in isolation. Although C's payment is absent, block ordinary execution. Record the one missing payment against external evidence through recovery and clear the live generation. Expect $560 again with exactly one effective payment and no new transfer.
5. Correct June P1 repair from $300 to $250 with the $100 July refund still valid and linked through correction lineage. June A/P1 closing becomes $150. A's revised June closing is $310 and total June closing is $750. July's reconciled opening increases by $50 and closing becomes $2,950. August held becomes **$610**. A/P1 now holds $150 with an unpaid advance of $300. No extra cash receipt or automatic payout. Review downstream impact once without duplicating the bridge.
6. Preserve A's delivered June v1 and issue v2 with +$50 explanation. Review July A's opening, flag any affected later approvals and require separate redelivery. B and C's June documents remain byte-identical. Verify C's historical access separately from B's new grants. Until portal delivery, exercise negative access tests and prove that no portal route exposes statements. Once qualified, revoke a grant and deny subsequent retrieval.

## 22 · Integrated release proof, 3–5 sessions

| Risk | Required test and outcome |
|---|---|
| Authority | Direct endpoint, generic file access, stale role, onboarding Editor, other workspace and altered batch selection fail before effects. Test solo approval, supported recent authentication and unavailable methods. |
| Competing writes | Two approvals target the final available amount. Race withholding against direct fee application. Reconcile a lost response with the same key and reject a changed payload. One economic effect survives. |
| Rollback | Inject failure after one transfer leg, before fee application, before mandatory audit and after PDF publication. No half-settlement, abandoned commitment or accessible unapproved file. Verify cleanup recovery. |
| Correctness | Additional fixtures cover unequal cent splits, unknown occupancy, partial vacancy, minimum top-up, prepaid and unapplied amounts, mixed ownership, zero-net completion, actual owner payment return, stop check and genuine duplicate payment. |
| Recovery | Repeat generation change, interrupted batch, missing off-host evidence and restored earlier versions. Check ordinary execution stays fenced. Run shared validators on valid and deliberately inconsistent snapshots. Record offline skips. |
| Browser | Real temporary workspace, two sessions, desktop, tablet and mobile, both themes, keyboard and screen reader. Recover a draft, navigate from Home, expand a summary, return from source, compare totals, inspect actual PDF and ZIP. Verify every old Money route. |
| Scale | Measure 10/25/50/100 units including long histories. Compare read counts per page and detect N+1 loading. Slow one report and verify unrelated actions remain responsive. |
| Usability | Aim for balance in two navigation actions and source in three, routine payout under one minute, external entry under 30 seconds, routine statement review under two minutes and fee/distribution preparation for ten straightforward owners under ten minutes. Exclude real reconciliation and settlement waits. |

Record observed totals, pass/fail evidence and unresolved issues per gate. Any unexplained cent, unauthorized disclosure, duplicate effect, silent omission or recoverable payment that could be sent twice blocks release. Treat timing goals as measurements until demonstrated.
