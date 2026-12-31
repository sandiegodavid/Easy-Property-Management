# Management fee collections and Money reports

> **Historical record.** Keep the delivered report checkpoints below. [Owner accounting](../../active/owner-accounting/README.md) supersedes the remaining fee design, navigation and delivery sequence.

**Original status:** Money snapshot and core Reports implemented. Owner money awaits OWNER-005 and its source workflows. See the [implementation checkpoint](#implementation-checkpoint).

References: [Backlog](../../FEATURE_BACKLOG.md), [Finance reporting](../../modules/finance.md#reporting-semantics), [Owner accounting](../../modules/owner-accounting.md), [Operator experience](../../ui/operator-experience.md).

## Home · Money snapshot

Rename **Recorded money** to **Money snapshot**. Default to **This month to date**, show the exact inclusive dates and property scope, and preserve a custom period when the operator changes it. Show three figures that link to their source records.

| Figure | What it shows | Opens |
| --- | --- | --- |
| **Operating receipts** | Rent and late fees received during the selected period. Show the two components beneath the total. | Income & expenses, filtered to the receipt records behind the figure. |
| **Net expenses** | Paid expenses minus expense refunds received during the selected period, using each refund's own received date. | Income & expenses, filtered to the contributing expenses and refunds. |
| **Security deposit obligations** | The current recorded deposit obligation across all dates, with its own **As of** date. Preserve signed reconciliation values and make exceptions visible. | Security deposits, focused on current balances for the selected properties. |

Use **Security deposit obligations** because the balance includes funds still held on active leases as well as amounts payable under approved settlements. Show approved refunds awaiting payment in deposit detail or the relevant action queue. **View reports** opens Income & expenses with the same period and property scope. **Needs action** shows overdue rent, unpaid late fees for the same rent period, and total due on one row. The rent link opens the rent period and each fee link opens the matching assessment. If the fee has no overdue rent row, it appears separately with its remaining balance. The Outstanding balances report links to the same records. Changing the Money period leaves action queues and all-date deposit balances independent of that period.

## Money → Reports

Rename the visible **Reporting** tab to **Reports** and preserve existing reporting URLs and drill-down links. Open **Income & expenses** immediately with the default period when no dates were passed. Preserve dates, property, and report in navigable URL state. Offer **This month to date**, **Last month**, **Year to date**, and **Custom**. Put active and archived scope under **More filters**, retaining the existing all-retained-properties default. Show the scope beside the results and carry it into the records behind a total.

| Report | Main view | Drill-down |
| --- | --- | --- |
| **Income & expenses** | Show rent, late fees received, expenses paid, expense refunds, and net expenses as separate lines, then a **By property** table. Use **Operating receipts less net expenses** for the new subtotal that includes paid late fees. Preserve the meaning of the existing **Rent less net expenses** metric and its links. | Each amount opens its contributing records. For a combined tenant payment, show both allocations and count only the applicable portion in each category. |
| **Security deposits** | Show deposits received and refunded during the period. Separately show current deposit obligations with their own **As of** date. | Open lease deposit accounts with receipts, credits, deductions, refunds, and settlement status. |
| **Outstanding balances** | Show current open rent and unpaid assessed late fees separately by property, unit, and lease, with days overdue where applicable. Give the report its own **As of** date and use property-local due dates. | Open the rent period or fee detail with allocations, waivers, and payment or follow-up actions. Historical as-of reconstruction requires a separately qualified read. |
| **Owner money** | With OWNER-005, show **Management fees collected** by owner and property for the period, with direct and withheld amounts visible. Add fees due and current outstanding balances when fee obligations are tracked. Owner contributions and disbursements belong in separate lines as their source workflows become available. | Open the original fee receipt or linked owner payout. Owner statements show the fee and collection method from the same records. |

Finance supplies exact totals, dates, and source records. The browser formats those totals and fetches paginated detail when requested. Keep loading, empty, unavailable, and stale results distinct. Keep report filters on retry. Preserve Home/Reports parity for identical scope and captured facts, and signal when changed records require refreshing a drill-down. Keep reports for unavailable capabilities out of the selector until their sources are ready.

Tenant receipts such as parking, pet fees, and utility reimbursements can appear as **Other operating receipts** once explicit recording categories and reporting sources exist. Operating receipts initially covers rent and late fees. Keep security deposits and owner transfers separate from property operating activity. Fees collected from owners are income to the management business and appear under Owner money.

## OWNER-005 · Management fees

Owner accounting owns the fee, collection, allocation, and payout link in the operator's business workspace. Portfolio supplies the owner/property association for the relevant period. Finance supplies canonical rent and expense facts when used as a calculation basis. Operator UI and statements consume the same source-owned records. Use exact USD cents and standard command recovery, correction history, and audit.

### Direct owner payment

From **Money → Reports → Owner money** or the owner's Money context, choose **Record management fee payment**. Select the owner, record the received date, amount, method and optional masked reference, and allocate the amount to one or more of that owner's properties or fee periods. Show the allocation total before confirmation. The initial manual workflow can record an externally agreed fee already paid. When charges are tracked, link allocations to those charges and show the remaining balance. Use the received date for collections reporting and retain the fee period separately.

### Withholding from owner payouts

In **Review owner payout**, show the amount available before fees, each fee to withhold, and the net payout. For example, show **$2,000 before fees**, **$150 management fee withheld**, and **$1,850 paid to owner**. The committed payout and its fee collection must reconcile in the same transaction. Draft and pending payouts can preview the deduction. Count the fee as collected only when the payout is recorded as completed, on its effective payout date. A payout with fees and zero net amount requires explicit confirmation and the same completed record. Correcting or voiding a payout must reconcile the linked fee collection and reopen the affected fee balance where applicable.

### Agreements, statements, and boundaries

- Add configurable, effective-dated fee agreements and rules under OWNER-005. Review calculated charges against their agreement version and source period before posting. Keep assessed amounts, collections, and outstanding balances separate so editing an agreement cannot change posted history. Match previously recorded direct payments to later charges by allocating the existing receipt once.
- OWNER-001 statements consume the same owner-scoped fee and collection facts after they exist. A withheld fee explains the difference between gross and net payout and must not be subtracted again. A direct payment appears as a separate fee payment. Carry owner and property scope into every drill-down and exclude another owner's records.
- PAY-002 owns future processor execution. Manual recording works for externally completed payments and is independent of a processor or portal. A future settled processor payment must reconcile to one OWNER-005 collection, including when the operator has already recorded it.

## Delivery sequence

| Order | Deliverable | Acceptance |
| --- | --- | --- |
| 1 | Implemented · Money snapshot and core Reports refinements using FIN-003 and FIN-009. | Home shows the three figures with clear period versus as-of scope. A combined rent and late-fee payment counts each portion once. Changing the period changes receipts and expenses and preserves the current deposit obligation for the same captured data. Existing and new metric links reach matching source totals. |
| 2 | Implemented · Outstanding balances using rent and late-fee source reads. | Partial payments, late-fee waivers, and property-local due dates produce the correct remaining amounts and actionable links. Queries use bounded pages and set-based reads across properties and leases. |
| 3 | OWNER-005 direct recording and Owner money view. | One payment splits across properties or periods of the same owner. Reject invalid ownership, mismatched sums, and invalid amounts. Retry after a lost response returns the same result. Corrections and backup/restore preserve the receipt, its allocations, and report parity. |
| 4 | OWNER-005 withholding integrated with OWNER-002 and surfaced in OWNER-001 statements. | Verify $2,000 gross less $150 withheld produces $1,850 paid and $150 collected exactly once. Failed or pending payout contributes no collection. Simulate a failure between the payout and fee writes and verify both roll back. Concurrent or duplicate commands cannot collect the same balance twice. |
| 5 | OWNER-005 agreement-based calculation and fee balances. | Effective versions produce explainable charges. Partial payments, adjustments, and voids reconcile due and collected totals. Reporting and statement drill-down identify the source charge, agreement version, and collection. |

OWNER-005 keeps OWNER-002 as the dependency for the full feature. The manual direct-payment increment can be built first. The Home and core Reports changes can ship independently of OWNER-005. Agreement formula choices and implementation schema are follow-up design details.

At delivery, update the operator manual and the Home/Reporting assertions in the UI interaction plan and hosted smoke suite to match the new labels and metrics.

## Implementation checkpoint

December 3, 2026. Home and Reports use the existing Finance snapshot and ledger
reads. The combined operating metrics include paid late fees and preserve the
legacy rent-only metric. A deposit obligation remains a current all-date balance.
The property breakdown and report source links preserve scope, period and revision.
Outstanding balances reads current rent due and assessed late-fee balances on
separate cursors and shows the capture time of each read.

| Validation | Coverage |
| --- | --- |
| Calculation and integrity | 64 focused Python tests passed. The 7 Home money and late-fee receipt tests also passed after extending partial-balance assertions. Coverage includes combined receipts, signed amounts, independent deposit balance, scope, and the Home snapshot query budget. |
| Operator workflow | 12 focused Chromium checks passed against the packaged wheel. They cover defaults, invalid range correction, stale drill-down recovery, money parity, current balances, deposit-account navigation, and settled light/dark Home palettes. |
| Future work | OWNER-005 collections, OWNER-001/002 owner statements and disbursements, and uncatalogued non-rent tenant receipt categories await their source workflows. |

The Home accessibility test observed a brief contrast drop while the existing work-card backgrounds were transitioning between themes. The test now evaluates each settled palette. Theme transition styling is a separate UI issue.

### Home late-fee checkpoint

December 3, 2026. Finance supplies a separate late-fee attention source on the
same snapshot as the other Home work. Each assessment uses one row and the
existing bounded count and continuation mechanism. The query budget allows two
additional set-based reads for the live action feed. Partial payments and
waivers reduce the row balance, voided receipts restore it, and paid, fully
waived, or voided assessments leave the list. The fee record reuses the Finance
payment and recovery workflow. No database schema change is required.

Validation passed on the packaged local app. The focused Chromium workflow
opened the assessment from Home, recorded a partial payment, returned to the
reduced balance, and confirmed the row disappeared after final payment. Three
focused Chromium tests and 89 focused Python tests passed, along with Ruff,
frontend lint, formatting, type checking, and generated contract checks.

### Grouped rent and late-fee checkpoint

December 3, 2026. Home groups by the exact rent expectation on the shared Finance
snapshot before counting and paginating the action list. The rent row includes
every positive fee balance attached to that overdue period and displays the
first three fee links, with a link to the rent period’s late-fee list for the
rest. Payments and waivers reduce the amount. Once rent is settled, a remaining
fee returns to the standalone action list. The implementation preserves the
existing Home query count and requires no database schema change.

Validation passed with 64 focused Python tests and three Chromium tests on the
packaged local app. The browser checked both grouped totals after a partial
payment and opened the fee through its own keyboard-accessible link. The
backend checked continuation, bounded query count, and the standalone fee after
rent is paid. Ruff and frontend lint, formatting, and type checks passed.

### Money snapshot report navigation checkpoint

Each Home tile and its matching choice in Money → Reports use the same Finance
read and report view. **Operating receipts** and **Net expenses** open source
records for the selected period and scope. **Security deposit obligations**
opens the current deposit account list across all recorded dates. Each tile
selects the matching dropdown option. Changes to dates or property retain
the selected report and reset its pagination and revision. The return button
opens the corresponding summary with filters preserved.

Four focused Chromium tests passed on the packaged app. The parity test
compared the Finance endpoint, filters, and total for both entry points on
all three tiles, and verified that period changes retain the selection.
Frontend lint, formatting, and type checks passed. Subsequent report
refinements consolidated the filter panel, summary cards, property comparison,
deposit account views, and current balance totals (see [Finance guide](../../modules/finance.md#summary-reads-and-query-boundaries)).
