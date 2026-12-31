# Owner accounting · shared financial and execution rules

**Planned contract for [all slices](README.md).** [Persistence](../../platform/persistence.md) · [Command history](../../platform/command-history.md) · [SEC-002](../SEC-002_DESIGN.md) · [Finance](../../modules/finance.md) · [Files](../../modules/files.md)

## 1. Reconcile four different questions

| Question | Answer |
|---|---|
| What did the property generate? | Recorded operating receipts less net paid expenses. Show posted management cost net of corrections separately. The result after assessed fees mixes recorded cash activity with obligations. Label it accordingly. |
| Who is entitled to it? | Effective, confirmed component allocation. The actual payer or recipient may differ. |
| Where is the money? | Management custody includes restricted tenant funds, recorded owner funds and separately identified unresolved amounts. Track management business money separately. Exclude direct owner receipts. A custody reconciliation covers recorded activity only. |
| What can be distributed? | Cumulative eligible owner funds through the selected cutoff, limited by current eligibility, reserves, holds, commitments and authorized deductions. |

For $10,000 of property receipts, $2,000 paid directly to owners leaves $8,000 received by the manager. $7,000 eligible, $700 prepaid and $300 unapplied account for that $8,000. Only $7,000 enters owner funds. Subsequent release moves value out of the tenant restriction once. It never records another receipt. Treat security deposits separately. A discrepancy between economic allocation and physical recipient requires reconciliation.

Use these identities per account and in aggregate. Positive values below denote magnitudes unless stated otherwise.

- **Opening held + eligible receipts + contributions + received owner refunds + transfers in − funded expenses − completed payments − actual withholdings − reimbursements − transfers out ± corrections/returns = closing held.** A direct owner payment or expense has zero manager-held effect. Only a non-overlapping funding component enters this equation.
- **Current free funds = held − unreleased commitments − distinct holds − protected operating reserve.** Keep required target, actual funded portion and shortfall separate. Use the full applicable target to test ordinary payout capacity. Earmarks cannot overlap the protected portion. An underfunded target is a shortfall, never a manufactured debt. Keep signed shortfalls visible.
- **Additional settlement capacity** uses the lesser of still-eligible cutoff funds and current free funds, floored at zero. Trace consumption of prior funds since cutoff, including later commitments and expenses. A later receipt must not replenish an exhausted earlier pool for the old cutoff. Apply a consistent oldest-eligible-first consumption order within each account unless a specific funding reference controls. Preserve links for reversal. Never sum independently spendable monthly balances.
- **Net available to pay = settlement capacity − selected eligible advance repayments − selected authorized fee withholding**, floored at zero. Reserve only amounts that fit. Prioritize restrictions and existing commitments, reserve, approved advances, fees, then distribution. Agreement may change advances versus fees. Prior committed deductions are already reserved.
- **Approved gross = net to recipient + reimbursements + withholding.** During fulfillment reconcile gross to completed owner payments, realized deductions, outstanding commitment and explicitly released amounts. Track re-openings separately. A completed settlement releases its remaining commitment and posts deductions exactly once. No duplicate reserve, expense, fee or cash effect.
- **Charge balance = posted amount + adjustments − waivers − effective applications.** Show excess as owner credit. A refund settles credit without reducing the charge again. Direct receipts equal applied plus unapplied plus amounts returned or otherwise resolved. Reserve a claim against a charge during payout approval so direct applications cannot consume it too.
- **Inter-property transfers** net to zero for one owner. A reversal offsets the applicable original effects and references them. A real subsequent return or refund is a new dated fact. Disclose unexplained differences. Block affected operations rather than balancing with a fabricated entry.

## 2. Dates and arithmetic

Store exact USD integer cents, explicit signs by movement kind and fixed-precision rates. Use decimal intermediates, round half up once at the agreed calculation scope, then split cents by largest remainder with a stable recorded allocation order. Three equal shares of $100 produce $33.34, $33.33 and $33.33. Use exact weights where percentages cannot represent equal thirds. Distinct beneficial, expense and fee allocations must each fully account for their applicable component, including any operator interest. Keep original components and residual allocation evidence.

Capture one UTC instant and property-local dates. Use inclusive statement date labels and half-open effective intervals internally. Store date basis and zone for each property. Distinguish service, receipt, allocation, eligibility, assessment, approval, issue, completion, correction, return and publication dates. Consolidated reports use the same local date labels per property. A payment spanning properties has one confirmed effective business date with consistent allocation postings. Reject ambiguous dates before confirmation.

Current corrected facts can differ from the facts known when an earlier statement was issued. Keep effective date, recorded instant and source version independently. Never derive earlier outstanding balances from today's remaining balance.

## 3. Command and concurrency contract

Each design names proposed resource families under `/api/owner-accounting`. Keep OWNER-003 endpoints intact. Use generated strict request/result contracts. Derive identity, workspace and role from the live server context. Validate all objects within that scope, including evidence IDs, child commands, downloads and operation lookup.

- Reads use one deferred snapshot and captured instant per response. Return scope, period, as-of, coverage, exclusions, totals, bounded cursor, source revisions and typed reasons with resolution links. Recheck cursors across requests. Reject drift or offer a fresh review. Never hold a transaction open between HTTP calls.
- Preview returns the canonical operation set, policy version, amounts, affected recipients, source revision vector and calculation fingerprint. Do not persist casual reads as official records. Save shared proposals independently from private unfinished forms. A financial approval binds the exact reviewed version.
- Commands use stable UUID keys and canonical business fingerprints. Authenticate and authorize first. Return immutable original results for exact replay before rechecking mutable domain conditions. Reject changed key reuse. Enforce economic uniqueness independently of keys. Validate scope, revisions, funds, live capabilities and restore generation under the writer and commit guards. Save effects, correlated audit, operation marker and original result in the same immediate transaction. No provider call while holding the writer.
- Use shared command specs, retained chain validation, OPS preparation and owning receipt lookup. Map errors through the shared API policy, including 403 for authority, 409 for stale/reused keys, 413 for oversized input and 503 for unavailable authorities. Preserve edits on rejection. An unknown application submission requires original-key lookup. An unknown bank outcome requires external reconciliation even after the application command is known to have committed.
- Every affected source event must reconcile to posted, excluded, deferred or unresolved components exactly once. Missing business information creates a durable scoped issue in the valid source transaction. A broken posting invariant, missing required audit or unavailable required module aborts the entire write. Finance and Owner Accounting fail closed when degraded. Independently healthy unrelated functions remain usable.

## 4. Authority and execution

Use explicit capabilities in SEC-002. Primary and Administrator may also perform ordinary Editor work. A client-owner grant is a different authority. Restricted onboarding members cannot prepare official financial operations, approve, access issued statement artifacts or disclose packages. Platform Admin has no ordinary business access.

| Action | Allowed workspace roles |
|---|---|
| Internal financial reads and internal statement facts | Reader, ordinary Editor, Administrator, Primary |
| Prepare agreements, routine calculations, payouts and statement drafts | Ordinary Editor, Administrator, Primary |
| Confirm terms and allocations, post charges or adjustments, confirm funds, approve/complete/cancel payouts and reverse financial records | Administrator, Primary |
| Finalize, supersede, withdraw, disclose and download owner-facing artifacts or payout register | Administrator, Primary |
| Exceptional restricted-fund release, overpayment exception and financial restore clearance | Primary |

Apply the narrower financial command policy only to new owner actions. Preserve ordinary source permissions. Allow solo approval, record preparer and approver separately. No owner consent inferred beyond confirmed arrangements. Exceptional authority requires evidence or explanation. Reserve normal authenticated work for routine entry. Require fresh action-bound verification for payout or batch approval, changed recipient, financial reversals and restricted or excess-fund exceptions. Use one exact challenge per action or frozen batch, capped at five minutes. A fee approval cannot authorize a payout. Only qualified sign-in methods may step up. Preserve review and explain unavailable verification before dispatch. Never substitute ordinary login.

Run expensive reads, PDF and package preparation asynchronously with bounded workspace and host capacity, private temporary storage, cancellation, cleanup and recoverable claims. Workers receive purpose-limited preparation authority, never reusable browser credentials. Retry only safe transient work with bounded jitter and deadlines. No independent financial approval worker. Use authenticated bounded request chunks with live authority and per-child atomic transactions. Bind a one-use batch challenge to an immutable manifest, actor, session, deadline and generation. Track consumed child keys. Each chunk rechecks the grant and remaining exact selection. Pause on expiry, logout, transfer, role loss, restore or material change. Reconcile uncertain children before continuing. Fresh review covers only unresolved or changed work. A failed group cannot undo other owners' committed results.

## 5. Integrity, restoration and release

Define typed records with workspace-scoped IDs, foreign keys, state checks, revision and unique business effects. Index account/date/order, source/event, open exceptions, commitments, due status and statement dependency references. Add exact latest DDL, store dictionaries, command specs and validators together at implementation. No parallel old schemas. Share runtime and read-only CLI validation. Test all positive cases plus broken links, allocations, receipt chains, orphan postings, invalid agreement overlaps, over-commitment at approval, reversal branches and altered statement snapshots. A subsequent real deficit must be explainable. Missing optional evidence, storage unavailability and unresolved inputs differ from corruption.

After a restore, compare live hosted restore generation with the last Primary clearance for that workspace. A mismatch fences new affected execution even when the backup contains no payment history. See [recovery procedure](OWNER-002_DESIGN.md#recovery-after-restore). Validate consistent copies, provider availability separately and explicit skips for offline evidence. Preserve prior historical PDFs. Never silently restore disclosure authority.

Each slice must exercise valid and invalid combinations, changed keys, lost acknowledgments, commit rollback, concurrent access, persistence and restore, role bypass, current-snapshot [export coverage](../DATA-004_CSV_CONTRACT.md), source links and query budgets. Register each enabled attention source and recovery action. Measure set-based reads at 10, 25, 50 and 100 units before introducing balance snapshots. No nightly materialization or extra task infrastructure by default.
