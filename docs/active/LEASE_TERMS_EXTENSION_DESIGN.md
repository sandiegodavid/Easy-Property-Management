# Lease Terms Extension Design

**Status** · Implemented locally against the fresh Operator baseline. See the [delivery checkpoint](#delivery-checkpoint).

**Ownership** · Leases owns signed contractual terms and operator reference notes. Finance owns rent calculation, expectation writes, and deposit settlement. Operator and Web own the review, entry, and recovery experience.

**References** · [Product brief](../PRODUCT_BRIEF.md), [Architecture](../ARCHITECTURE.md), [Decisions](../DECISIONS.md), [Leases](../modules/leases.md), [Finance](../modules/finance.md), [Operator experience](../ui/operator-experience.md), [Frontend architecture](../ui/frontend-architecture.md), [Feature backlog](../FEATURE_BACKLOG.md), [Design review](../pending_code_review_comments/LEASE_TERMS_EXTENSION_DESIGN_REVIEW_COMMENTS.txt).

## 1. Goal and scope

Capture the lease clauses operators refer to during leasing, rent setup, and move-out. Keep the current minimum draft inputs. The initial term already records its dates, base rent, currency, payment frequency, due day, and agreed security deposit. This extension adds four optional groups around those existing facts.

| Group | Operator outcome |
| --- | --- |
| Rent proration | Choose how to charge a partial rent period. Preview and explicitly synchronize the resulting Finance schedule. |
| Notice and term ending | Record what the signed lease says about notice, the end of a fixed term, and early termination. |
| Deposit return and interest | Record the return window, clause reference, and annual interest rate. Use them as editable suggestions on the existing settlement and interest calculator forms. |
| Utilities and property policies | Find signed responsibilities and rules on Lease Details. Record later operating decisions in an internal notes history. |

Notice and end-of-term fields are informational. The actual lease status, Portfolio occupancy, rent responsibility, and Home review dates continue to come from their existing workflows. At the fixed-term boundary, a resident who stays does not acquire a new rent schedule from the saved clause. The operator reviews the lease and records a successor through the existing Leasing workflow when appropriate. Actual vacancy and move-out are recorded separately.

Early-termination clause text is reference for the operator. The accepted termination agreement remains the source of the operative fee, rent responsibility, and completion date. Lease amendments, automatic continuation, automated notice delivery or reminders, statutory deadline and interest lookup, and portal publication are outside this design. Finance still owns deductions, credits, refund approval and settlement completion under FIN-008. Late-fee policies, additional charges, and commercial reconciliations stay with FIN-009, FIN-010, and OFFICE-001/002.

## 2. Contract and schema

### Fresh workspace release

Local and hosted qualification use fresh Operator stores initialized from the latest baseline. The current hosted Operator stores will be replaced with fresh stores before this release is used. Refresh the owning initial schema, model mappings, schema validation, and the operator business-store documentation together. Validate restart and encrypted backup and restore on newly created stores. Existing-store upgrade, conversion, and old-format restore compatibility are outside this release.

### Initial lease term

One draft lease has one initial term in `lease_term_versions`. Its dates follow the contract dates. Financial and reference clauses are captured as part of that term before signing.

| Field | Storage and rules |
| --- | --- |
| `proration_method` | Required enum with default `actual_days`. Options are `actual_days`, `thirty_day_month`, and `none`. The 30-day option requires monthly rent. |
| `notice_clause` | Optional trimmed text up to 1,000 characters. Record who gives notice, the event it applies to, the number of days, and the clause reference when known. A single number would conflate distinct tenant and operator obligations. |
| `end_of_term_behavior` | Optional enum for fixed terms only. Values are `month_to_month`, `fixed_end`, and `renewal_required`. UI shows these as “What the lease says at term end.” |
| `deposit_return_window_days` | Optional integer from 0 to 365. The supported trigger is the recorded first vacant day. Zero means the clause specifies the same day. For other triggers, record the reference and determine the deadline in the settlement form. |
| `deposit_interest_rate_basis_points` | Optional integer from 0 to 100,000. Null means unrecorded. Zero means 0%. The operator enters a percentage with at most two decimal places, converted exactly to basis points. |
| `deposit_rule_reference` | Optional trimmed text up to 500 characters. Identify the lease clause or operator-reviewed reference. |

A lease may record deposit clauses when the agreed deposit is zero. That alone does not create a deposit account, a settlement, or interest.

### Contract-wide clauses and operational notes

| Field | Storage and rules |
| --- | --- |
| Utility and service responsibilities | Canonical JSON object keyed by `water`, `sewer`, `trash`, `electricity`, `gas`, `internet`, `cable`, `lawn_care`, `snow_removal`, or `hoa_dues`. Values are `included_in_rent`, `tenant_paid`, or `shared_or_other`. Omitted keys mean unrecorded. A utility has one value. Use contract policy notes to explain shared or other arrangements. |
| Occupancy cap | Optional integer from 1 to 100. Records the contractual cap for reference. It does not change Portfolio occupancy or determine participant eligibility. |
| Pets | Optional `not_allowed`, `allowed`, or `allowed_with_approval`. Residential only. |
| Smoking | Optional `not_allowed`, `outdoor_only`, or `allowed`. |
| Subletting and short stays | Two separate optional fields. Each accepts `not_allowed`, `with_written_consent`, or `allowed`. |
| Renter's insurance | Residential only. Optional required/not required flag. Optional minimum USD liability in positive integer cents, within the Finance money limit, only when required. Use contract notes for commercial insurance obligations. |
| Clause summary and policy notes | Optional trimmed early-termination clause summary up to 1,000 characters and signed policy text up to 2,000 characters. Stored with the lease. Both are internal by default. |

Store signed clauses with the lease. After signing, all of these fields, including utilities, early-termination text, and insurance, are read-only. Adding omitted signed clauses to an already signed record and changing contractual obligations require a separate design.

An operator may record a later operational note on a signed lease, such as a pet approval or evidence that insurance was reviewed. Each append-only note records the lease, category, effective date, note text, optional source reference, recording identity and time, and optional same-lease superseded note. A correction adds a new note with a reason and retains the older entry. Use a lease-owned record with an indexed lease/history lookup. Notes are shown separately from signed clauses, are never inherited by a renewal, and have no Finance effect. Closed leases retain the note history. Free text and operational notes stay internal. Any later portal publication has an explicit field allowlist and operator review.

Enforce primitive types, ranges, enumerations, and scalar cross-field constraints in the command and owning schema. Validate known utility keys, values, uniqueness and canonical serialization in the command and retained-store validation. Reject invalid state from direct persistence as part of workspace qualification. Update the Finance schema and validation for the expectation and coverage facts in §3.2.

## 3. Finance integration

### 3.1 Source reads and authority

Compose Finance's `LeaseTermFinanceSnapshot` through the transaction-aware `LeaseContextReader` and Finance adapter. The owning read identifies the lease, term, cadence, dates, responsibility boundary, and selected rule. The Lease HTTP projection supplies operator views. Finance's transaction does not issue an HTTP call or import Lease ORM models.

Finance owns the shared schedule planner used by preview, synchronization, and affected rent or check reviews. Synchronization is explicit. Signing a lease or changing a reference note creates no expectation, receipt, fee or settlement.

### 3.2 Billing occurrences and partial charges

A billing occurrence is the interval from a scheduled due date through the day before the next due date, expressed as property-local calendar dates. Store a stable identity using the lease term and original due-date interval. A first stub uses the occurrence containing the term start, even when its actual due date is the start date. Monthly due dates clamp the configured day separately in each month. For a due day of 31, a clamped February anchor must not turn the previous January anchor into January 28. Weekly occurrences span seven days from the confirmed weekly anchor. Verify the existing behavior and explicitly test the corrected monthly first-stub anchor calculation when needed.

Use the intersection of the occurrence, the term dates, and the existing Finance rent-responsibility boundary. An accepted or completed termination still supplies responsibility under the existing precedence rules. The selection horizon only determines whether a complete eligible portion can be synchronized. It never makes an extra partial portion. For a first or final partial portion, count both its first and last covered dates. Use exact decimal arithmetic and round half-up once to integer cents. For all methods, an entire occurrence costs the base rent once.

| Method | Charge for a partial occurrence |
| --- | --- |
| **Actual days in the billing period** · `actual_days`, default | Multiply base rent by the number of covered dates and divide by the actual number of dates in the full due-to-due occurrence. Works for monthly and weekly rent. |
| **30-day month** · `thirty_day_month` | Monthly rent only. Multiply base rent by the number of covered dates, capped at 30, and divide by 30. A partial 30-of-31-day occurrence therefore costs the full amount. A complete February occurrence also costs the full amount. This is an explicit capped actual-days-over-30 convention, with full price for a complete occurrence. |
| **No proration — charge full period** · `none` | Charge the full base rent for the covered portion of the occurrence, even if it is shorter than the normal billing interval. Weeks and months are supported. Extending the same already fully charged occurrence adds coverage without another charge. |

At USD 3,000 monthly rent, 15 covered dates in a 31-day occurrence cost USD 1,451.61, USD 1,500.00, and USD 3,000.00 respectively. At 30 covered dates in that occurrence, the charges are USD 2,903.23, USD 3,000.00, and USD 3,000.00. The date range remains partial for all three choices. Show a full-charge warning on partial previews for the third choice, and disclose when the 30-day cap gives a partial portion the full charge.

Compute cumulative liability over the contiguous covered portion of the same occurrence. When responsibility extends, subtract the sum of the already posted charges for that occurrence from the newly calculated cumulative charge. Apply the difference to the newly covered dates. Use the occurrence identity and actual covered dates, so adjacent occurrences with equal denominators are kept apart.

- For a USD 3,000 31-day occurrence under the 30-day method, a 15-day charge of USD 1,500.00 followed by coverage of the entire occurrence adds USD 1,500.00. For a 28-day occurrence with a first 14-day charge of USD 1,400.00, extending to the complete occurrence adds USD 1,600.00.
- For a USD 3,000 31-day occurrence with 30 days already charged at USD 3,000.00, the final day adds coverage only. The same holds for an occurrence already fully charged under `none`.
- Retain the current minimum of two covered dates for a new payable expectation. If a positive difference would require a one-day expectation, show a specific reconciliation blocker in preview and stop the write. A zero-dollar extension may cover one date. An initial partial calculation that rounds to zero needs review because an expectation must have a positive amount.
- A shorter boundary, noncontiguous history, voided overlapping charge, or existing total above the newly calculated amount goes through explicit Finance review and correction. Preview identifies the affected charges, checks, and money already recorded. Sync preserves prior expectation identities, amounts, allocations, and payment history.

Persist the applied method, occurrence identity and dates, covered dates, and calculation basis on the Finance expectation or coverage result. Expose partial coverage independently of the pricing fraction. A partial `30/30` charge is valid. A full-price partial charge has no fraction. A recurring occurrence with partial posted expectations or supplements remains identifiable as a split occurrence. Use distinct Finance coverage records for zero-dollar extensions, linked to their occurrence, rather than zero-dollar expectations. Preview and synchronization both surface these records as coverage only. They contribute to schedule and exit coverage, never to receipts, balances, or money reporting totals. Persist the extension and command receipt atomically and return the same result on replay.

Keep partial and supplemental expectations ineligible for prepaid checks, even when priced at the full amount. Apply the existing late-fee policy option for prorated periods to expectations that cover partial periods or supplements, including full-price partials. Scope previews, receipt allocation, coverage, and reporting by their existing ownership rules. Full ordinary expectations retain their current treatment. The schedule preview shows the covered dates, billing occurrence, calculation method, prior charge and any difference. Sync checks the same facts under the write transaction so a changed source triggers fresh preview and confirmation.

### 3.3 Deposit suggestions

Use the Finance deposit account's pinned lease and lease term. A later renewal or current rental term never replaces that source. Present suggestions through the account or form's contextual read and show the selected term and clause reference. An unavailable read leaves manual entry usable and provides a retry.

- **Prepare deposit settlement.** When the pinned term has a return window and the lease has an actual first vacant day, suggest the deadline by adding the recorded window as calendar days to that date. A zero-day window uses the same date. Keep the deadline blank if either input is missing. Suggest the clause reference separately when available. Explain “Suggested from the lease terms” and preserve the existing timing and deadline override rules. A draft prepared early remains usable after move-out.
- **Resume, replacement and source changes.** Populate suggested values only when starting a new form and the fields have no saved values. Preserve edits and deliberate clears on resume, and distinguish those clears from uninitialized fields. When the recorded first vacant day changes, show saved and suggested dates and let the operator explicitly adopt the suggestion. Replacements show the original deadline separately. Existing approved settlements, paid refunds, and approved amounts remain intact.
- **Add settlement credit.** For an interest credit, show the positive recorded rate as a suggestion. An operator explicitly opens the calculator or chooses **Use lease rate** before it becomes a calculator input. Principal and accrual dates remain operator-entered. Submit the calculator fields only when the complete set is ready. Manual interest credit requires no calculator fields. Changing the credit kind or choosing manual entry clears the calculator inputs after any applicable unfinished-form protection. A recorded 0% is shown as a contract fact and does not pre-fill a calculator that requires a positive rate.
- **Calculation and provenance.** Keep the existing simple-interest actual-days-over-365, half-up cents calculation and reviewed override reason for a different applied credit. Explain that a suggested rate supplies only the rate, so operators can enter a reviewed amount for other conventions. Finance records submitted values and source review context. Suggestions do not establish a statutory deadline or rate.

## 4. API, forms and renewal

- `POST /api/leases` extends the existing `initialTerm` object and optional lease-level contract fields. `PATCH /api/leases/{lease_id}` edits lease-level fields on a draft. `PUT /api/leases/{lease_id}/initial-term` replaces the draft's single initial term. `GET /api/leases/{lease_id}` exposes the new contract fields and the recorded note summary through Lease-owned projections.
- Lease writes use `expectedLeaseRevision` and the existing idempotency key and original-result lookups. Space updates keep their independent revision. Register any new note command in Operator recovery and include validation, audit, original-result recovery, save/reload, and stale-write behavior in the slice that introduces it.
- On create, omission means unrecorded or the stated default. Lease PATCH preserves omitted fields and clears optional fields only on explicit null or an explicit empty utility collection. The draft-term replacement form submits the full current term and deliberate clears. An omitted new optional clause on term replacement preserves the current value. An explicit null clears it. Omitting the proration field preserves the current method. The form offers an explicit reset to actual days.
- Boundaries and dependent data are validated together. If a draft changes to open-ended, preview that its fixed-end clause will be cleared and apply the clear atomically with the date change. When changing from monthly to weekly, require a valid replacement for a 30-day rule in the same term command. Changing insurance to not required or unrecorded clears the coverage amount in the same request. Reject ambiguous or invalid combinations before writes.
- A renewal draft uses the signed predecessor term covering the handoff. For a continuous fixed-term handoff, use the term covering the final covered day of the predecessor. If no term qualifies or the read is unavailable, leave suggestions blank and display the reason. Copy eligible signed fields as editable suggestions on first load. Omit a fixed-end clause for an open-ended successor and omit the 30-day rule when moving to weekly rent. Explain omitted choices. Do not copy private notes, operational approvals, notice or termination decisions, existing charges, refunds, or account state. Review the inherited deposit clause separately from any handling of funds. Preserve a saved draft's edits and deliberate clears on reload or resume.

### Operator presentation

Keep **Lease basics** and **Rent & deposit** compact. In Create and Edit lease draft, offer progressive sections for **Proration, notice & deposit rules** and **Utilities & property policies**. Show the proration labels in §3.2 and a short hint about partial-period charges. Provide a labeled notice clause text field and a fixed-term choice with “Not specified.” Show one labeled utility choice per row, including “Not specified” and “Shared or other.” Present coverage in USD, conditional on residential renter's insurance being required.

On Lease Details, display recorded terms under **Lease terms** and put the internal operating notes and their history in a separate block. Show source term context on renewal and deposit forms. In Money, make both a fully charged partial period and a coverage-only interval distinguishable from an ordinary monthly charge. In forms, associate labels and guidance with controls and allow keyboard use in both themes at 390px, 900px, and 1440px.

## 5. Delivery order and acceptance

The [Lease module guide](../modules/leases.md) and [Finance module guide](../modules/finance.md) own the current behavior. Before implementation, link the approved extension and its status from the backlog that tracks Lease and Finance follow-ups. The plan keeps all three options in scope. The finance-dependent options are exposed for selection in an operator release only once their schedule behavior and consuming workflows pass together.

| Slice | Delivery and acceptance |
| --- | --- |
| 1. Record and review signed clauses | Update the latest Lease schema and validators. Extend create, draft edit, initial term replacement, Lease Details, note history and renewal suggestions. Verify minimal draft entry, visible signed terms, dependency clears, inherited edits and immutable signed clauses. Qualify schema and unfinished forms with this slice. |
| 2. Suggest deposit values | Connect the pinned source, local date calculation and calculator adoption. Verify early and ordinary drafts, explicit clears, resume and corrections. Keep submitted values under Finance validation. |
| 3. Deliver all rent charge methods | Implement and qualify all three methods, immutable occurrence facts, and coverage-only extensions. Complete the related Finance preview, sync, exit and coverage, prepaid-check and late-fee work before enabling the additional choices. Verify accounting, receipt allocation, and statement/report reads. |
| 4. Qualify fresh local and hosted workspaces | Initialize from the latest baseline, run focused backend and operator acceptance, and restore a new-format encrypted backup. Regenerate contracts when each slice changes them. Update [Leases and inspections](../../manual/leases-and-inspections.md), [Money](../../manual/money.md), module guides, and the database overview, schema resources and owning dictionary as applicable. Cover hosted release smoke checks through the deployment design. |

### Validation matrix

| Area | Required cases |
| --- | --- |
| Lease, clauses and recovery | Minimal create; complete draft edit; date/cadence change; unset, explicit zero and clear; invalid utility keys and cross-field constraints; residential/commercial form applicability; signed-clause edits rejected; notes and corrections retained; open-ended and fixed renewal; source unavailable; resumed draft keeps user changes. |
| Rent calculation | Monthly due days 1 and 29–31; February and leap years; weekly anchors; first and last partial periods; short historical terms and minimum dates; no generation for horizon-only truncation; all examples in §3.2; corrected first stub; adjacent occurrences; boundary extension with positive or zero difference; declined correction or unresolved historical conflict. |
| Rent consumers | Check and late-fee eligibility for ordinary, partial and supplemental expectations, including 30/30 and full-price partials; zero-dollar coverage creates no balance or payment action; check and receipt history remain valid after explicit correction; coverage and early-termination previews agree with synchronization. |
| Deposit | No term or no move-out; pinned predecessor term after a successor exists; zero-day window; leap day and property-local date; user-cleared or edited suggestion across resume and replacement; changed move-out after preparation; 0% and positive rate; manual interest credit; partial calculator inputs rejected; reviewed amount override. |
| Retry, race and rollback | Same key and canonical request return original response. A changed request or stale owning revision conflicts. Race a term or responsibility change against schedule review. Prove rejected writes leave no expectation, coverage fact, audit or aggregate revision changes. Test lost replies for new and affected actions. |
| Persistence, storage and restore | Validate scalar constraints and canonical utility content in a fresh schema. Round-trip leases, operating notes, applied proration, coverage-only intervals, refunds and original command results through same-baseline encrypted backup and restore. Check startup and live canary on the fresh release target. |
| Read cost and UI | Keep list, queue, and coverage reads bounded and set-based. No per-card Lease/Finance queries. An on-demand detail or note-history read is allowed with an explicit bound. Record query budgets with tests. Exercise the narrow forms, keyboard navigation, printed or saved confirmations where applicable, and both themes. |


## Delivery checkpoint

| Slice | Implementation |
| --- | --- |
| 1. Signed clauses | Extended the existing single-term Lease commands, draft forms and recovery, Lease Details, renewal suggestions, and append-only operating note history. Signed clauses remain read-only after execution. |
| 2. Deposit suggestions | Added deadline and clause suggestions from the deposit account’s pinned term and an explicit lease-rate action in the interest calculator. Manual credits remain available. |
| 3. Rent charge methods | The planner now uses the stored occurrence and pricing method for preview and synchronization. It calculates cumulative liability when a period extends and records coverage without a charge when the difference is zero. Partial expectations stay distinguishable from regular expectations for check and late-fee rules. |
| 4. Fresh workspace qualification | Updated the owning baseline, validation, contracts, module guides, and operator manual. Local qualification used disposable fresh stores and a same-baseline encrypted backup and restore. Hosted qualification is pending release deployment. |

### Verification and release handoff

- The focused Lease, Finance, late-fee, and command-readiness backend run passed 143 tests. The coverage regression checks that a changed preview or shorter boundary leaves prior charges and coverage intact, and that replay returns the original coverage result.
- Eleven focused Playwright tests passed against the packaged app and fresh disposable stores. They exercised draft recovery, renewal, signed clauses, note correction, deposit deadlines and interest, and rent preview and synchronization.
- The generated API contracts and packaged web build were verified locally. The restore checks exercised signed terms, operating notes and coverage-only rows against the latest schema.
- The hosted release steps are to create a fresh Operator store, verify restart and encrypted backup and restore on the release baseline, and run the [post-deployment smoke checks](HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md) before rollout.
