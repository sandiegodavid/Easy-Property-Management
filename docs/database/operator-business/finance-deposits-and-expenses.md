# Operator business database — Finance — security deposits, expenses and command receipts

[Operator business index](../operator-business.md) · [Database schema master](../overview.md) · [Schema resource ownership](../schema-resources.md)

Part of the Operator business SQLite schema dictionary ([`0001_initial_schema.py`](../../../application/database/sqlite-migrations/versions/0001_initial_schema.py), 15 tables in this domain). Owning guides: [Finance](../../modules/finance.md).

In this guide: [Entity-relationship diagram](#entity-relationship-diagram) · [`security_deposit_accounts`](#security_deposit_accounts) · [`security_deposit_receipts`](#security_deposit_receipts) · [`security_deposit_settlements`](#security_deposit_settlements) · [`security_deposit_settlement_receipts`](#security_deposit_settlement_receipts) · [`security_deposit_credits`](#security_deposit_credits) · [`security_deposit_deductions`](#security_deposit_deductions) · [`security_deposit_deduction_sources`](#security_deposit_deduction_sources) · [`security_deposit_refunds`](#security_deposit_refunds) · [`security_deposit_transfers`](#security_deposit_transfers) · [`expense_categories`](#expense_categories) · [`expense_category_command_operations`](#expense_category_command_operations) · [`expenses`](#expenses) · [`expense_refunds`](#expense_refunds) · [`finance_command_revisions`](#finance_command_revisions) · [`finance_command_operations`](#finance_command_operations)

## Security deposit workflow real-world gaps (`FIN-013`)

- `security_deposit_receipts` includes `reversal_kind` (`'void' | 'nsf_return'`, null iff `voided_at` is null) and `returned_on` (ISO date, required iff `reversal_kind = 'nsf_return'`).
- `security_deposit_deduction_sources` includes `'late_fee_assessment'` in `source_kind` along with `apply_to_ledger` (`0 | 1`), `application_status` (`'not_applicable' | 'applied' | 'reversed'`), `applied_rent_adjustment_id` (FK → `rent_expectation_adjustments.id`), and `applied_late_fee_receipt_id` (FK → `late_fee_receipts.id`).
- `security_deposit_settlements` includes `tenant_owes_minor` (non-negative integer when approved/completed, mutually exclusive with `refund_due_minor > 0` so `refund_due_minor - tenant_owes_minor = receipt_total_minor + credit_total_minor - deduction_total_minor`), `deficiency_acknowledged` (`0 | 1`), `forwarding_address`, `notice_sent_on`, `notice_delivery_method` (`'mail' | 'certified_mail' | 'email' | 'hand_delivered' | 'portal' | 'other'`), `notice_reference`, `dispute_status` (`'none' | 'open' | 'resolved'`), `dispute_recorded_on`, `dispute_notes`, and `dispute_resolved_on`.
- `security_deposit_refunds` includes `delivery_status` (`'issued' | 'cleared' | 'returned_unclaimed' | 'escheated'`), `delivery_status_updated_on`, and `delivery_status_notes`.
- `security_deposit_transfers` (owned by `finance`, FKs → `security_deposit_accounts.id` and `leases.id`, indexed on `(from_account_id, transferred_on)` and `(to_account_id, transferred_on)`, unique `idempotency_key`) records internal lease-renewal security-deposit carryovers (`from_account_id != to_account_id`, positive integer `amount_minor`, USD, voidable).
- Workflow and contract details: [Finance module guide](../../modules/finance.md#security-deposits).

## Entity-relationship diagram

```mermaid
erDiagram
    SPACES ||--o{ SECURITY_DEPOSIT_ACCOUNTS : space_id
    PROPERTIES ||--o{ SECURITY_DEPOSIT_ACCOUNTS : property_id
    LEASE_TERM_VERSIONS ||--o{ SECURITY_DEPOSIT_ACCOUNTS : lease_term_id
    LEASES ||--o| SECURITY_DEPOSIT_ACCOUNTS : lease_id
    SECURITY_DEPOSIT_RECEIPTS o|--o| SECURITY_DEPOSIT_RECEIPTS : replaces_receipt_id
    PARTIES o|--o{ SECURITY_DEPOSIT_RECEIPTS : received_by_party_id
    PARTIES o|--o{ SECURITY_DEPOSIT_RECEIPTS : received_from_party_id
    SECURITY_DEPOSIT_ACCOUNTS ||--o{ SECURITY_DEPOSIT_RECEIPTS : account_id
    SECURITY_DEPOSIT_SETTLEMENTS o|--o| SECURITY_DEPOSIT_SETTLEMENTS : replaces_settlement_id
    SECURITY_DEPOSIT_ACCOUNTS ||--o{ SECURITY_DEPOSIT_SETTLEMENTS : account_id
    SECURITY_DEPOSIT_RECEIPTS ||--o{ SECURITY_DEPOSIT_SETTLEMENT_RECEIPTS : receipt_id
    SECURITY_DEPOSIT_SETTLEMENTS ||--o{ SECURITY_DEPOSIT_SETTLEMENT_RECEIPTS : settlement_id
    SECURITY_DEPOSIT_SETTLEMENTS ||--o{ SECURITY_DEPOSIT_CREDITS : settlement_id
    SECURITY_DEPOSIT_SETTLEMENTS ||--o{ SECURITY_DEPOSIT_DEDUCTIONS : settlement_id
    LATE_FEE_RECEIPTS o|--o{ SECURITY_DEPOSIT_DEDUCTION_SOURCES : applied_late_fee_receipt_id
    RENT_EXPECTATION_ADJUSTMENTS o|--o{ SECURITY_DEPOSIT_DEDUCTION_SOURCES : applied_rent_adjustment_id
    SECURITY_DEPOSIT_DEDUCTIONS ||--o{ SECURITY_DEPOSIT_DEDUCTION_SOURCES : deduction_id
    SECURITY_DEPOSIT_REFUNDS o|--o| SECURITY_DEPOSIT_REFUNDS : replaces_refund_id
    PARTIES ||--o{ SECURITY_DEPOSIT_REFUNDS : recipient_party_id
    SECURITY_DEPOSIT_SETTLEMENTS ||--o{ SECURITY_DEPOSIT_REFUNDS : authorized_by_settlement_id
    SECURITY_DEPOSIT_ACCOUNTS ||--o{ SECURITY_DEPOSIT_REFUNDS : account_id
    LEASES ||--o{ SECURITY_DEPOSIT_TRANSFERS : to_lease_id
    LEASES ||--o{ SECURITY_DEPOSIT_TRANSFERS : from_lease_id
    SECURITY_DEPOSIT_ACCOUNTS ||--o{ SECURITY_DEPOSIT_TRANSFERS : to_account_id
    SECURITY_DEPOSIT_ACCOUNTS ||--o{ SECURITY_DEPOSIT_TRANSFERS : from_account_id
    EXPENSE_CATEGORIES ||--o{ EXPENSE_CATEGORY_COMMAND_OPERATIONS : category_id
    EXPENSES o|--o| EXPENSES : replaces_expense_id
    PARTIES o|--o{ EXPENSES : paid_by_party_id
    PROVIDER_PROFILES o|--o{ EXPENSES : provider_party_id
    EXPENSE_CATEGORIES ||--o{ EXPENSES : category_id
    SPACES o|--o{ EXPENSES : space_id
    PROPERTIES ||--o{ EXPENSES : property_id
    EXPENSE_REFUNDS o|--o| EXPENSE_REFUNDS : replaces_refund_id
    EXPENSES ||--o{ EXPENSE_REFUNDS : expense_id
    SECURITY_DEPOSIT_ACCOUNTS o|--o| FINANCE_COMMAND_REVISIONS : deposit_account_id
    EXPENSES o|--o| FINANCE_COMMAND_REVISIONS : expense_id
    LEASES o|--o| FINANCE_COMMAND_REVISIONS : lease_id
    FINANCE_COMMAND_REVISIONS ||--o{ FINANCE_COMMAND_OPERATIONS : "scope_kind, scope_id"
```

## Tables

### `security_deposit_accounts`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_id` | `VARCHAR` | No | — | UNIQUE; FK → [`leases`](leases-and-inspections.md#leases).`id` |
| `lease_term_id` | `VARCHAR` | No | — | FK → [`lease_term_versions`](leases-and-inspections.md#lease_term_versions).`id` |
| `property_id` | `VARCHAR` | No | — | FK → [`properties`](portfolio-and-directory.md#properties).`id` |
| `space_id` | `VARCHAR` | No | — | FK → [`spaces`](portfolio-and-directory.md#spaces).`id` |
| `agreed_amount_minor` | `INTEGER` | No | — | — |
| `currency_code` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `security_deposit_accounts_property` (`property_id`, `space_id`)
- **Check constraints:** `typeof(agreed_amount_minor) = 'integer' AND agreed_amount_minor BETWEEN 0 AND 9999999999`; `currency_code = 'USD'`

### `security_deposit_receipts`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `account_id` | `VARCHAR` | No | — | FK → `security_deposit_accounts`.`id` |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `received_on` | `VARCHAR` | No | — | — |
| `amount_minor` | `INTEGER` | No | — | — |
| `currency_code` | `VARCHAR` | No | — | — |
| `received_from_party_id` | `VARCHAR` | Yes | — | FK → [`parties`](portfolio-and-directory.md#parties).`id` |
| `received_from_name` | `VARCHAR` | Yes | — | — |
| `received_by_kind` | `VARCHAR` | No | — | — |
| `received_by_party_id` | `VARCHAR` | Yes | — | FK → [`parties`](portfolio-and-directory.md#parties).`id` |
| `received_by_name` | `VARCHAR` | Yes | — | — |
| `reference` | `VARCHAR` | Yes | — | — |
| `notes` | `VARCHAR` | Yes | — | — |
| `replaces_receipt_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `security_deposit_receipts`.`id` |
| `voided_at` | `VARCHAR` | Yes | — | — |
| `void_reason` | `VARCHAR` | Yes | — | — |
| `reversal_kind` | `VARCHAR` | Yes | — | — |
| `returned_on` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `security_deposit_receipts_account_date` (`account_id`, `received_on`, `id`); INDEX `security_deposit_receipts_lifecycle_date` (`voided_at`, `received_on`, `account_id`, `id`); INDEX `security_deposit_receipts_duplicate` (`account_id`, `received_on`, `amount_minor`, `received_from_party_id`) `WHERE voided_at IS NULL`
- **Check constraints:** `length(request_fingerprint) = 64`; `typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999`; `currency_code = 'USD'`; `received_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND received_on >= '1900-01-01' AND date(received_on, '+0 days') = received_on`; `(received_from_party_id IS NULL AND received_from_name IS NULL) OR (received_from_party_id IS NOT NULL AND length(trim(received_from_name)) BETWEEN 1 AND 200)`; `(received_by_kind = 'local_operator' AND received_by_party_id IS NULL AND received_by_name IS NULL) OR (received_by_kind = 'party' AND received_by_party_id IS NOT NULL AND length(trim(received_by_name)) BETWEEN 1 AND 200)`; `received_by_kind IN ('local_operator', 'party')`; `reference IS NULL OR length(trim(reference)) BETWEEN 1 AND 200`; `notes IS NULL OR length(trim(notes)) BETWEEN 1 AND 4000`; `replaces_receipt_id IS NULL OR replaces_receipt_id != id`; `(voided_at IS NULL AND void_reason IS NULL AND reversal_kind IS NULL AND returned_on IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000 AND ((reversal_kind IS NULL AND returned_on IS NULL) OR (reversal_kind = 'void' AND returned_on IS NULL) OR (reversal_kind = 'nsf_return' AND returned_on IS NOT NULL AND returned_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND returned_on >= '1900-01-01' AND date(returned_on, '+0 days') = returned_on)))`
- **Triggers:** `epm_closed_security_deposit_receipts`

### `security_deposit_settlements`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `account_id` | `VARCHAR` | No | — | FK → `security_deposit_accounts`.`id` |
| `status` | `VARCHAR` | No | — | — |
| `settlement_due_on` | `VARCHAR` | No | — | — |
| `legal_rule_reference` | `VARCHAR` | Yes | — | — |
| `review_notes` | `VARCHAR` | Yes | — | — |
| `eligibility_override_reason` | `VARCHAR` | Yes | — | — |
| `deadline_override_reason` | `VARCHAR` | Yes | — | — |
| `receipt_total_minor` | `INTEGER` | Yes | — | — |
| `credit_total_minor` | `INTEGER` | Yes | — | — |
| `deduction_total_minor` | `INTEGER` | Yes | — | — |
| `refund_due_minor` | `INTEGER` | Yes | — | — |
| `tenant_owes_minor` | `INTEGER` | Yes | — | — |
| `deficiency_acknowledged` | `INTEGER` | No | — | — |
| `forwarding_address` | `VARCHAR` | Yes | — | — |
| `notice_sent_on` | `VARCHAR` | Yes | — | — |
| `notice_delivery_method` | `VARCHAR` | Yes | — | — |
| `notice_reference` | `VARCHAR` | Yes | — | — |
| `dispute_status` | `VARCHAR` | No | — | — |
| `dispute_recorded_on` | `VARCHAR` | Yes | — | — |
| `dispute_notes` | `VARCHAR` | Yes | — | — |
| `dispute_resolved_on` | `VARCHAR` | Yes | — | — |
| `replaces_settlement_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `security_deposit_settlements`.`id` |
| `approved_at` | `VARCHAR` | Yes | — | — |
| `completed_at` | `VARCHAR` | Yes | — | — |
| `voided_at` | `VARCHAR` | Yes | — | — |
| `void_reason` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `security_deposit_settlements_status_approval` (`status`, `approved_at`, `account_id`); UNIQUE INDEX `security_deposit_settlements_one_current` (`account_id`) `WHERE status != 'voided'`
- **Check constraints:** `status IN ('draft', 'approved', 'completed', 'voided')`; `settlement_due_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND settlement_due_on >= '1900-01-01' AND date(settlement_due_on, '+0 days') = settlement_due_on`; `legal_rule_reference IS NULL OR length(trim(legal_rule_reference)) BETWEEN 1 AND 500`; `review_notes IS NULL OR length(trim(review_notes)) BETWEEN 1 AND 4000`; `deficiency_acknowledged IN (0, 1)`; `forwarding_address IS NULL OR length(trim(forwarding_address)) BETWEEN 1 AND 500`; `notice_sent_on IS NULL OR (notice_sent_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND notice_sent_on >= '1900-01-01' AND date(notice_sent_on, '+0 days') = notice_sent_on)`; `notice_delivery_method IS NULL OR notice_delivery_method IN ('mail', 'certified_mail', 'email', 'hand_delivered', 'portal', 'other')`; `notice_reference IS NULL OR length(trim(notice_reference)) BETWEEN 1 AND 200`; `dispute_status IN ('none', 'open', 'resolved')`; `dispute_recorded_on IS NULL OR (dispute_recorded_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND dispute_recorded_on >= '1900-01-01' AND date(dispute_recorded_on, '+0 days') = dispute_recorded_on)`; `dispute_notes IS NULL OR length(trim(dispute_notes)) BETWEEN 1 AND 2000`; `dispute_resolved_on IS NULL OR (dispute_resolved_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND dispute_resolved_on >= '1900-01-01' AND date(dispute_resolved_on, '+0 days') = dispute_resolved_on)`; `(status = 'draft' AND receipt_total_minor IS NULL AND credit_total_minor IS NULL AND deduction_total_minor IS NULL AND refund_due_minor IS NULL AND tenant_owes_minor IS NULL AND approved_at IS NULL AND completed_at IS NULL AND voided_at IS NULL AND void_reason IS NULL) OR (status = 'approved' AND receipt_total_minor IS NOT NULL AND credit_total_minor IS NOT NULL AND deduction_total_minor IS NOT NULL AND refund_due_minor IS NOT NULL AND tenant_owes_minor IS NOT NULL AND approved_at IS NOT NULL AND completed_at IS NULL AND voided_at IS NULL AND void_reason IS NULL) OR (status = 'completed' AND receipt_total_minor IS NOT NULL AND credit_total_minor IS NOT NULL AND deduction_total_minor IS NOT NULL AND refund_due_minor IS NOT NULL AND tenant_owes_minor IS NOT NULL AND approved_at IS NOT NULL AND completed_at IS NOT NULL AND voided_at IS NULL AND void_reason IS NULL) OR (status = 'voided' AND voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000 AND ((approved_at IS NULL AND completed_at IS NULL AND receipt_total_minor IS NULL AND credit_total_minor IS NULL AND deduction_total_minor IS NULL AND refund_due_minor IS NULL AND tenant_owes_minor IS NULL) OR (approved_at IS NOT NULL AND receipt_total_minor IS NOT NULL AND credit_total_minor IS NOT NULL AND deduction_total_minor IS NOT NULL AND refund_due_minor IS NOT NULL AND tenant_owes_minor IS NOT NULL)))`; `receipt_total_minor IS NULL OR (typeof(receipt_total_minor) = 'integer' AND typeof(credit_total_minor) = 'integer' AND typeof(deduction_total_minor) = 'integer' AND typeof(refund_due_minor) = 'integer' AND typeof(tenant_owes_minor) = 'integer' AND receipt_total_minor BETWEEN 0 AND 9999999999 AND credit_total_minor BETWEEN 0 AND 9999999999 AND deduction_total_minor BETWEEN 0 AND 9999999999 AND refund_due_minor BETWEEN 0 AND 9999999999 AND tenant_owes_minor BETWEEN 0 AND 9999999999 AND (refund_due_minor = 0 OR tenant_owes_minor = 0) AND refund_due_minor - tenant_owes_minor = receipt_total_minor + credit_total_minor - deduction_total_minor)`

### `security_deposit_settlement_receipts`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `settlement_id` | `VARCHAR` | No | — | PK (1); FK → `security_deposit_settlements`.`id` |
| `receipt_id` | `VARCHAR` | No | — | PK (2); FK → `security_deposit_receipts`.`id` |
| `created_at` | `VARCHAR` | No | — | — |

### `security_deposit_credits`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `settlement_id` | `VARCHAR` | No | — | FK → `security_deposit_settlements`.`id` |
| `kind` | `VARCHAR` | No | — | — |
| `amount_minor` | `INTEGER` | No | — | — |
| `description` | `VARCHAR` | No | — | — |
| `calculator_principal_minor` | `INTEGER` | Yes | — | — |
| `annual_rate_basis_points` | `INTEGER` | Yes | — | — |
| `starts_on` | `VARCHAR` | Yes | — | — |
| `ends_on` | `VARCHAR` | Yes | — | — |
| `day_count` | `INTEGER` | Yes | — | — |
| `calculated_amount_minor` | `INTEGER` | Yes | — | — |
| `override_reason` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `security_deposit_credits_settlement` (`settlement_id`)
- **Check constraints:** `kind IN ('interest', 'other')`; `typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999`; `length(trim(description)) BETWEEN 1 AND 500`; `(calculator_principal_minor IS NULL AND annual_rate_basis_points IS NULL AND starts_on IS NULL AND ends_on IS NULL AND day_count IS NULL AND calculated_amount_minor IS NULL) OR (calculator_principal_minor IS NOT NULL AND annual_rate_basis_points BETWEEN 1 AND 100000 AND starts_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND starts_on >= '1900-01-01' AND date(starts_on, '+0 days') = starts_on AND ends_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND ends_on >= '1900-01-01' AND date(ends_on, '+0 days') = ends_on AND ends_on > starts_on AND day_count BETWEEN 1 AND 36600 AND calculated_amount_minor >= 0)`; `override_reason IS NULL OR length(trim(override_reason)) BETWEEN 1 AND 1000`

### `security_deposit_deductions`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `settlement_id` | `VARCHAR` | No | — | FK → `security_deposit_settlements`.`id` |
| `category` | `VARCHAR` | No | — | — |
| `amount_minor` | `INTEGER` | No | — | — |
| `description` | `VARCHAR` | No | — | — |
| `rationale` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `security_deposit_deductions_settlement` (`settlement_id`)
- **Check constraints:** `category IN ('unpaid_rent', 'damage', 'cleaning', 'missing_property', 'contractual_fee', 'other')`; `typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999`; `length(trim(description)) BETWEEN 1 AND 500`; `length(trim(rationale)) BETWEEN 1 AND 2000`

### `security_deposit_deduction_sources`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `deduction_id` | `VARCHAR` | No | — | FK → `security_deposit_deductions`.`id` |
| `source_kind` | `VARCHAR` | No | — | — |
| `source_id` | `VARCHAR` | No | — | — |
| `source_summary` | `VARCHAR` | No | — | — |
| `outstanding_amount_minor` | `INTEGER` | Yes | — | — |
| `historical_confirmed` | `INTEGER` | No | — | — |
| `historical_reason` | `VARCHAR` | Yes | — | — |
| `duplicate_use_confirmed` | `INTEGER` | No | — | — |
| `apply_to_ledger` | `INTEGER` | No | — | — |
| `application_status` | `VARCHAR` | No | — | — |
| `applied_rent_adjustment_id` | `VARCHAR` | Yes | — | FK → [`rent_expectation_adjustments`](finance-rent-and-late-fees.md#rent_expectation_adjustments).`id` |
| `applied_late_fee_receipt_id` | `VARCHAR` | Yes | — | FK → [`late_fee_receipts`](finance-rent-and-late-fees.md#late_fee_receipts).`id` |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `security_deposit_deduction_sources_unique` (`deduction_id`, `source_kind`, `source_id`)
- **Check constraints:** `source_kind IN ('inspection_comparison', 'inspection_observation', 'rent_expectation', 'expense', 'late_fee_assessment')`; `length(trim(source_summary)) BETWEEN 1 AND 4000`; `outstanding_amount_minor IS NULL OR (typeof(outstanding_amount_minor) = 'integer' AND outstanding_amount_minor >= 0)`; `historical_confirmed IN (0, 1) AND duplicate_use_confirmed IN (0, 1) AND apply_to_ledger IN (0, 1)`; `application_status IN ('not_applicable', 'applied', 'reversed')`; `(historical_confirmed = 0 AND historical_reason IS NULL) OR (historical_confirmed = 1 AND historical_reason IS NOT NULL AND length(trim(historical_reason)) BETWEEN 1 AND 1000)`

### `security_deposit_refunds`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `account_id` | `VARCHAR` | No | — | FK → `security_deposit_accounts`.`id` |
| `authorized_by_settlement_id` | `VARCHAR` | No | — | FK → `security_deposit_settlements`.`id` |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `recipient_party_id` | `VARCHAR` | No | — | FK → [`parties`](portfolio-and-directory.md#parties).`id` |
| `recipient_name` | `VARCHAR` | No | — | — |
| `paid_on` | `VARCHAR` | No | — | — |
| `amount_minor` | `INTEGER` | No | — | — |
| `currency_code` | `VARCHAR` | No | — | — |
| `reference` | `VARCHAR` | Yes | — | — |
| `notes` | `VARCHAR` | Yes | — | — |
| `recipient_override_reason` | `VARCHAR` | Yes | — | — |
| `replaces_refund_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `security_deposit_refunds`.`id` |
| `voided_at` | `VARCHAR` | Yes | — | — |
| `void_reason` | `VARCHAR` | Yes | — | — |
| `delivery_status` | `VARCHAR` | No | — | — |
| `delivery_status_updated_on` | `VARCHAR` | Yes | — | — |
| `delivery_status_notes` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `security_deposit_refunds_account_paid` (`account_id`, `paid_on`, `id`); INDEX `security_deposit_refunds_lifecycle_paid` (`voided_at`, `paid_on`, `account_id`, `id`)
- **Check constraints:** `length(request_fingerprint) = 64`; `typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999`; `currency_code = 'USD'`; `paid_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND paid_on >= '1900-01-01' AND date(paid_on, '+0 days') = paid_on`; `length(trim(recipient_name)) BETWEEN 1 AND 200`; `reference IS NULL OR length(trim(reference)) BETWEEN 1 AND 200`; `notes IS NULL OR length(trim(notes)) BETWEEN 1 AND 4000`; `recipient_override_reason IS NULL OR length(trim(recipient_override_reason)) BETWEEN 1 AND 1000`; `replaces_refund_id IS NULL OR replaces_refund_id != id`; `(voided_at IS NULL AND void_reason IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000)`; `delivery_status IN ('issued', 'cleared', 'returned_unclaimed', 'escheated')`; `delivery_status_updated_on IS NULL OR (delivery_status_updated_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND delivery_status_updated_on >= '1900-01-01' AND date(delivery_status_updated_on, '+0 days') = delivery_status_updated_on)`; `delivery_status_notes IS NULL OR length(trim(delivery_status_notes)) BETWEEN 1 AND 1000`
- **Triggers:** `epm_closed_security_deposit_refunds`

### `security_deposit_transfers`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `from_account_id` | `VARCHAR` | No | — | FK → `security_deposit_accounts`.`id` |
| `to_account_id` | `VARCHAR` | No | — | FK → `security_deposit_accounts`.`id` |
| `from_lease_id` | `VARCHAR` | No | — | FK → [`leases`](leases-and-inspections.md#leases).`id` |
| `to_lease_id` | `VARCHAR` | No | — | FK → [`leases`](leases-and-inspections.md#leases).`id` |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `amount_minor` | `INTEGER` | No | — | — |
| `currency_code` | `VARCHAR` | No | — | — |
| `transferred_on` | `VARCHAR` | No | — | — |
| `notes` | `VARCHAR` | Yes | — | — |
| `voided_at` | `VARCHAR` | Yes | — | — |
| `void_reason` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `security_deposit_transfers_from` (`from_account_id`, `transferred_on`); INDEX `security_deposit_transfers_to` (`to_account_id`, `transferred_on`)
- **Check constraints:** `from_account_id != to_account_id`; `from_lease_id != to_lease_id`; `typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999`; `currency_code = 'USD'`; `transferred_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND transferred_on >= '1900-01-01' AND date(transferred_on, '+0 days') = transferred_on`; `notes IS NULL OR length(trim(notes)) BETWEEN 1 AND 1000`; `(voided_at IS NULL AND void_reason IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000)`
- **Triggers:** `epm_closed_security_deposit_transfers`

### `expense_categories`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `display_name` | `VARCHAR` | No | — | — |
| `normalized_name` | `VARCHAR` | No | — | — |
| `description` | `VARCHAR` | Yes | — | — |
| `display_order` | `INTEGER` | No | — | — |
| `archived_at` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `revision` | `INTEGER` | No | `1` | — |

- **Indexes & uniqueness:** INDEX `expense_categories_active_order` (`archived_at`, `display_order`, `display_name`); UNIQUE INDEX `expense_categories_one_active_name` (`normalized_name`) `WHERE archived_at IS NULL`
- **Check constraints:** `length(trim(display_name)) BETWEEN 1 AND 100`; `typeof(revision) = 'integer' AND revision >= 1`; `length(trim(normalized_name)) BETWEEN 1 AND 100`; `description IS NULL OR length(trim(description)) BETWEEN 1 AND 1000`; `typeof(display_order) = 'integer' AND display_order BETWEEN 0 AND 10000`

### `expense_category_command_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `category_id` | `VARCHAR` | No | — | FK → `expense_categories`.`id` |
| `action` | `VARCHAR` | No | — | — |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_json` | `VARCHAR` | No | — | — |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `expected_revision` | `INTEGER` | No | — | — |
| `resulting_revision` | `INTEGER` | No | — | — |
| `result_json` | `VARCHAR` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `expense_category_command_operations_category` (`category_id`, `created_at`)
- **Check constraints:** `action IN ('create','patch','archive','restore')`; `typeof(expected_revision) = 'integer' AND expected_revision >= 0`; `typeof(resulting_revision) = 'integer' AND resulting_revision >= 1 AND resulting_revision IN (expected_revision, expected_revision + 1)`; `(action = 'create' AND expected_revision = 0 AND resulting_revision = 1) OR (action = 'patch' AND expected_revision >= 1) OR (action IN ('archive','restore') AND expected_revision >= 1 AND resulting_revision = expected_revision + 1)`; `length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`; `json_valid(request_json) AND json_valid(result_json)`; `json_type(request_json) = 'object' AND json_type(result_json) = 'object'`; `length(id) = 36 AND substr(id, 9, 1) = '-' AND substr(id, 14, 1) = '-' AND substr(id, 19, 1) = '-' AND substr(id, 24, 1) = '-' AND length(replace(id, '-', '')) = 32 AND replace(id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(category_id) = 36 AND substr(category_id, 9, 1) = '-' AND substr(category_id, 14, 1) = '-' AND substr(category_id, 19, 1) = '-' AND substr(category_id, 24, 1) = '-' AND length(replace(category_id, '-', '')) = 32 AND replace(category_id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(idempotency_key) = 36 AND substr(idempotency_key, 9, 1) = '-' AND substr(idempotency_key, 14, 1) = '-' AND substr(idempotency_key, 19, 1) = '-' AND substr(idempotency_key, 24, 1) = '-' AND length(replace(idempotency_key, '-', '')) = 32 AND replace(idempotency_key, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(correlation_id) = 36 AND substr(correlation_id, 9, 1) = '-' AND substr(correlation_id, 14, 1) = '-' AND substr(correlation_id, 19, 1) = '-' AND substr(correlation_id, 24, 1) = '-' AND length(replace(correlation_id, '-', '')) = 32 AND replace(correlation_id, '-', '') NOT GLOB '*[^0-9a-f]*'`
- **Triggers:** `epm_closed_expense_category_command_operations`, `expense_category_command_operations_no_delete`, `expense_category_command_operations_no_replace`, `expense_category_command_operations_no_update`

### `expenses`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `property_id` | `VARCHAR` | No | — | FK → [`properties`](portfolio-and-directory.md#properties).`id` |
| `space_id` | `VARCHAR` | Yes | — | FK → [`spaces`](portfolio-and-directory.md#spaces).`id` |
| `category_id` | `VARCHAR` | No | — | FK → `expense_categories`.`id` |
| `provider_party_id` | `VARCHAR` | Yes | — | FK → [`provider_profiles`](portfolio-and-directory.md#provider_profiles).`party_id` |
| `payee_name` | `VARCHAR` | No | — | — |
| `paid_by_kind` | `VARCHAR` | No | — | — |
| `paid_by_party_id` | `VARCHAR` | Yes | — | FK → [`parties`](portfolio-and-directory.md#parties).`id` |
| `paid_on` | `VARCHAR` | No | — | — |
| `amount_minor` | `INTEGER` | No | — | — |
| `currency_code` | `VARCHAR` | No | — | — |
| `description` | `VARCHAR` | No | — | — |
| `reference` | `VARCHAR` | Yes | — | — |
| `notes` | `VARCHAR` | Yes | — | — |
| `replaces_expense_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `expenses`.`id` |
| `voided_at` | `VARCHAR` | Yes | — | — |
| `void_reason` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `expenses_provider_paid` (`provider_party_id`, `paid_on`, `id`); INDEX `expenses_category_paid` (`category_id`, `paid_on`, `id`); INDEX `expenses_lifecycle_paid` (`voided_at`, `paid_on`, `id`); INDEX `expenses_payer_paid` (`paid_by_party_id`, `paid_on`, `id`); INDEX `expenses_property_paid` (`property_id`, `paid_on`, `id`); INDEX `expenses_duplicate_lookup` (`property_id`, `paid_on`, `amount_minor`, `currency_code`, `payee_name`); INDEX `expenses_space_paid` (`space_id`, `paid_on`, `id`)
- **Check constraints:** `typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999`; `length(request_fingerprint) = 64`; `currency_code = 'USD'`; `paid_by_kind IN ('local_operator', 'party')`; `(paid_by_kind = 'local_operator' AND paid_by_party_id IS NULL) OR (paid_by_kind = 'party' AND paid_by_party_id IS NOT NULL)`; `length(trim(payee_name)) BETWEEN 1 AND 200`; `length(trim(description)) BETWEEN 1 AND 500`; `reference IS NULL OR length(trim(reference)) BETWEEN 1 AND 200`; `notes IS NULL OR length(trim(notes)) BETWEEN 1 AND 4000`; `replaces_expense_id IS NULL OR replaces_expense_id != id`; `(voided_at IS NULL AND void_reason IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000)`
- **Triggers:** `epm_closed_expenses`

### `expense_refunds`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `expense_id` | `VARCHAR` | No | — | FK → `expenses`.`id` |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `received_on` | `VARCHAR` | No | — | — |
| `amount_minor` | `INTEGER` | No | — | — |
| `currency_code` | `VARCHAR` | No | — | — |
| `notes` | `VARCHAR` | Yes | — | — |
| `replaces_refund_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `expense_refunds`.`id` |
| `voided_at` | `VARCHAR` | Yes | — | — |
| `void_reason` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `expense_refunds_lifecycle` (`voided_at`, `received_on`, `id`); INDEX `expense_refunds_expense_received` (`expense_id`, `received_on`, `id`)
- **Check constraints:** `typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999`; `currency_code = 'USD'`; `notes IS NULL OR length(trim(notes)) BETWEEN 1 AND 4000`; `replaces_refund_id IS NULL OR replaces_refund_id != id`; `(voided_at IS NULL AND void_reason IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000)`
- **Triggers:** `epm_closed_expense_refunds`

### `finance_command_revisions`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `scope_kind` | `VARCHAR` | No | — | PK (1) |
| `scope_id` | `VARCHAR` | No | — | PK (2) |
| `lease_id` | `VARCHAR` | Yes | — | UNIQUE; FK → [`leases`](leases-and-inspections.md#leases).`id` |
| `expense_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `expenses`.`id` |
| `deposit_account_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `security_deposit_accounts`.`id` |
| `revision` | `INTEGER` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |

- **Check constraints:** `typeof(revision) = 'integer' AND revision >= 0`; `length(scope_id) = 36 AND substr(scope_id, 9, 1) = '-' AND substr(scope_id, 14, 1) = '-' AND substr(scope_id, 19, 1) = '-' AND substr(scope_id, 24, 1) = '-' AND length(replace(scope_id, '-', '')) = 32 AND replace(scope_id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `(scope_kind = 'rent_ledger' AND lease_id IS NOT NULL AND scope_id = lease_id AND expense_id IS NULL AND deposit_account_id IS NULL) OR (scope_kind = 'expense' AND expense_id IS NOT NULL AND scope_id = expense_id AND lease_id IS NULL AND deposit_account_id IS NULL) OR (scope_kind = 'deposit_account' AND deposit_account_id IS NOT NULL AND scope_id = deposit_account_id AND lease_id IS NULL AND expense_id IS NULL)`

### `finance_command_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `sequence` | `INTEGER` | No | — | PK |
| `id` | `VARCHAR` | No | — | UNIQUE |
| `scope_kind` | `VARCHAR` | No | — | — |
| `scope_id` | `VARCHAR` | No | — | — |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `action` | `VARCHAR` | No | — | — |
| `target_id` | `VARCHAR` | No | — | — |
| `expected_revision` | `INTEGER` | No | — | — |
| `result_revision` | `INTEGER` | No | — | — |
| `effective` | `INTEGER` | No | — | — |
| `request_json` | `VARCHAR` | No | — | — |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `response_json` | `VARCHAR` | No | — | — |
| `response_fingerprint` | `VARCHAR` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Composite FKs:** (`scope_kind`, `scope_id`) → `finance_command_revisions`(`scope_kind`, `scope_id`)
- **Indexes & uniqueness:** UNIQUE INDEX `finance_commands_scope_revision` (`scope_kind`, `scope_id`, `result_revision`) `WHERE effective = 1`; UNIQUE (`scope_kind`, `scope_id`, `correlation_id`)
- **Check constraints:** `typeof(expected_revision) = 'integer' AND expected_revision >= 0`; `typeof(effective) = 'integer' AND effective IN (0, 1)`; `typeof(result_revision) = 'integer' AND result_revision = expected_revision + effective`; `length(id) = 36 AND substr(id, 9, 1) = '-' AND substr(id, 14, 1) = '-' AND substr(id, 19, 1) = '-' AND substr(id, 24, 1) = '-' AND length(replace(id, '-', '')) = 32 AND replace(id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(scope_id) = 36 AND substr(scope_id, 9, 1) = '-' AND substr(scope_id, 14, 1) = '-' AND substr(scope_id, 19, 1) = '-' AND substr(scope_id, 24, 1) = '-' AND length(replace(scope_id, '-', '')) = 32 AND replace(scope_id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(target_id) = 36 AND substr(target_id, 9, 1) = '-' AND substr(target_id, 14, 1) = '-' AND substr(target_id, 19, 1) = '-' AND substr(target_id, 24, 1) = '-' AND length(replace(target_id, '-', '')) = 32 AND replace(target_id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(idempotency_key) = 36 AND substr(idempotency_key, 9, 1) = '-' AND substr(idempotency_key, 14, 1) = '-' AND substr(idempotency_key, 19, 1) = '-' AND substr(idempotency_key, 24, 1) = '-' AND length(replace(idempotency_key, '-', '')) = 32 AND replace(idempotency_key, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(correlation_id) = 36 AND substr(correlation_id, 9, 1) = '-' AND substr(correlation_id, 14, 1) = '-' AND substr(correlation_id, 19, 1) = '-' AND substr(correlation_id, 24, 1) = '-' AND length(replace(correlation_id, '-', '')) = 32 AND replace(correlation_id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`; `length(response_fingerprint) = 64 AND response_fingerprint NOT GLOB '*[^0-9a-f]*'`
- **Triggers:** `epm_closed_finance_command_operations`, `finance_command_operations_no_delete`, `finance_command_operations_no_replace`, `finance_command_operations_no_update`
