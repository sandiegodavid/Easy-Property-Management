# Rent, late fees, expenses, deposits and money summaries

**Planned [ONBOARD-003](../active/onboarding/ONBOARD-003_DESIGN.md).** Opening positions require separate noncash source records and explicit coverage. Keep them distinct from receipts, allocated income and generated rent expectations.

## Authority and money representation

Finance owns immutable rent expectations, recorded receipts/allocations, actual paid expenses/refunds, prepaid checks, deposit accounts/settlements and financial summaries. Currency is USD. Store integer cents, calculate with exact decimal rules and expose canonical decimal strings; browser floating-point sums are not authoritative.

Lease terms are read through source-owned transactional ports. Lease execution never creates expectations or payments. Operational repair estimates/quotes and pending owner reports are not spending or income. Financial corrections retain void/replacement history and original operation results.

## Rent schedule and receipts

The operator synchronizes one explicit Lease term and confirms its schedule anchor. Monthly cadence uses the configured due day with per-month clamping; weekly cadence uses seven-day intervals. Covered periods are inclusive. First/final stubs use actual calendar-day proration with decimal half-up rounding and a reconciled final rounding remainder. Exclusive Lease end/move-out becomes the preceding covered date; explicit rent-responsibility end is inclusive.

Expectations retain source term, dates, amount and generation decisions. Later contract changes do not overwrite them. Record one receipt and explicitly allocate it across eligible expectations; allocating never creates additional income. Partial/unpaid/late classifications use server facts and property-local dates. Likely duplicate payments require operator review.

An operator can start tracking at a later complete rent period. Preview and synchronization use the same cutoff. Later extensions use the first recorded period by default, keeping earlier periods outside the schedule unless explicitly selected. The lease's rent-coverage read distinguishes active contiguous coverage, its next uncovered date, gaps and voided periods. Move-out review also counts existing charges beyond the responsibility date and remaining scheduled checks.

The read-only `POST /api/leases/{id}/rent-expectations/preview` shares synchronization's schedule planner. It returns up to 240 new/retained periods, exact rounded amounts and day fractions, term/responsibility boundaries, Property time zone and captured rent-ledger revision. Voided snapshots remain explicitly labeled. It writes no expectations, receipts or audit events. Synchronization rechecks the ledger revision and immutable schedule inside its normal write transaction.

Blocking schedule conflicts return a typed 409 with the approved and proposed boundaries, the total affected records, and up to ten affected periods. Preview reads received amounts and linked prepaid checks in batches after bounding the result. The operator can open those records before retrying. A blocked preview or synchronization leaves the ledger intact.

The browser requires a term, preview and billing-cycle/period confirmation. Changed request inputs invalidate approval. Responsibility overrides require their own confirmation and reason. The preview shows new charges first and makes existing charges available on request. Rent lists provide named rental, payment-status, property-local timing and due-range filters. The expectation read returns property and rental names from the existing batched lease/portfolio context and the receipt method kind from its existing allocation join. The period detail shows applied payments, receipt links and retained timing and voided-payment history. **Find a payment** uses the receipt collection's received-date and exact-amount filters. The property picker and rent queue use their own bounded reads.

Receipt entry uses exact dollar-to-cent conversion, fixed USD, a property-local current-date default and a bounded period checklist. Opening from a rent period prefills its outstanding balance and allocation. In a new form the single automatic allocation follows the amount up to the current balance until the operator edits an allocation or changes the selected periods. Resumed forms retain the saved allocations. Totals guide editing. Incomplete amounts and mismatched totals remain saveable drafts, while submission enforces the financial command. A replacement starts from the voided predecessor, and the last non-voided receipt supplies an editable actual-method suggestion for a new receipt.

New rent-receipt command results include `periodOutcomes`: each allocated period's dates and remaining balance captured in one set-based projection inside the write transaction. This presentation snapshot belongs to the immutable original command response, not a current ledger read; later payments/voids do not change the saved confirmation. Domain entities, allocation policies and database tables are unchanged. See [receipt workflow and focused validation](../ui/workflows.md#record-rent-receipt).

Each receipt freezes the actual payment method: external automatic bank payment, transfer, check, cash, online or other, with safe masked references. The last receipt may provide an editable suggestion, not an expected method. Rent and prepaid-check mutations share the Lease rent-ledger revision, UUID keys and read-only command recovery.

The prepaid check detail and Scheduled checks queue use a shared deposit-action projection. The queue requests it with `includeActionContext`; ledger allocations, receipt matching, and payer participation are read in batches for each result chunk. The projection uses the property-local date and explains whether to deposit, link an existing receipt, wait, or review a blocker. Write commands revalidate the action against the current ledger. Scheduled checks with a changed rent amount move to Needs review. The original check amount stays recorded. The schedule and replacement forms require a full unpaid period at its original amount.

The receipt form explicitly records money already received; automatic bank payment means an external arrangement, never debit authorization or a live connection. `GET /api/leases/{id}/rent-receipts/payment-method-suggestion` supplies the latest non-voided receipt's snapshot or 204. The operator can edit it; a replacement instead starts from its voided predecessor. Changing kind clears method-specific label/reference/note fields. Other requires a trimmed 1–200 character explanation, retained and shown with that receipt; other kinds have no Other note.

Optional labels are at most 100 characters. Optional references are trimmed, at most 80 characters, and use an optional plain ASCII label, at least two • or * mask characters and at most four final ASCII digits. Examples are `•••• 1234` and `Check •••• 9182`; cash normally has no reference. The source-owned safe-reference pattern is shared by domain commands, HTTP validation and recoverable receipt drafts. Invalid raw references cannot become saved form data or receipt metadata. Labels/references/notes remain contextual, and no payment accounts, credentials, initiation or expected-method records are added.

### Rent adjustments, recurring add-ons, rolling generation, unapplied credit and NSF (`FIN-011`)

- **Tenant credit preview:** The selected amounts and application date use the same allocation planner as posting. The plan accounts for existing receipt-to-period allocations before assigning any of the available credit.
- **Rolling schedule ensure:** Operator-triggered `POST /api/leases/{id}/rent-expectations/ensure` generates missing rent periods through the requested horizon using the shared schedule planner, historical cutoff rules, and idempotency-key recovery.
- **Recurring add-on charges:** Structured term add-ons (`lease_term_recurring_charges` — `pet_rent`, `parking`, `storage`, `utility`, `other`) snapshot onto created `rent_expectations` (`recurring_charges_minor` and `charge_breakdown_json`), honoring each add-on's `prorate` flag alongside the term's proration rule.
- **Period credits and one-off adjustments:** `rent_expectation_adjustments` stores append-only, voidable credits (`concession`, `repair_credit`, `habitability_credit`, `deposit_applied`, `other`) and charges (`utility_pass_through`, `nsf_fee`, `other`) per period, updating outstanding balance without mutating the original billed expectation.
- **Overpayments and unapplied tenant credit:** Funds received above the allocated period balances remain as explicit unapplied credit on the receipt and can be allocated later to open periods (`rent_receipt_allocations.applied_on`).
- **Returned / NSF receipts:** Receipt reversal distinguishes ordinary `operator_void` from `nsf_returned` (requiring a `returned_on` date on or after `received_on`), with optional handoff to record an NSF fee adjustment.

## Lease late fees

Finance records policy versions, calculated charges and late-fee receipts separately
from rent. The Operator can configure, review, assess, waive and correct charges
and record a fee-only or combined receipt. [Lease late fees](late-fees.md) owns
calculation, API, persistence and portal/payment integration contracts.

Home → Needs action reads positive balances from active assessments using the
same settlement projection as the late-fee queue. Balances reflect waivers and non-voided receipts. The rent reader groups fees
by expectation before Home counts standalone fees. On the bounded rent page,
one set-based read includes the exact fee total and up to three assessment
links per overdue rent period. Fees without a matching overdue rent row remain
standalone. Both reads share the same snapshot and property scope.

## Prepaid checks

One future-dated check covers exactly one complete expectation period and eligible lease payer. Scheduling creates a property-local reminder, not income. Deposit eligibility is derived from the local day. Explicit deposit validates open amount and atomically creates/adopts the compatible receipt, allocations and Task effects. Return voids the linked receipt atomically. Void/replace retains nonbranching lineage; a never-deposited replacement has no receipt or deposit event.

The Scheduled checks view puts checks whose printed date has arrived ahead of future checks and history. The directory applies Property, Lease, Space, payer, expectation, lifecycle and printed-date eligibility filters before reading the page's action context. Detail and command review display property-local date context, period, payer, reminder and correlated receipt. Future checks have no detail deposit action. Finance supplies a read-time review title to Home and Tasks when a check is blocked or has a receipt available to link. Acknowledging a reminder leaves financial state unchanged.

Scheduling selects an open, complete and non-prorated period and an eligible payer on the property date. Receipt adoption requires explicit confirmation and Finance revalidates it in the write transaction. The recorded receipt date must match the deposit date and be on or after the printed check date. When both records show masked reference digits, the visible suffixes must agree where they overlap. Finance creates a new receipt when the operator chooses deposit without an existing receipt. Returned or voided check replacement prefills the predecessor, and lost deposit responses reconcile the original command key.

Prepaid API and unfinished-form contracts apply the same trimmed safe-reference grammar as actual receipt methods, including replacement. No raw check/account/routing number or check image is accepted. FIN-007 acceptance evidence is in the [October 13 completed record](../archive/designs/FIN-007_DESIGN_COMPLETED_2026-10-13.md); browser context is owned by [check-context.tsx](../../application/apps/web/src/workflows/check-context.tsx).

## Actual expenses and refunds

An Expense is confirmed paid spending for one Property and optionally one of its Spaces, with category, durable payee, payer and optional Provider. Categories have their own catalog revision/receipt namespace; HTTP recovery uses `GET /api/expense-categories/operations/by-key/{key}`, while application readers retain operation-ID lookup. Expense/refund commands share Expense revision; category changes never rewrite Expense history.

Evidence is linked after the Expense exists through Files. Estimates, invoices not yet paid and recurring payables are outside this actual-spending record. Corrections explicitly void/replace; refunds have their own received date and retained history. Do not use an Expense detail's lifetime net amount as a selected-period total.

The browser shows named Property/Space/category context, paid-to and payer facts, refunded/net amounts, active evidence and lifecycle status. Filters cover Property, Space, category, Provider, payer kind/Party, paid-date range, evidence and voided history. Creation offers bounded Property/Provider choices, limits Spaces to the selected Property and displays its local time zone. A Provider replaces the merchant-label choice; a Party payer must have owned the Property on the paid date. Archived references require explicit historical confirmation and a reason before they become selectable.

Read-only `POST /api/expenses/duplicate-review` returns at most ten active candidates matching Property, paid date, exact amount/currency and normalized merchant or Provider identity. Money reviews these before preparing an immutable create attempt. Money and Maintenance let the operator open existing expenses or explicitly confirm a separate payment. A review token binds confirmation to the normalized payment and current matches. Creation rechecks it under the write transaction. A new match requires another review while the original receipt still governs recovery. The shared SQL predicate filters payees before applying the limit.

The committed result offers Add evidence or Skip; upload failure leaves spending saved. Evidence archival retains the link/reason in contextual history. Category correction requires its own reason, while a notes-only edit omits category fields. Expense and refund replacements prefill their voided predecessors. The correction chain retains each record’s lifecycle status and reason. Refunds are independently dated and bounded by active spending. Finance requires separate-refund confirmation for a live match on expense, received date and amount, under the same serialized write and revision fence. A replacement may link an available file from its original expense through Files after confirmation.

## Security deposits

One account per Lease snapshots an explicit term/agreed amount. Deposit receipts/refunds are separate from rent and expense money. Receipts retain payer and recipient snapshots; historical entries require explicit confirmation where applicable. No receipt is inferred from agreement alone. `DepositService` lazily ensures the underlying `security_deposit_accounts` row inside the same SQLite transaction as a lease's first deposit receipt (`POST /api/leases/{lease_id}/security-deposit/receipts`) or settlement (`POST /api/leases/{lease_id}/security-deposit/settlements`), removing any separate account-setup step in the UI while keeping `POST /api/leases/{lease_id}/security-deposit` backward-compatible and leaving same-day `lease.void` unblocked until money is actually recorded.

A settlement has draft, approved, completed and voided states. Draft deductions/credits are editable; approval freezes selected receipt membership, evidence snapshots and arithmetic. Every approved deduction requires an allowed explicit File, finalized inspection, rent-expectation, unpaid late-fee assessment (`late_fee_assessment`) or Expense source. The amount is operator-entered; evidence does not decide tenant liability. Opt-in `apply_to_ledger` on rent or late-fee deduction sources atomically records the corresponding `deposit_applied` rent adjustment or late-fee receipt on approval and reverses it if the settlement is voided.

Settlement arithmetic supports both refunds due and deficiency balances: `refund_due_minor - tenant_owes_minor = receipt_total_minor + credit_total_minor - deduction_total_minor` (with `refund_due_minor > 0` and `tenant_owes_minor > 0` mutually exclusive). Deductions exceeding held receipts plus credits require explicit `deficiency_acknowledged` confirmation. Actual partial refunds are retained payments. Completion requires exact refund fulfillment or confirmed zero-dollar/deficiency closure. A refund counted by a current completed settlement requires voiding that completion before correcting the refund, including when an earlier settlement authorized the payment. Late receipts remain visibly unsettled. Voiding a settlement preserves actual refunds. A new settlement can link to the voided record or explain the correction in the void reason and notes. The operator records the settlement deadline and source or rule notes. Account commands share the account revision.

### Deposit NSF, renewal carryover, notices, disputes and refund delivery (`FIN-013`)

- **NSF deposit receipts:** `security_deposit_receipts` distinguishes ordinary `void` from bounced `nsf_return` (requiring `returned_on >= received_on`).
- **Lease-renewal deposit carryover:** A carryover moves held funds to the signed successor without creating cash receipts or refunds. Creation and voiding fence and advance both deposit revisions in one transaction. A confirmed void retains its reason and original transfer record. Resolve approved settlements and downstream refunds or transfers before voiding. Current obligation contributions show equal and opposite transfer entries.
- **Notice delivery, disputes and unclaimed refunds:** Settlements track `forwarding_address`, `notice_sent_on`, `notice_delivery_method` (`mail`, `certified_mail`, `email`, `hand_delivered`, `portal`, `other`), `notice_reference`, and `dispute_status` (`none`, `open`, `resolved`) with dates/notes. Refunds track `delivery_status` (`issued`, `cleared`, `returned_unclaimed`, `escheated`) with status date and notes.

Draft settlement reads provide an approval fingerprint. The approval command submits the reviewed fingerprint with the account revision. Finance recomputes it inside the write transaction and requests fresh review when supporting facts changed. New approvals require the fingerprint. Existing command results retain their original replay identity.

The browser displays agreed/received/refunded amounts, signed variance, unresolved balance, Property time zone, deadline/rule notes, proposed arithmetic and frozen approval totals. The deposit directory derives next-step groups, relevant amounts and recorded deadlines from current Finance and Lease facts. It supports property, rental, lease, next-step, settlement status, deadline status and unresolved-balance filters. Group counts cover the filtered result across result pages. Party selection uses the bounded source-owned [Party selector](parties.md#api-and-disclosure); archived choices require historical confirmation and a reason. Likely receipt/refund duplicates are reviewed before submission, with explicit separate-payment confirmation and no automatic merge. Finance still rechecks duplicates and policy in the write transaction.

Optional simple-interest review uses `principal × annual rate × days ÷ 365`, inclusive start/exclusive end, and exact integer arithmetic rounded once half-up to cents. Positive principal, 1–100,000 integer basis points and 1–36,600 days are required. The operator reviews every input and the applied credit; a changed applied amount requires a 1–1,000 character override reason. Changed reviewed inputs invalidate confirmation. The server recalculates and retains the inputs, day count and result; the calculator never determines a statutory rate.

Read-only `GET /api/security-deposits/{id}/deduction-source-preview` reviews one explicit inspection, rent or Expense reference through Finance's transaction ports, checks membership and displays current lifecycle/outstanding-rent facts. It creates no source or deduction. Changed selections require review again; actual writes and approval recheck eligibility and freeze source facts. Draft settlement reads return per-deduction evidence issues for missing, unavailable or ineligible sources. The browser uses named choices from the owning reads, then previews the selected source through Finance and shows approval blockers on the affected deduction.

The draft review and deposit queue use the same approval checks for evidence, timing and proposed totals. The account queue supports deadline presets using each property's local date. The Home preview uses the same queue with a property and attention window. The settlement statement shows the reviewed receipt membership for its version and includes evidence references only when selected.

Before dispatch, the approval form compares the displayed draft with the current proposal. Reviewing changes clears confirmation. The write still checks the account revision and revalidates evidence and amounts. Settlement reads expose captured receipts separately from active receipts outside the approval, so the printable statement can explain the current account without changing the approved calculation.

Receipt/refund replacements prefill voided predecessors and retain both lineage directions. Draft evidence can be archived before deleting an incorrect deduction, while file IDs, archive reasons and association history remain retained. Evidence projections consume the shared FILE-001 metadata reader, expose availability/verification facts without provider locators, hide archived associations from normal lists and disable opening unavailable content. Approval/completion, exceptional timing, overages and recipient overrides remain explicit confirmations; recorded refunds do not send money.

## Reporting semantics

For an explicit inclusive property-local date range:

| Metric                 | Authority                                                   |
| ---------------------- | ----------------------------------------------------------- |
| Rent received          | Each current non-voided receipt once, on received date      |
| Late fees received     | Each current non-voided late-fee receipt once, on received date (separate from Rent received and Rent less net expenses) |
| Operating receipts     | Rent received plus late fees received |
| Operating receipts less net expenses | Operating receipts minus net recorded expenses |
| Expenses paid          | Non-voided paid Expense on paid date                        |
| Expense refunds        | Active refund of an active Expense, on refund received date |
| Net recorded expenses  | Expenses paid minus refunds received                        |
| Rent less net expenses | Rent received minus expenses paid plus refunds received     |

These figures describe recorded activity, not bank balance, profit or owner entitlement. A February refund against January spending belongs to February; corrected source state can restate the original date. Scheduled checks and pending owner reports contribute nothing. Deposit activity is shown separately.

Current recorded deposit obligation is all active receipts + current approved credits − current approved deductions − actual refunds, across all recorded dates. It is current at `asOf`, not a historical balance at the period end. Preserve negative reconciliation values and expose positive/negative components independently. Zero obligation does not complete a settlement automatically.

### Delivered Money navigation

Home opens period receipt and net expense detail with property scope. Current signed deposit obligations carry a separate as-of. Reports opens month-to-date Income & expenses with period presets, custom dates and retained property scope. Preserve both Rent less net expenses and Operating receipts less net expenses. Security deposits separates period activity from current obligations. Outstanding balances links due rent and unpaid assessed fees to their records. See [acceptance evidence](../archive/designs/OWNER-005_AND_MONEY_REPORTS_DESIGN.md#implementation-checkpoint).

### Planned owner accounting integration

[OWNER-007 slices 03–04](../active/owner-accounting/OWNER-007_DESIGN.md) extend FIN-002 funding and refund recipient entry and FIN-011 component-level applications, including reversals and historical coverage. Canonical source writes coordinate owner effects or exceptions on the same connection. Do not infer past balances from current FIN-003 totals. Ordinary property results exclude owner transfers and management-business receipts. Only a separately labeled view deducts posted management costs. These changes require Finance validation, owner integration, UI, export and recovery tests.

## Summary reads and query boundaries

`MoneySummaryService` provides portfolio/property totals, bounded property pages and source drill-down. Require explicit dates, maximum 3,660 days, and at most 100 explicit Property IDs. Default reporting includes retained archived Properties. No ownership-share or local-operator cash inference is made.

Read under one deferred snapshot and captured instant, using a source-owned Lease-location relation and set-based Finance aggregates. Preaggregate children to prevent multiplicative joins. Missing relationships and overflow fail the affected result; they do not silently omit or clamp money. Cursor/source revisions reject changed views. Source drill-down shares normalized scope and returns bounded data.

Money → Reports opens Income & expenses for this month to date. Period presets use the device calendar, while Finance evaluates recorded activity by property-local business dates. Portfolio and property reads default to all retained properties and support active or archived history. Home and Reports share Finance's exact metrics, source revision and scope. Existing Rent less net expenses links keep their rent-only calculation. Deposit activity is period-scoped, while current obligations reconcile all recorded dates. Account views for funds held, approved refunds awaiting payment, negative balances and unresolved accounts return matching totals and bounded pages. Metric/account links carry period, scope and source revision and clear collection-specific cursors. Changed or unavailable reads retain filters and disclose the error.

Outstanding balances shows current rent already due and positive balances on active late-fee assessments, including retained archived-property history. The reporting total uses set-based Finance reads; voided receipts are excluded and waivers reduce the remaining fee balance. Rent uses each property's local due date. Rent and fee detail are paged independently and display their own capture times. The report does not present those independent lists as a single historical snapshot.

Outstanding balances uses two current, independently paginated source reads. Rent includes non-voided balances already due in the property's calendar with property-local days overdue. Late fees include positive active assessed balances after waivers and applied payments. Each page supports a property filter and has its own capture time. This report covers retained history and uses current state.

## API families

Rent expectation/receipt/ledger routes, `/api/prepaid-checks`, Expense/category/refund routes and deposit account/settlement routes own writes. Money summary/source routes own reads. Use each router's typed contracts for exact fields and domain error codes; use Finance's command-key recovery for immutable original results. [Owner rent reports](owner-accounting.md) create/adopt receipts through Finance's transaction port, rather than writing a second income source.

## Browser workflow boundary

Money browser views separate Rent, Received rent, Expenses, Deposits, Scheduled checks, Owner reports, category administration and explicit-period Reporting. Registered forms preserve aggregate revisions and original results; actual refunds, void/replacement and settlement actions remain explicit. Evidence upload is an independent recoverable step, so failure preserves committed money. Reporting uses bounded FIN-003 source/property pages with integer USD formatting. See the [workflow guide](../ui/workflows.md) and [browser validation](../ui/validation.md) for implementation and evidence entry points.

## Implementation map

- [Domain values and invariants](../../application/apps/server/app/modules/finance/domain).
- [Use cases and application ports](../../application/apps/server/app/modules/finance/application).
- [HTTP contracts](../../application/apps/server/app/modules/finance/api).
- [Persistence and source adapters](../../application/apps/server/app/modules/finance/infrastructure).

Persistence identities below are read from the current models. Column definitions, checks and indexes live in the linked models and the [current baseline](../../application/database/sqlite-migrations/versions/0001_initial_schema.py); update them together.

| Tables                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Model definitions                                                                                             |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| `finance_command_revisions`, `finance_command_operations`                                                                                                                                                                                                                                                                                                                                                                                                                                                        | [command_models.py](../../application/apps/server/app/modules/finance/infrastructure/command_models.py)       |
| `rent_expectations`, `rent_coverage_extensions`, `rent_expectation_adjustments`, `rent_expectation_timeliness_reviews`, `rent_receipts` (with optional `payment_batch_id`), `rent_receipt_allocations`, `prepaid_checks`, `prepaid_check_operations`, `expense_categories`, `expense_category_command_operations`, `expenses`, `expense_refunds`, `security_deposit_accounts`, `security_deposit_receipts`, `security_deposit_transfers`, `security_deposit_settlements`, `security_deposit_settlement_receipts`, `security_deposit_deductions`, `security_deposit_deduction_sources`, `security_deposit_credits`, `security_deposit_refunds`, `late_fee_policy_versions`, `late_fee_assessments`, `late_fee_waivers`, `late_fee_lease_waivers` (`status IN ('active','revoked')`, partial unique active index per lease, immutability triggers), `late_fee_receipts`, `late_fee_receipt_allocations` | [sqlalchemy_models.py](../../application/apps/server/app/modules/finance/infrastructure/sqlalchemy_models.py) |

## Validation

DASH-001's source rent-attention reader projects current positive outstanding expectations using active allocations, local due dates and Finance's effective review policy. Home's recorded-money projection reuses the FIN-003 caller-snapshot reader and exact metric drill-downs; reports, scheduled checks and deposit activity remain separate from received rent. See the [Slice 5 validation matrix](../archive/validation/DASH-001_CONTRACT_EXAMPLES_COMPLETED_2026-10-14.md#slice-5-rent-attention-and-recorded-money), [rent attention tests](../../application/apps/server/app/modules/finance/tests/test_attention_reader.py) and [Home money integration tests](../../application/apps/server/app/modules/operator/tests/test_home_money.py).

FIN-001 acceptance was completed on October 12, 2026; its [completed acceptance record](../archive/designs/FIN-001_DESIGN_COMPLETED_2026-10-12.md) records the matrix and focused results. Other Finance backlog items retain their own acceptance gates. The following executable specifications are entry points for future focused validation.

FIN-002 acceptance completed on October 13, 2026: [focused matrix and results](../archive/designs/FIN-002_DESIGN_COMPLETED_2026-10-13.md). Current Expense browser implementation is in [expense-fields.tsx](../../application/apps/web/src/workflows/expense-fields.tsx), [money-command.tsx](../../application/apps/web/src/workflows/money-command.tsx) and [Money browser tests](../../application/apps/web/tests/money.spec.ts).

FIN-008 acceptance completed on October 13, 2026: [focused matrix and results](../archive/designs/FIN-008_DESIGN_COMPLETED_2026-10-13.md). Deposit-specific browser review is in [deposit-context.tsx](../../application/apps/web/src/workflows/deposit-context.tsx), alongside the shared Money commands/records and browser tests.

FIN-006 acceptance completed on October 13, 2026: [focused matrix and results](../archive/designs/FIN-006_DESIGN_COMPLETED_2026-10-13.md). The actual-method review and client guard are in [rent-context.tsx](../../application/apps/web/src/workflows/rent-context.tsx); backend method, privacy, idempotency and portability cases remain in `test_finance.py`.

- [test_category_command_readiness.py](../../application/apps/server/app/modules/finance/tests/test_category_command_readiness.py).
- [test_commands.py](../../application/apps/server/app/modules/finance/tests/test_commands.py).
- [test_consumer_commands.py](../../application/apps/server/app/modules/finance/tests/test_consumer_commands.py).
- [test_expenses.py](../../application/apps/server/app/modules/finance/tests/test_expenses.py).
- [test_finance.py](../../application/apps/server/app/modules/finance/tests/test_finance.py).
- [test_money_context.py](../../application/apps/server/app/modules/finance/tests/test_money_context.py).
- [test_money_summary.py](../../application/apps/server/app/modules/finance/tests/test_money_summary.py).

FIN-003 acceptance completed October 13, 2026: **21 money-summary backend tests and 3 focused reporting browser cases passed**. The [completed acceptance matrix](../archive/designs/FIN-003_DESIGN_COMPLETED_2026-10-13.md) covers corrections, independently dated refunds, signed deposit reconciliation, archived scope, concurrent snapshots, bounded queries, encrypted restore and stale-view drill-down. Home/DASH presentation and future owner accounting/reporting extensions remain separate features.

Use the [shared validation matrix](../platform/persistence.md#validation-matrix) when changing this boundary. Core browser acceptance is recorded in [browser validation](../ui/validation.md); later capability acceptance remains in [active work](../active/README.md).

## Lease terms extension

The term's proration method (`actual_days` default, monthly-only `thirty_day_month` capped at 30/30, or `none` charging the full period) is applied by the common preview and sync planner with exact half-up rounding to integer cents. Rent expectation rows retain their original billing occurrence and pricing method. Partial coverage is distinct from whether the price was prorated. Coverage-only extensions (`rent_coverage_extensions`) stay separate from payable expectations and update the lease coverage read without creating a charge. Receipt, check, and late-fee rules still operate on actual expectations (partial and supplemental expectations remain ineligible for prepaid checks).

Deposit deadline and rate suggestions read the account's pinned lease term (`deposit_return_window_days`, `deposit_interest_rate_basis_points`, `deposit_rule_reference`). Finance owns submitted deadlines, actual credits, refunds and settlement history.
