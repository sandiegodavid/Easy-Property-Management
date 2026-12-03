# Lease late fees

FIN-009 is generally available in the Operator workspace. Finance owns lease
late-fee policy, preview, assessment, waiver, correction, receipt allocation and
reporting. Lease remains the source of contractual terms. For operator steps, see
[Money → Late fees](../../manual/money.md#late-fees). For rent and other ledger
activity, see [Finance](finance.md).

A policy requires the operator's confirmation and a contractual basis. The app
supplies no default rate or jurisdiction determination. Rent timeliness remains
an operational classification. An assessment creates a fee balance and audit
history. The operator records money after receiving it. Tenant and owner
distribution and processor execution have their own release gates.

## Policy and calculation

Each version has a property-local effective window `[effective_on, ends_on)`, an
optional reference to a term from the same lease, confirmed rule basis, and immutable rule values. The term reference records context. The effective window and rent due date determine applicability across term changes. The rule basis is 1–500 characters, with optional
private notes.
Effective windows for applicable versions cannot overlap. The rent due date
selects the policy, including a superseded version for its earlier effective
window. Changing a policy to a later effective date closes the old window and
creates a new version; changing an active policy with no active assessments to
an earlier or same effective date voids and replaces the unused version.
Voiding is blocked while a non-voided assessment references that version.

Grace covers the due date through due date plus the configured 0–60 calendar days.
The following local date is the first eligible date. Prorated periods require
policy opt-in. Use active rent allocations through the cutoff and compare unpaid
rent with the configured threshold. Scheduled checks and processing payments
appear as warnings and count as unpaid until a receipt is recorded.

| Basis | Amount used | Delinquency tested on |
| --- | --- | --- |
| Unpaid rent at grace end | Scheduled rent less receipts through grace | Unpaid rent at grace end |
| Current unpaid rent | Scheduled rent less receipts through the review date | Remaining rent at the review date |
| Scheduled rent | The original expected rent | Unpaid rent at grace end |

| Formula | Amount before bounds |
| --- | --- |
| `fixed_flat` | One configured flat amount per rent period. |
| `percentage_once` | One charge per period: basis cents × basis points ÷ 10,000 (0.01–100%). Round to cents using explicit half-up or floor. |
| `daily_flat` | Daily cents × newly eligible calendar days. |
| `fixed_plus_daily_flat` | On the first occurrence, initial cents plus daily cents × eligible days after day one. On later occurrences, daily cents × newly eligible days. The displayed step describes only the daily fee on those later occurrences. |

Policy amounts use integer USD cents. Daily policies require a period cap or
a maximum of 1–365 accrual days. Each increment advances the inclusive accrual range past prior active assessments and
honors the cumulative day limit. Apply an optional minimum to a positive first
occurrence, then clamp the result to the remaining cap. Previously assessed
amounts count toward the cap even after waiver. A zero result creates no charge.

The preview is read-only and uses one consistent SQLite snapshot. It captures UTC `asOf`, the property-local review date
(default today), the lease's rent-ledger revision, eligibility, warnings and
structured calculation steps. Future projections are allowed up to 31 days ahead
and cannot be assessed. A manual assessment recomputes and verifies the SHA-256
preview fingerprint over the canonical lease, period, policy, dates, occurrence,
revision, calculation snapshot and amount. It freezes exactly the approved cents
and breakdown. For a processing payment, manual assessment requires explicit
acknowledgment and a reason.

## Assessment, waivers and corrections

- **Automatic catch-up.** With write access, Lease Details runs scoped sync for a
  configured policy, rent-period detail scopes sync to the selected expectation and owning
  lease, and the first page of Money → Late fees uses its lease or property
  filters, or explicit workspace scope. An owner-only entry asks the operator to select a property or lease, or open the workspace queue. Continuation pages stay read-only. The view shows the check outcome and offers a scoped retry after failure. Automatic checks also run through the enabled hosted nightly assessment. Scheduled hosting behavior and availability
  are documented in [hosted recovery](../hosting/design/mvp/recovery.md#late-fee-assessment-before-nightly-backup).
- **Safe retries.** Sync keyset-pages candidates and uses a deterministic command
  key per lease operation. Effective writes commit assessments, frozen calculations,
  audit, operation result and the `rent_ledger` revision in one lease transaction.
  A repeated or no-op catch-up does not advance the ledger revision.
- **Automatic holds.** Skip a processing payment, voided unreplaced assessment,
  waived occurrence or active lease-level waiver. When a void or return changes
  fee eligibility or amount, automatic assessment can hold the charge. Equivalent
  receipt replacements are not double-counted in that comparison. Later or
  backdated payments can raise a source-drift warning without changing a saved fee.
- **Occurrence waiver.** An append-only partial or full waiver requires explicit
  confirmation and reason. It reduces the remaining balance and stops automatic
  daily accrual for that period.
- **Lease-level waiver.** Pauses automatic assessment. The optional bulk waiver
  of existing unpaid fees is atomic and rejects the whole command on a processing
  reservation conflict. Revoking with a reason resumes future assessment without
  back-billing waived days. One-time charges eligible by the end of the waiver and
  daily periods first eligible during the waiver stay excluded from automatic
  catch-up.
- **Assessment voids.** In the Operator workflow, voiding an eligible unpaid
  assessment with a reason is final. It removes the charge from the amount due,
  preserves the assessment in history, and stops automatic assessment for the
  rent period. Active receipt allocations or reservations block the void. A rent
  expectation with a non-voided late-fee assessment cannot be voided. The Finance
  API retains its explicit assessment and replacement contracts and prior lineage.

### Assessment and review flow

```mermaid
flowchart TD
    P["Operator configures<br/>and confirms a lease<br/>late-fee policy"]
    P --> A["Check for overdue fees<br/>during authorized view sync<br/>or on an enabled nightly runner"]

    A --> E{"Eligible under the policy<br/>and clear of automatic<br/>assessment holds?"}
    E -->|"No"| N["No automatic charge"]
    E -->|"Yes"| S["Record assessed fee<br/>Save calculation<br/>and audit history"]

    S --> D["Display assessed fees<br/>Lease Details → Late fees<br/>Rent due<br/>Money → Late fees"]
    D --> R{"Operator reviews<br/>outstanding fee"}
    R -->|"Keep it · default"| K["Balance stays outstanding"]
    R -->|"Waive with reason<br/>and confirmation"| W{"Waive how much?"}
    W -->|"Part of remaining<br/>balance"| H["Reduce the balance"]
    W -->|"All of remaining<br/>balance"| Z["No balance remains<br/>Assessment stays<br/>in history"]
    R -->|"Record late-fee<br/>payment"| C["Apply a separate<br/>fee receipt"]
    R -->|"Void with reason<br/>and confirmation"| V["Remove charge from balance<br/>Keep history and stop automatic<br/>assessment for the period"]

    P -.->|"Lease-level waiver"| L["Pause automatic<br/>assessment<br/>Optionally waive<br/>existing unpaid fees"]
    L -->|"Resume with reason<br/>and confirmation"| A
```

### Sequence of interactions

```mermaid
---
config:
  sequence:
    wrap: true
    actorMargin: 42
---
sequenceDiagram
    actor O as Operator
    participant U as Browser UI
    participant H as Finance<br/>HTTP API
    participant N as Nightly<br/>backup runner
    participant F as LateFeeService
    participant L as Ledger<br/>and audit store

    alt Write-enabled operator opens fee view
        O->>U: Open Lease Details, Rent due,<br/>or Money → Late fees
        U->>H: POST /api/late-fees/sync<br/>with view scope
        H->>H: Check workspace write access<br/>and hosted authorization
        H->>F: Sync the requested scope
    else Scheduled nightly backup with assessment enabled
        N->>F: Start authorized workspace-wide catch-up<br/>with a captured UTC cutoff
        Note over N,F: Runs in the owning Operator runtime<br/>without an operator session.
    end
    opt Finance processes the request
        F->>L: Load policies, rent facts,<br/>assessments, and waivers
        F->>F: Evaluate eligibility<br/>using the property-local date
        opt New fees are eligible
            F->>L: Commit assessment, calculation,<br/>audit, and revision per lease
        end
    end
    alt Scheduled nightly backup with assessment enabled
        alt Assessment finishes within the retry window
            F-->>N: Pass complete, including any fee commits
        else Assessment fails, is unavailable, or times out
            N->>N: Record the assessment failure separately
        end
        N->>N: Continue backup with committed state<br/>Check for unchanged content or capture snapshot
        N->>N: Verify off-host recovery point<br/>and report backup status independently
    else Operator is viewing fees
        Note over U,H: Screen reads may already<br/>be in flight during sync.
        opt Browser sync reports new fees
            F-->>H: Created count<br/>and assessment IDs
            H-->>U: Sync result
            U->>U: Refresh affected queries
        end
        U->>H: GET assessed fees for the view
        H->>F: Read assessed fees
        F->>L: Read assessment and balance details
        F-->>H: Assessed fees and balances
        H-->>U: Display current fees

        alt Keep assessed fee (default)
            Note over O,U: No Accept action<br/>or ledger write.
        else Waive part or all of the remaining fee
            O->>U: Enter amount and reason,<br/>then confirm Waive
            U->>H: POST the assessment waiver
            H->>F: Validate and apply waiver
            F->>L: Record waiver, audit event,<br/>and new ledger revision
            F-->>H: Result with updated balance
            H-->>U: Refresh assessment display
        end
    end
```

## Payments and reporting

Record a standalone fee receipt with explicit assessment allocations, or include
fees in a rent receipt. In both forms the operator enters the actual received date and can allocate to multiple eligible fees on the lease. Combined payments write separate rent and fee receipts
atomically with a shared `payment_batch_id`. Each component preserves its actual
received date, method and exact allocation amounts. The [safe receipt reference
rules](finance.md#rent-schedule-and-receipts) apply. Voiding and recording a linked
replacement preserve the predecessor and its allocations.

**Late fees received** sums current non-voided fee receipts once by received date.
It has a separate count and source drill-down. Rent received, Rent less net expenses
and deposits keep their original meaning.

## Persistence and commands

The [business schema resources](../database/schema-resources.md) own the installed
schema. The [initial Alembic revision](../../application/database/sqlite-migrations/versions/0001_initial_schema.py)
creates the six tables from [Finance declarations and triggers](../../application/apps/server/app/modules/finance/infrastructure/sqlalchemy_models.py#L690).
The [Finance restore validator](../../application/apps/server/app/modules/finance/infrastructure/schema_validation.py)
checks store integrity, including receipt-to-allocation equality and assessment
balance conservation.

| Business table | Purpose and constraints |
| --- | --- |
| `late_fee_policy_versions` | Effective-dated confirmed formulas, bounds, term/rule basis and private notes. Lease/version unique, supersession chain unique per predecessor. Formula/field, date, amount and lifecycle checks. |
| `late_fee_assessments` | Lease/expectation/policy identity, occurrence, frozen date range, cents, zone, rule basis, calculation JSON and SHA-256. Original assessment immutable with explicit void fields and unique replacement lineage. Partial unique index on active expectation/occurrence. |
| `late_fee_waivers` | Append-only occurrence waivers with cents, date, actor, reason and private notes. Indexed by assessment and waiver time. |
| `late_fee_lease_waivers` | Operator pause/revoke records with actors, dates and reasons. Only one active waiver per lease. |
| `late_fee_receipts` | Actual received cents, date, safe payment method metadata, optional batch, operation key and void/replacement lineage. Indexed by lease/date and reporting lifecycle. |
| `late_fee_receipt_allocations` | Positive receipt-to-assessment allocations. Each receipt/assessment pair is unique. |
| `rent_receipts.payment_batch_id` | Correlates combined rent and fee components while keeping separate receipt totals. |

Operator writes use the existing Lease `rent_ledger` revision and UUID idempotency
key. Financial command operation results are durable. The UI uses
[unfinished form and submission recovery](../ui/workflows.md#unfinished-forms-and-submission-recovery)
for consequential changes. Reconcile an uncertain response through
`GET /api/finance/operations/by-key/{key}`; stale revision or changed payload
requires reviewing the current source before dispatching a new operation.

## HTTP contracts

The [router](../../application/apps/server/app/modules/finance/api/late_fee_router.py)
and [OpenAPI snapshot](../../application/packages/contracts/openapi.json) define
complete fields and status codes. Paths below are relative to `/api`.

| Method and route | Purpose |
| --- | --- |
| `GET /leases/{leaseId}/late-fee-policies` | Read versions and current revision. |
| `POST /leases/{leaseId}/late-fee-policies` | Confirm a new version, optionally superseding a previous one. |
| `POST /leases/{leaseId}/late-fee-policies/{policyVersionId}/void` | Void an unused version with reason. |
| `GET, POST /leases/{leaseId}/late-fee-waiver` | Read waiver history or pause automatic assessment, optionally waiving open fees. |
| `POST /leases/{leaseId}/late-fee-waiver/revoke` | Resume automatic assessment with reason. |
| `POST /late-fees/sync` | Idempotent write-authorized catch-up, scoped by lease, property or expectation. Hosted writes require normal session/CSRF checks. |
| `POST /leases/{leaseId}/late-fees/preview` | Read-only quote, one period or cursor-paged open or late-paid candidates. |
| `POST /leases/{leaseId}/late-fee-assessments` | Assess a confirmed current preview or create a linked replacement. |
| `GET /leases/{leaseId}/late-fee-assessments`, `GET /late-fee-assessments` | Read-only lease or portfolio queue. Filter by settlement and voided status. Portfolio also filters by property, lease, expectation or policy version. |
| `GET /late-fee-assessments/{assessmentId}` | Read frozen math, waivers, allocations, drift and replacement lineage. |
| `POST /late-fee-assessments/{assessmentId}/waive`, `POST /late-fee-assessments/{assessmentId}/void` | Apply a confirmed waiver or void with reason. |
| `POST /leases/{leaseId}/late-fee-receipts`, `POST /leases/{leaseId}/combined-receipts` | Record a standalone fee receipt or atomic rent/fee split. |
| `GET /late-fee-receipts/{receiptId}`, `POST /late-fee-receipts/{receiptId}/void` | Read or correct the fee receipt. |
| `GET /late-fees/nightly-status` | Read the latest hosted nightly assessment outcome where configured. |

Preview pages up to 24 candidate periods with an eight-SELECT ceiling. Assessment
queues use set-based filtering before pagination (50 default, 100 max). Queue
cursors bind filters and captured time with a 15-minute expiry. Preview cursors
advance by due date and ID, and the UI rejects merging a page from a changed ledger. Keep a 50-row list within
six SELECTs and fee reporting within one additional SELECT. Follow
[API errors](../platform/api-contracts.md) for validation, size, missing records
and conflicts. The UI requires a fresh preview after input or revision changes.

## Portal and payment contracts

[`LateFeeReadPort`](../../application/apps/server/app/modules/finance/infrastructure/late_fee_read_adapter.py)
reads and lists assessed charges in the caller's transaction. Operator scope
includes private diagnostics and retained history. Tenant and owner scope expose
active assessed charges, frozen explanations, public waiver reasons, totals and
balances only within authorized lease or property grants. They exclude previews,
private notes, payment references and operator-only warnings. The caller owns
grant enforcement. [Portal delivery](../active/PORTALS_IMPLEMENTATION_PLAN.md)
owns integration and end-to-end qualification.

The [Finance payment adapter](../../application/apps/server/app/modules/finance/application/pay001_late_fee_adapter.py)
implements source contracts for [PAY-001](../active/PAY-001_DESIGN.md):

- The transaction-aware `PendingPaymentReader` supplies processing reservations
  per expectation and assessment. The default adapter is empty until wired to
  qualified payment execution. Reservations and manual corrections share the
  lease revision and live balance checks.
- Allocate oldest eligible unpaid rent by due date/ID, then oldest eligible
  unpaid assessed fee by review date/assessment time/ID. Show amounts and order
  before authorization. Each line specifies its charge kind, target and cents.
- Fixed-amount autopay respects its scheduled-date eligibility cutoff and cap.
  `rent_only` excludes fees. `rent_and_assessed_late_fees` requires separate
  explicit consent.
- Settlement records rent and/or fee receipts atomically and deduplicates the
  provider payment attempt. If a later waiver or correction leaves excess settled
  money, record it as unapplied processor funds.
- A bank return reverses linked receipts atomically. A partial refund carries
  explicit rent/fee attribution. These corrections preserve the assessed charge
  and its history.

## Verification

See the [December 4 workflow verification](../ui/late-fee-workflow-verification-2026-12-04.md) and [proposed follow-up](../active/late-fee-workflow-follow-up.md) for current Operator UI coverage and gaps.

Run the [Finance test suites](../../application/apps/server/app/modules/finance/tests)
for policy, preview, assessment, receipt/reporting and portal/payment contracts.
Cover all formulas and cents, property-zone boundaries, stale inputs, duplicate
and resumed operations, reservation races, transaction rollback, restore
validation and query budgets. The [packaged browser suite](../../application/apps/web/tests/late-fees.spec.ts)
exercises policy setup, frozen math, separate fee reporting, receipt workflows,
reconciliation after lost responses, responsive layouts, themes and keyboard use.
For combined-fee regressions, compare the first occurrence with a later daily-only
occurrence and verify the period cap, maximum days and displayed label all agree.
