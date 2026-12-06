# Security Deposit Seamless UX Design (Removing the "Deposit Account" Setup Step)

- **Status**: Implemented (Slices 1–4 complete)
- **Owning modules**: `finance` (security-deposit ledger), `web` (Lease detail, Money → Deposits, deposit workflows)
- **Related docs**: [ARCHITECTURE.md](../ARCHITECTURE.md), [PRODUCT_BRIEF.md](../PRODUCT_BRIEF.md), [operator-experience.md](../ui/operator-experience.md), [deposit-workflow-remediation.md](deposit-workflow-remediation.md), [LEASE_TERMS_EXTENSION_DESIGN.md](LEASE_TERMS_EXTENSION_DESIGN.md)

---

## 1. Problem Statement

Today, security-deposit tracking leaks a backend storage aggregate (`security_deposit_accounts`) into the operator UI:

1. After signing a lease that already specifies an agreed security deposit (e.g., `$2,500.00`), the Lease detail page says *"Deposit account not set up yet"* and requires clicking **Create deposit account** before recording a deposit payment.
2. In **Money → Deposits**, an operator must first run `finance.deposit_account.create`, land on the newly created account, and only then click **Record deposit receipt**.
3. Operator-facing copy repeatedly refers to **"deposit account"** — jargon that confuses landlords (who associate "account" with a bank escrow account) when they simply want to record and manage a lease’s **security deposit**.

In real-world property management, a lease already *has* a security deposit once its terms are agreed. Operators expect to go straight from a signed lease to **Record deposit payment** (or **Start deposit settlement** at move-out) in one step.

---

## 2. Architectural Direction

### Options Evaluated

| Option | How it works | Pros | Cons |
| --- | --- | --- | --- |
| **A. Lazy atomic creation in Finance (Recommended)** | `DepositService` atomically ensures the underlying `security_deposit_accounts` row exists inside the **same SQLite transaction** as the first deposit write (e.g., recording a deposit payment or starting a settlement). `leases.execute` stays untouched. | Preserves [ARCHITECTURE.md](../ARCHITECTURE.md) (*"Finance explicitly synchronizes Lease terms and records money. Lease execution does not silently create expectations"*); keeps same-day `lease.void` clean (no orphan finance rows blocking void); works retroactively for all already-executed leases with zero migration; zero unused `$0` deposit rows. | Lease-scoped first write needs a lease-level endpoint (or `leaseId` entry path) alongside existing account-scoped endpoints. |
| **B. Eager creation on `lease.execute`** | `leases.execute` calls a Finance port to create a `security_deposit_accounts` row whenever `agreedSecurityDepositMinor > 0`. | Every signed lease immediately has an `accountId`. | Violates the `leases` → `finance` separation principle; complicates same-day `lease.void` (finance records exist immediately on execution); requires backfilling already-executed leases; still leaves `$0` leases needing a fallback path. |

### Recommendation: **Option A — Lazy Atomic Initialization in Finance**

- Keep `security_deposit_accounts` as an internal Finance ledger aggregate (no database schema change or migration needed).
- Introduce lease-scoped first-action support in `DepositService` so the operator’s first real action (**Record deposit payment** or **Start deposit settlement**) creates the underlying `security_deposit_accounts` row and performs the action **in one atomic transaction**.
- Remove **Create deposit account** from normal UI entry points and replace **"deposit account"** terminology with **"security deposit"** across operator-facing copy.

---

## 3. Domain, API & Persistence Contract

### 3.1 Internal `ensure_account` Helper (Finance)

Inside `DepositService` (`application/apps/server/app/modules/finance/application/deposit_service.py`):

- Add an internal transaction helper `_ensure_account_in_tx(tx, lease_id, lease_term_id, instant, correlation_id)`:
  1. Look up `tx.account_for_lease(lease_id)`. If it already exists, return it unchanged (and verify `expected_revision` against its `deposit_account_revision` when called from an existing-account command).
  2. If absent:
     - Resolve the target lease term: use explicit `lease_term_id` if provided, otherwise resolve the lease’s latest active/effective term (`tx.latest_lease_term(lease_id)`).
     - Validate the lease exists and is eligible (`status in {"executed", "ended", "terminated"}` — draft and void leases remain blocked).
     - Insert the `security_deposit_accounts` row with `agreed_amount_minor = context["agreedSecurityDepositMinor"]`, `currency_code = "USD"`, and emit the standard `security_deposit_account` `created` audit event under the same `correlation_id`.
     - Return the newly inserted account row (at revision `0`).

### 3.2 Lease-Scoped First-Action Endpoints (Additive, Backward-Compatible)

Add two additive endpoints on the Finance deposit router (`deposit_router.py`):

1. **`POST /api/leases/{lease_id}/security-deposit/receipts`** (`finance.deposit_receipt.create_for_lease` or unified with `finance.deposit_receipt.create`):
   - Accepts the same receipt payload as `POST /api/security-deposits/{account_id}/receipts`, plus optional `leaseTermId` (defaults to latest lease term when creating the ledger).
   - Inside one transaction: calls `_ensure_account_in_tx(...)` and records the receipt, bumping the account revision and recording one idempotent `finance_command_operations` entry keyed by `idempotencyKey`.
   - Returns the created receipt (including `accountId` so the UI immediately links to `/money?record=deposit&id={accountId}`).
2. **`POST /api/leases/{lease_id}/security-deposit/settlements`** (for starting move-out settlement directly on a lease that had no prior deposit receipt recorded, e.g., `$0` or disputed move-out):
   - Inside one transaction: calls `_ensure_account_in_tx(...)` and creates the draft settlement.
   - Returns the created settlement (including `accountId`).

### 3.3 Backward Compatibility & Idempotency

- Keep `POST /api/leases/{lease_id}/security-deposit` (`finance.deposit_account.create`) intact for existing API clients and tests; do not break existing contracts.
- **Idempotency**: Retrying `POST /api/leases/{lease_id}/security-deposit/receipts` with the same `idempotencyKey` replays the original receipt response without creating a second account or second receipt (reusing the existing `finance_command_operations` lookup by `idempotency_key` before scope resolution).
- **Concurrency**:
  - If two requests race to record the first receipt for the same lease, SQLite’s single-writer lock + `UNIQUE(lease_id)` on `security_deposit_accounts` guarantees at most one account is created; the second request either hits `expected_revision` mismatch (`409 Conflict`) or duplicate-receipt detection (`409 Conflict`).
- **Transaction Rollback**:
  - If receipt validation fails (e.g., invalid amount, future date, duplicate unconfirmed, archived party), the entire transaction rolls back — **no empty `security_deposit_accounts` row is left behind**.

### 3.4 Schema Impact

- **Zero DDL or migration changes required.** All existing tables, foreign keys, unique constraints (`security_deposit_accounts.lease_id`), and audit event schemas remain unchanged.

---

## 4. Operator UI & Workflow Design

### 4.1 Lease Detail Page (`/leases/:id`)

In the **Rent and deposit** section (`leasing.tsx`):

| Lease State | Current UI | New UI |
| --- | --- | --- |
| **Draft** | Shows agreed deposit terms only (no deposit account status). | Unchanged (agreed deposit terms only). |
| **Signed / Ended (no deposit recorded yet)** | *"Deposit account not set up yet."* + **Create deposit account** button. | Shows **Agreed deposit** (`$2,500.00`), **Received** (`$0.00`), and direct primary action **Record deposit payment** (links straight to `/money?workflow=finance.deposit_receipt.create&leaseId={id}`). If ended/moved-out, also shows **Start settlement**. |
| **Signed / Ended (deposit recorded)** | Shows agreed, received, held, refunded, status + **View deposit account**. | Shows the same compact summary + **View security deposit** (linking to `/money?record=deposit&id={accountId}`) and **Record deposit payment** when `received < agreed`. |

### 4.2 Post-Signing Handoff (`saved-command.tsx`)

- After `lease.execute` succeeds on a lease with `agreedSecurityDepositMinor > 0`:
  - Replace *"Set up deposit account"* with **Record deposit payment** (going straight to the deposit receipt form with lease + agreed deposit amount pre-filled).

### 4.3 Money → Deposits Tab (`/money?tab=deposits`)

- Replace the top **Create deposit account** button with **Record deposit payment**:
  - From a **lease-scoped** view (`/money?leaseId=...&tab=deposits`): opens **Record deposit payment** directly for that lease (pre-filled with lease, tenant as `Received from`, and agreed deposit amount).
  - From a **property-scoped** view (`/money?propertyId=...&tab=deposits`): if 1 executed lease has no deposit recorded yet, pre-fills it; if 2+, shows the scoped **Select a lease** picker.
  - From the **workspace** view (`/money?tab=deposits`): shows a lease picker (filtering executed leases) and opens the receipt form immediately once selected.
- Add an optional **Awaiting deposit** summary/hint (or filter) for signed leases with `agreedSecurityDepositMinor > 0` and `$0` received, so operators can spot uncollected deposits without creating empty accounts first.

### 4.4 Terminology Cleanup

Replace **"deposit account"** with **"security deposit"** across operator-facing copy:

| Current label | New label |
| --- | --- |
| `Create deposit account` / `Set up deposit account` | Removed from primary UI; replaced by `Record deposit payment` |
| `View deposit account` | `View security deposit` |
| `Deposit account summary` | `Security deposit summary` |
| `Deposit accounts` (counts / empty states) | `Security deposits` |
| `Back to deposit account` | `Back to security deposit` |

*(Internal URLs like `/money?record=deposit&id=...` and tab `Deposits` stay unchanged.)*

---

## 5. Implementation Slices

1. **Slice 1 — Finance lease-scoped atomic deposit commands (Backend)**
   - Add `_ensure_account_in_tx` in `DepositService`.
   - Add `POST /api/leases/{lease_id}/security-deposit/receipts` and `POST /api/leases/{lease_id}/security-deposit/settlements` with full idempotency, concurrency, rollback, and audit coverage.
   - Regenerate OpenAPI & TypeScript contracts (`npm run contracts`).
   - *Acceptance*: Recording a deposit receipt on a signed lease with no prior `security_deposit_accounts` row succeeds in 1 request, creates the account + receipt atomically, replays idempotently, and rolls back the account if receipt validation fails.

2. **Slice 2 — Direct Record Deposit Payment workflow (Frontend)**
   - Update `MoneyCommand` (`finance.deposit_receipt.create`) to support `leaseId` (when no `target` account exists yet), pre-filling `amount` with `agreedSecurityDepositMinor`, `receivedFromPartyId` with the primary tenant, and dispatching to the lease-scoped endpoint.
   - Update `SavedCommand` so saving the first deposit receipt links directly to **View security deposit** (`/money?record=deposit&id={accountId}`).
   - *Acceptance*: Clicking **Record deposit payment** on a newly signed lease records the payment in 1 form submission and navigates to the live security-deposit detail page.

3. **Slice 3 — Lease detail, Deposits queue, and terminology cleanup (Frontend)**
   - Update `leasing.tsx`, `deposit-queue.tsx`, `deposit-context.tsx`, `coverage-money-action.ts`, and `saved-command.tsx` to remove **Create deposit account** from primary UI paths and adopt **Security deposit** copy.
   - *Acceptance*: No normal operator flow mentions "deposit account" or requires a separate account-creation step.

4. **Slice 4 — Browser & regression verification**
   - Update existing Playwright specs (`money.spec.ts`, `leasing-inspections.spec.ts`, `deposit-*.spec.ts`) for the streamlined 1-step flow and renamed labels.
   - Add end-to-end test: create lease → execute → click **Record deposit payment** → submit → verify deposit detail shows received balance and audit trail.

---

## 6. Validation Test Matrix

| Area | Test cases |
| --- | --- |
| **Happy paths** | 1. Execute residential lease (`$2,500` agreed deposit) → record deposit payment directly via lease-scoped endpoint → verifies account auto-created + receipt recorded + `activeReceivedAmount == "2500.00"`.<br>2. Record a second deposit receipt on the same lease → reuses existing account without error.<br>3. Start move-out settlement directly on an ended lease with no prior deposit receipt → auto-creates account + draft settlement.<br>4. `$0` agreed deposit lease → still allows recording a receipt or settlement if needed. |
| **Invalid combinations** | 1. Draft or void lease → rejected (`409` / `400`), no account created.<br>2. Non-existent `leaseId` or mismatched `leaseTermId` → `404`, no account created.<br>3. Negative/zero receipt amount or unconfirmed duplicate receipt → rejected, no account created. |
| **Idempotency & retry** | 1. Re-sending the same `idempotencyKey` with identical payload replays the exact original receipt + `accountId` without duplicating account or receipt.<br>2. Re-sending the same `idempotencyKey` with a different payload returns `409 Conflict`.<br>3. Recovery lookup (`/api/finance/command-operations/{idempotency_key}`) returns the committed receipt. |
| **Transaction rollback** | 1. Force validation failure after `_ensure_account_in_tx` (e.g., invalid masked reference or duplicate receipt rejection) → verify `security_deposit_accounts` count remains `0` and no orphan audit events exist. |
| **Persistence / schema validation** | 1. Existing `schema_validation` checks pass unchanged; `UNIQUE(lease_id)` prevents duplicate accounts; audit trail records `security_deposit_account.created` + `security_deposit_receipt.created` sharing the same `correlation_id`. |
| **Backup / restore** | 1. Backup workspace after 1-step lease-scoped deposit receipt, restore into fresh workspace, verify deposit detail, balance, receipt history, and idempotency replay all match. |
| **Query-budget / N+1 constraints** | 1. Lease detail page performs at most 1 deposit lookup (`GET /api/leases/{lease_id}/security-deposit`, `404` treated cleanly as "none recorded yet").<br>2. Deposits queue (`GET /api/security-deposits`) remains bounded to constant query count per page with no per-row lease N+1 queries. |

---

## 7. Accepted Decisions

1. **Default receipt amount pre-fill**: **Yes** — when opening **Record deposit payment** for a lease with `$0` received so far, pre-fill `Amount` with `agreedSecurityDepositMinor` (editable by the operator).
2. **Awaiting-deposit visibility on `/money?tab=deposits`**: **Slices 1–3 first** — keep `/money?tab=deposits` single-source with a direct **Record deposit payment** button; defer an *Awaiting deposit* filter to a follow-up if needed.
3. **Greenfield cleanup of `finance.deposit_account.create`**: Remove `finance.deposit_account.create` from operator-facing UI and the workflow catalog (no legacy UI/workflow fallback); keep `security_deposit_accounts` strictly as an internal Finance ledger initialized atomically by `_ensure_account_in_tx`.

---

## 8. Delivery Checkpoint (2026-12-06)

- **Slice 1 (Backend)**: Implemented `latest_term_context`, `latest_lease_context`, `_ensure_account_in_tx`, `_lease_command_write`, `record_receipt_for_lease`, `create_settlement_for_lease`, `POST /api/leases/{lease_id}/security-deposit/receipts`, `POST /api/leases/{lease_id}/security-deposit/settlements`, operator recovery schemas/bindings, and regenerated OpenAPI & TypeScript contracts.
- **Slice 2 (Direct Record Deposit Payment workflow)**: Updated `MoneyCommand` (`money-command.tsx`) to support `finance.deposit_receipt.create_for_lease` and `finance.deposit_settlement.create_for_lease` (with automatic single-lease prefill for property scope, scoped lease picker for multi-unit/workspace scope, automatic redirect to existing account when one already exists, and agreed deposit amount pre-fill when `$0` received).
- **Slice 3 (Lease detail, Deposits tab, and copy cleanup)**: Updated `leasing.tsx`, `deposit-queue.tsx`, `saved-command.tsx`, and `coverage-money-action.ts` to remove **Create deposit account** / **Set up deposit account** from operator flows and use **Security deposit** / **Record deposit payment** terminology.
- **Validation**:
  - Python: `ruff check` + `ruff format --check` clean; `test_lease_scoped_deposit_receipt_auto_creates_account_idempotently_and_rolls_back_on_error` (rollback, atomic creation, idempotent replay, `validate_finance_commands`) passed; `test_recovery_composition.py` (`58 passed`).
  - Frontend: `eslint --max-warnings 0`, `prettier --check`, `npm run typecheck` (263 source files), `npm run contracts:check`, and `npm run package:web` all passed.
- **Slice 4 (Browser spec updates)**: Updated `money.spec.ts`, `lease-ending.spec.ts`, `search-coverage.spec.ts`, and `leasing-inspections.spec.ts` to match the 1-step **Record deposit payment** flow, pre-filled deposit amount, and **Security deposit** labels; validated with `eslint --max-warnings 0`, `prettier --check`, and `npm run typecheck`.
