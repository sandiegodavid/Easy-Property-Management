# Rent Workflow Real-World Gaps Design (Gaps 1–5)

- **Status**: Complete (Slices 1–5 implemented and validated)
- **Backlog ID**: `FIN-011` (Rent credits, overpayments, automatic scheduling, recurring add-ons & NSF reversals; coordinates with `FIN-010` for NSF fee schedules)
- **Owning modules**: `finance` (rent ledger, receipts, reporting, late-fee interaction), `leases` (recurring term add-on charges), `web` (Money → Rent, Lease detail, payment/adjustment workflows)
- **Related docs**: [ARCHITECTURE.md](../ARCHITECTURE.md), [FEATURE_BACKLOG.md](../FEATURE_BACKLOG.md), [finance.md](../modules/finance.md), [late-fees.md](../modules/late-fees.md), [operator-experience.md](../ui/operator-experience.md)

---

## 1. Problem Statement

The current rent ledger (`FIN-001`, `FIN-006`, `FIN-007`, `FIN-009`) handles core monthly/weekly billing, proration, partial/multi-month payments, prepaid checks, and late fees well, but five high-frequency real-world US residential property management scenarios still have friction or missing primitives:

1. **Rent credits, concessions & one-off adjustments**: No way to record *"First month \$500 off"*, *"AC outage \$150 credit"*, or a one-time rent-period charge without voiding the period or recording a fake payment.
2. **Overpayments & tenant unapplied credit balance**: Recording a payment strictly requires `remaining === 0` against already-generated open periods, blocking early/over-payments until future periods are manually generated.
3. **Manual "Set up / Extend rent schedule" ceremony**: Operators must manually synchronize and confirm rent periods (especially painful on month-to-month leases or right after signing).
4. **Recurring add-on charges**: Lease terms only support a single `baseRentMinor`; pet rent, parking, storage, and fixed monthly utility charges must be lumped into base rent or tracked outside the app.
5. **Bounced / NSF payments**: Regular rent receipts only have a generic operator **Void** — there is no distinct **Returned / NSF** reversal classification (with bank return date) or handoff to an NSF fee (`FIN-010`).

*(Note: Gap 6 — tenant-facing printable/emailed payment receipts, balance statements, and automated reminders — is tracked separately in [FEATURE_BACKLOG.md](../FEATURE_BACKLOG.md) under `RENT-NOTICE-001`, `PORTAL-001`, and `FIN-012`.)*

---

## 2. Design Principles & Boundaries

- **Greenfield schema**: Keep only the latest clean schema; no legacy compatibility shims.
- **Immutable financial history**: Credits, overpayments, and NSF reversals are append-only / voidable records with `audit_events` and `finance_command_operations` idempotency — never silent in-place overwrites.
- **Strict accounting honesty (`FIN-003`)**:
  - Rent credits/concessions reduce **expected rent due**; they are **never** counted as received cash income.
  - Overpayments (unapplied tenant credit) **are** received cash on `received_on` (because the landlord received the funds), while clearly showing as an unapplied credit liability/balance until allocated to future rent periods.
  - NSF / returned payments reverse received cash cleanly (like voided receipts) while staying visually and auditably distinct from operator data-entry mistakes.
- **Module ownership (`ARCHITECTURE.md`)**:
  - `leases` owns contractual recurring add-on charges on `lease_term_versions` (`pet_rent`, `parking`, `storage`, `utility`, `other`).
  - `finance` owns rent expectations, adjustments/credits, receipts, unapplied credit applications, and NSF reversals — and continues to read lease terms through `LeaseContextReader`.

---

## 3. Detailed Design by Gap

### Gap 1 — Rent Credits, Concessions & One-Off Adjustments

#### Domain & Persistence
Add `rent_expectation_adjustments` (owned by `finance`, keyed to `rent_expectations.id`, sharing the lease's `rent_ledger` command scope & revision):

- `id` (UUID PK)
- `lease_id` (UUID FK → `leases.id`)
- `expectation_id` (UUID FK → `rent_expectations.id`)
- `adjustment_kind` (`"credit"` | `"charge"`)
- `category` (`"concession"` | `"repair_credit"` | `"habitability_credit"` | `"utility_pass_through"` | `"other"`)
- `amount_minor` (positive integer cents; credits subtract from due, charges add to due)
- `effective_on` (ISO date, property-local)
- `reason` (required non-empty text, max 500 chars)
- `notes` (optional text, max 2000 chars)
- `voided_at` / `void_reason` (nullable; immutable reversal)
- `created_at` (UTC ISO instant)

#### Balance & Late-Fee Semantics
- Effective amount due on a rent period:
  $$\text{netExpectedMinor} = \max\Big(0,\; \text{expectedAmountMinor} + \sum \text{activeCharges} - \sum \text{activeCredits}\Big)$$
  $$\text{outstandingAmountMinor} = \max\Big(0,\; \text{netExpectedMinor} - \sum \text{activeAllocatedPayments}\Big)$$
- **Guardrail**: A credit cannot reduce `netExpectedMinor` below already-allocated payments on that period (must void/reallocate or refund excess first — prevents silent negative balances).
- **Late fees (`FIN-009`)**: Unpaid rent basis uses `outstandingAmountMinor` as of the evaluation date (filtering adjustments where `effective_on <= as_of_date`). Applying a credit before the grace period expires prevents or reduces late fees automatically.

#### API & UI
- Endpoints:
  - `POST /api/rent-expectations/{expectation_id}/adjustments` (`finance.rent_adjustment.create`)
  - `POST /api/rent-adjustments/{adjustment_id}/void` (`finance.rent_adjustment.void`)
- UI:
  - On **Rent period detail** (`/money?record=expectation&id=...`): show an **Adjustments** list (credits/charges with date, category, reason, void action) and an **Apply credit / adjustment** button right beside **Record payment**.
  - On **Money → Rent** period cards: display a compact `Credit -$150.00` (or `Adjusted`) pill whenever active adjustments exist, and show the updated net amount due.

---

### Gap 2 — Overpayments & Tenant Unapplied Credit Balance

#### Domain & Persistence
Relax the strict `sum(allocations) == amount_minor` constraint on `rent_receipts` when explicitly confirmed as a tenant credit overpayment:

- Allow `0 <= sum(allocations) <= amount_minor` when `allow_unapplied_credit = True` (default `False` so typos/accidental under-allocations are still caught!).
- Derived unapplied balance on any active (non-voided, non-NSF) receipt:
  $$\text{unappliedMinor} = \text{amountMinor} - \sum \text{activeAllocationsForReceipt}$$
- New explicit command `POST /api/leases/{lease_id}/rent-credits/apply` (`finance.rent_credit.apply`):
  - Allocates available `unappliedMinor` from existing receipt(s) (FIFO by `received_on`, `created_at`, or explicit receipt selection) to one or more open `rent_expectations`, inserting standard `rent_receipt_allocations` rows (with `applied_on` date) inside a single `rent_ledger` transaction.
  - Because allocations still link back to the original `rent_receipts` row, voiding or marking that receipt NSF automatically reverses all allocations made from its unapplied credit!

#### API & UI
- On **Record rent payment** (`ReceiptFields`):
  - When `remaining > 0` and no more open periods can absorb the remainder (or the user wants to leave excess as credit):
    - Show a checkbox: **"Keep remaining \$100.00 as tenant credit for future rent"** (instead of blocking submission!).
- On **Money → Rent** (lease-scoped) and **Lease detail**:
  - When a lease has `unappliedCreditMinor > 0`, show a prominent banner: **"Tenant credit available: \$100.00"** with a 1-click **Apply credit to open rent** button whenever an open rent period exists.
- On **Money → Reports (`FIN-003`)**:
  - Received cash includes full `amount_minor` on `received_on`; drill-down cards show `Unapplied credit: $100.00` if any portion remains unallocated.

---

### Gap 3 — Seamless / Automatic Rent Schedule Generation

#### Architectural Approach (Respecting `ARCHITECTURE.md`)
Just like our lazy security-deposit design, keep `leases.execute` free of cross-module Finance writes, while eliminating the manual ceremony in Finance:

1. **Auto-sync on rent read / payment entry (bounded rolling horizon)**:
   - Add a deterministic, idempotent `ensure_rent_schedule(lease_id)` service method in Finance (invoked on demand via `POST /api/leases/{lease_id}/rent-expectations/ensure`, or automatically when opening **Money → Rent** for a signed lease / clicking **Record payment** on a lease with no periods yet):
     - Default anchor: first full billing cycle on or after `effective_on` (matching `paymentDueDay` for monthly, or `effective_on` for weekly).
     - Default rolling horizon:
       - **Fixed-term lease**: full contract end (`contract_ends_on - 1 day`, capped at 24 months ahead).
       - **Month-to-month lease**: rolling `today + 2 months` (extends automatically as calendar months advance, so the current and next month are always ready without manual clicks!).
     - **Guardrail for historical leases** (`occupancy_starts_on < today` with 0 existing expectations): do **not** silently generate years of back-rent! Instead, show a 1-time prompt *"Existing lease — start tracking rent from [date] or generate full history"* so operators never get flooded with 36 fake overdue months.
2. **Keep explicit `finance.rent_expectation.synchronize` as an advanced override**:
   - Available under **Adjust rent schedule** for custom anchors, custom tracking start dates, or responsibility overrides.

#### UI Impact
- **Signed new leases**: Opening **Money → Rent** or **Lease detail** immediately shows the current and upcoming rent periods with zero setup clicks.
- **Month-to-month leases**: New months appear automatically as time advances — no more monthly *"Extend rent schedule"* chore.
- **Historical leases**: Preserves the safe *"Start tracking on"* choice before generating periods.

---

### Gap 4 — Recurring Add-On Charges (Pet Rent, Parking, Utilities)

#### Domain & Persistence
Extend `lease_term_versions` (owned by `leases`) with an optional structured child table `lease_term_recurring_charges` (or JSON-validated canonical array on `lease_term_versions`, normalized as a child table for clean querying/indexing):

- `lease_term_recurring_charges`:
  - `id` (UUID PK)
  - `lease_term_id` (UUID FK → `lease_term_versions.id`, cascade on term replace)
  - `charge_kind` (`"pet_rent"` | `"parking"` | `"storage"` | `"utility"` | `"other"`)
  - `label` (display label, e.g., `"Pet rent (1 dog)"`, `"Assigned garage #4"`, max 100 chars)
  - `amount_minor` (positive integer cents)
  - `prorate` (boolean; defaults to `true` — follows the term's `proration_method` on partial opening/closing periods; `false` charges flat amount even on partial periods)
  - `sort_order` (integer)
- Snapshot onto `rent_expectations`:
  - Add `recurring_charges_minor` (integer cents, default `0`) and `charge_breakdown_json` (immutable JSON array snapshotting `base_rent_minor` + each recurring charge's `chargeKind`, `label`, `fullAmountMinor`, `billedAmountMinor`, `prorated`) so `expected_amount_minor = base_billed_minor + recurring_charges_minor` and historical rent periods remain immutable if lease terms are later replaced!

#### API & UI
- **Lease creation & Edit rent terms** (`lease-fields.tsx`):
  - Add a compact collapsible/repeatable **Recurring monthly charges (optional)** section right below **Base rent** (`+ Add recurring charge`: Type, Label, Amount, Prorate checkbox), showing live **Total monthly rent** (`$2,500.00 base + $50.00 pet rent + $100.00 parking = $2,650.00`).
- **Lease detail** (`/leases/:id`):
  - Show itemized rent breakdown under **Rent and deposit** (`Base rent $2,500.00 · Pet rent $50.00 · Parking $100.00 · Total $2,650.00/mo`).
- **Rent period detail & preview**:
  - Show the itemized line breakdown alongside `Prorated` details.

---

### Gap 5 — Bounced / NSF Payments & NSF Fee Handoff

#### Domain & Persistence
Extend `rent_receipts` reversal metadata (currently `voided_at`, `void_reason`):

- Add `reversal_kind` (nullable `Literal["operator_void", "nsf_returned"]`, CHECK constraint requiring `reversal_kind IS NULL` iff `voided_at IS NULL`).
- Add `returned_on` (nullable ISO date — the bank return date, required when `reversal_kind == "nsf_returned"`, must be `>= received_on` and `<= property_today`).
- **Accounting & Late-fee semantics**:
  - Identical ledger reversal to `void` (removes allocations, reopens `rent_expectations.outstanding_amount_minor`, excludes from `FIN-003` received income).
  - Distinct **NSF / Returned** badge and history entry (so operators, owners, and future tenant statements distinguish a bounced check from a manager typo).
  - Re-triggers `FIN-009` late-fee eligibility check on the reopened rent period (surface a banner if the period is now past grace period).
  - **NSF fee handoff (`FIN-010`)**: Once `FIN-010` lands, the post-NSF confirmation screen offers a 1-click **"Assess NSF fee"** action; until `FIN-010` lands, offers **"Add one-off NSF charge"** (using Gap 1's `rent_expectation_adjustments` with category `other` / reason `NSF returned payment fee`)!

#### API & UI
- Endpoint:
  - `POST /api/rent-receipts/{receipt_id}/return-nsf` (`finance.rent_receipt.return_nsf`) with `{ returnedOn, reason, confirmed, expectedRevision, idempotencyKey }`.
- UI:
  - On **Rent receipt detail** (`/money?record=receipt&id=...`): alongside **Void & replace payment** (for data-entry mistakes), add **Record returned / NSF payment** (for bounced checks/ACH).
  - On **Receipt cards & Reporting drill-down**: display `Returned (NSF)` badge (distinct from `Voided`).

---

## 4. Ordered Implementation Slices

1. **Slice 1 — Rent credits & one-off adjustments (Gap 1)**: Schema + `finance` service/router + `FIN-009` unpaid-basis integration + Rent period detail & Money → Rent UI + tests.
2. **Slice 2 — Bounced / NSF payment reversal (Gap 5)**: Schema (`reversal_kind`, `returned_on`) + `return-nsf` endpoint + Receipt detail UI + post-NSF adjustment handoff + tests.
3. **Slice 3 — Overpayments & tenant unapplied credit (Gap 2)**: Relax receipt allocation rule with explicit confirmation + `apply` credit endpoint + `ReceiptFields` & lease credit banner UI + tests.
4. **Slice 4 — Recurring add-on charges on lease terms (Gap 4)**: `lease_term_recurring_charges` + `rent_expectations` breakdown snapshot + `lease-fields.tsx` / `leasing.tsx` / rent preview UI + tests.
5. **Slice 5 — Automatic rolling rent schedule generation (Gap 3)**: `ensure_rent_schedule` with historical-lease guardrail + automatic invocation on Rent/Lease views + keep `Adjust rent schedule` override + tests.

---

## 5. Validation Test Matrix

| Area | Test cases |
| --- | --- |
| **Happy paths** | 1. Apply `$150` repair credit to an open `$2,000` rent period → net due becomes `$1,850`, recording `$1,850` marks period Paid, `FIN-003` reports `$1,850` received (not `$2,000`).<br>2. Record `$2,100` payment on `$2,000` due with `allowUnappliedCredit=true` → `$100` credit balance appears; apply credit to next month → next month due drops by `$100`.<br>3. Execute new lease with `$2,000` base + `$50` pet rent + `$100` parking → auto-generated periods bill `$2,150` with itemized breakdown (prorating pet rent, optionally flat-billing parking).<br>4. Mark a `$2,000` check receipt `return-nsf` with bank return date → receipt shows `Returned (NSF)`, rent period reopens to `$2,000` due, `FIN-003` received income decreases by `$2,000`. |
| **Invalid combinations** | 1. Credit exceeding unallocated balance on a period → `409 Conflict`.<br>2. Overpayment with `allowUnappliedCredit=false` → rejected (`422`).<br>3. `return-nsf` with `returnedOn < receivedOn` or in the future, or on an already voided/returned receipt → rejected (`422`/`409`).<br>4. Applying more tenant credit than `unappliedMinor` → rejected (`409`).<br>5. Auto-schedule on a historical lease (`occupancyStartsOn < today`) with 0 periods → does **not** auto-generate without explicit operator start date. |
| **Idempotency & retry** | 1. Repeating `rent_adjustment.create`, `rent_credit.apply`, `rent_receipt.return_nsf`, or `ensure_rent_schedule` with the same `idempotencyKey` replays the exact committed result without duplicating rows or double-applying credit.<br>2. Same `idempotencyKey` with mutated payload → `409 Conflict`. |
| **Transaction rollback** | 1. Failure mid-transaction during `rent_credit.apply` (e.g., second target period voided) or `return-nsf` → zero partial allocations, zero partial audit events, `rent_ledger` revision unchanged. |
| **Persistence / schema validation** | 1. CHECK constraints enforce `amount_minor > 0`, valid `adjustment_kind`/`category`/`charge_kind`, and `reversal_kind IS NULL` iff `voided_at IS NULL`.<br>2. `schema_validation.py` and `command_validation.py` validate all new tables, columns, and command operations.<br>3. `docs/database/` (`overview.md`, `schema-resources.md`, `finance.md`, `leases.md`) updated alongside DDL. |
| **Backup / restore** | 1. Export workspace containing rent credits, unapplied credit applications, recurring add-on charges, and an NSF-returned receipt; restore into a fresh workspace; verify balances, `FIN-003` totals, `FIN-009` late-fee eligibility, and command replay all match. |
| **Query-budget / N+1 constraints** | 1. Money → Rent directory page (`GET /api/rent-expectations`) batches adjustment totals and unapplied credit totals in constant queries (no per-period N+1).<br>2. Lease detail and `DASH-001` Home attention reads stay within existing SELECT budgets. |

---

## 6. Accepted Decisions

1. **Gap 1 — Adjustment scope**: **Both credits/concessions and simple one-off charges** on a rent period in Slice 1 (keeping automated fee schedules in `FIN-010`).
2. **Gap 2 — Unapplied credit application**: **Explicit 1-click apply** (`Apply $X credit` button when an open rent period exists) so landlords control which month a credit offsets and audit history stays clear.
3. **Gap 3 — Auto-schedule horizon**: **Current month + 2 months ahead** for month-to-month leases (full contract end capped at 24 months for fixed-term leases; historical leases with 0 periods keep the explicit start-tracking prompt).
4. **Gap 4 — Late-fee basis with recurring charges**: **Total billed rent** (`base + recurring charges`, matching `rent_expectations.expected_amount_minor`).

---

## 7. Implementation Checkpoint

- **Date**: 2026-12-06
- **Slices delivered**:
  - **Slice 1 (Rent credits, concessions & one-off adjustments)**: Added `rent_expectation_adjustments` table, `POST /api/rent-expectations/{expectation_id}/adjustments` & `POST /api/rent-adjustments/{adjustment_id}/void`, `netExpectedAmountMinor` & `FIN-009` unpaid-basis integration, inline Adjustments panel in `rent-expectation-detail.tsx`, and credit/charge pills in `money.tsx`.
  - **Slice 2 (Bounced / NSF payment reversals)**: Added `reversal_kind` & `returned_on` on `rent_receipts`, `POST /api/rent-receipts/{receipt_id}/return-nsf`, `Returned (NSF)` status & inline return-NSF workflow + post-NSF adjustment handoff link in `rent-receipt-detail.tsx`.
  - **Slice 3 (Overpayments & explicit 1-click tenant credit)**: Added `allowUnappliedCredit` on `RecordReceiptCommand`, `applied_on` on `rent_receipt_allocations`, `POST /api/leases/{lease_id}/rent-credits/apply`, overpayment credit checkbox in `receipt-fields.tsx`, and 1-click **Apply credit to open rent** banner in `money.tsx`.
  - **Slice 4 (Recurring add-on charges on lease terms)**: Added `lease_term_recurring_charges` table, `recurring_charges_minor` & `charge_breakdown_json` snapshot on `rent_expectations`, repeatable **Recurring add-on charges** editor in `lease-fields.tsx`, itemized display on `leasing.tsx` and `rent-expectation-detail.tsx`.
  - **Slice 5 (Automatic rolling rent schedules)**: Added idempotent `POST /api/leases/{lease_id}/rent-expectations/ensure` with historical-lease start-tracking guardrail (`needsTrackingStart`) and automatic invocation on lease-scoped Money → Rent in `money.tsx`.
- **Validation**:
  - Backend: `test_fin011_rent_workflow_real_world_gaps_end_to_end` + existing `test_finance.py` & `test_leases.py` + `validate_finance_commands` passed; `ruff check` & `ruff format --check` passed across all 21 changed Python files.
  - Contracts & Frontend: OpenAPI + TypeScript contracts regenerated; `npm run typecheck`, `npm run lint`, `npm run format:check`, and `npm run package:web` validated.
