# Operator business database — Finance — rent, prepaid checks, owner accounting and late fees

[Operator business index](../operator-business.md) · [Database schema master](../overview.md) · [Schema resource ownership](../schema-resources.md)

Part of the Operator business SQLite schema dictionary ([`0001_initial_schema.py`](../../../application/database/sqlite-migrations/versions/0001_initial_schema.py), 16 tables in this domain). Owning guides: [Finance](../../modules/finance.md) · [Owner accounting](../../modules/owner-accounting.md) · [Late fees](../../modules/late-fees.md).

In this guide: [Entity-relationship diagram](#entity-relationship-diagram) · [`rent_expectations`](#rent_expectations) · [`rent_coverage_extensions`](#rent_coverage_extensions) · [`rent_expectation_adjustments`](#rent_expectation_adjustments) · [`rent_expectation_timeliness_reviews`](#rent_expectation_timeliness_reviews) · [`rent_receipts`](#rent_receipts) · [`rent_receipt_allocations`](#rent_receipt_allocations) · [`prepaid_checks`](#prepaid_checks) · [`prepaid_check_operations`](#prepaid_check_operations) · [`owner_rent_reports`](#owner_rent_reports) · [`owner_rent_report_operations`](#owner_rent_report_operations) · [`late_fee_policy_versions`](#late_fee_policy_versions) · [`late_fee_assessments`](#late_fee_assessments) · [`late_fee_receipts`](#late_fee_receipts) · [`late_fee_receipt_allocations`](#late_fee_receipt_allocations) · [`late_fee_waivers`](#late_fee_waivers) · [`late_fee_lease_waivers`](#late_fee_lease_waivers)

## Rent workflow real-world gaps (`FIN-011`)

- `lease_term_recurring_charges` (documented in [Leases and inspections](leases-and-inspections.md#lease_term_recurring_charges), FK → `lease_term_versions.id`, indexed on `(lease_term_id, sort_order, id)`) stores recurring monthly/weekly add-on charges (`charge_kind` in `'pet_rent'`, `'parking'`, `'storage'`, `'utility'`, `'other'`; positive integer `amount_minor`; `prorate` in `0, 1`; non-negative `sort_order`). Snapshotted onto `rent_expectations.recurring_charges_minor` and `charge_breakdown_json` at schedule creation.
- `rent_expectation_adjustments` (owned by `finance`, FK → `leases.id` & `rent_expectations.id`, indexed on `(expectation_id, effective_on, created_at, id)` and `(lease_id, effective_on)`) stores append-only, voidable credits and one-off charges (`adjustment_kind` in `'credit'`, `'charge'`; `category` in `'concession'`, `'repair_credit'`, `'habitability_credit'`, `'utility_pass_through'`, `'nsf_fee'`, `'deposit_applied'`, `'other'`; positive integer `amount_minor`).
- `rent_receipts` includes `reversal_kind` (`'operator_void' | 'nsf_returned'`, null iff `voided_at` is null) and `returned_on` (required when `reversal_kind = 'nsf_returned'` and `>= received_on`).
- `rent_receipt_allocations` includes `applied_on` (ISO date) to record when unapplied tenant overpayment credit is allocated to a rent period.
- `rent_expectations` retains the applied proration method, billing occurrence, `recurring_charges_minor`, and `charge_breakdown_json`; `rent_coverage_extensions` holds covered dates tied to a source expectation, with a unique start per expectation and support for one-day coverage.
- Workflow and contract details: [Finance module guide](../../modules/finance.md#rent-adjustments-recurring-add-ons-rolling-generation-unapplied-credit-and-nsf-fin-011).

## Entity-relationship diagram

```mermaid
erDiagram
    LEASE_TERM_VERSIONS ||--o{ RENT_EXPECTATIONS : lease_term_id
    LEASES ||--o{ RENT_EXPECTATIONS : lease_id
    RENT_EXPECTATIONS ||--o{ RENT_COVERAGE_EXTENSIONS : expectation_id
    RENT_EXPECTATIONS ||--o{ RENT_EXPECTATION_ADJUSTMENTS : expectation_id
    LEASES ||--o{ RENT_EXPECTATION_ADJUSTMENTS : lease_id
    RENT_EXPECTATIONS ||--o{ RENT_EXPECTATION_TIMELINESS_REVIEWS : expectation_id
    RENT_RECEIPTS o|--o| RENT_RECEIPTS : replaces_receipt_id
    PARTIES o|--o{ RENT_RECEIPTS : received_by_party_id
    LEASES ||--o{ RENT_RECEIPTS : lease_id
    RENT_EXPECTATIONS ||--o{ RENT_RECEIPT_ALLOCATIONS : expectation_id
    RENT_RECEIPTS ||--o{ RENT_RECEIPT_ALLOCATIONS : receipt_id
    TASKS o|--o| PREPAID_CHECKS : reminder_task_id
    PREPAID_CHECKS o|--o| PREPAID_CHECKS : replaced_by_prepaid_check_id
    PREPAID_CHECKS o|--o| PREPAID_CHECKS : replaces_prepaid_check_id
    RENT_RECEIPTS o|--o| PREPAID_CHECKS : receipt_id
    PARTIES ||--o{ PREPAID_CHECKS : payer_party_id
    LEASES ||--o{ PREPAID_CHECKS : lease_id
    RENT_EXPECTATIONS ||--o{ PREPAID_CHECKS : expectation_id
    PREPAID_CHECKS ||--o{ PREPAID_CHECK_OPERATIONS : result_prepaid_check_id
    PREPAID_CHECKS ||--o{ PREPAID_CHECK_OPERATIONS : target_prepaid_check_id
    OWNER_RENT_REPORTS o|--o| OWNER_RENT_REPORTS : replaces_report_id
    RENT_RECEIPTS o|--o| OWNER_RENT_REPORTS : verified_receipt_id
    PARTIES ||--o{ OWNER_RENT_REPORTS : owner_party_id
    SPACES ||--o{ OWNER_RENT_REPORTS : space_id
    PROPERTIES ||--o{ OWNER_RENT_REPORTS : property_id
    LEASES ||--o{ OWNER_RENT_REPORTS : lease_id
    RENT_RECEIPTS o|--o{ OWNER_RENT_REPORT_OPERATIONS : result_receipt_id
    OWNER_RENT_REPORTS ||--o{ OWNER_RENT_REPORT_OPERATIONS : report_id
    LATE_FEE_POLICY_VERSIONS o|--o| LATE_FEE_POLICY_VERSIONS : supersedes_policy_version_id
    LEASE_TERM_VERSIONS o|--o{ LATE_FEE_POLICY_VERSIONS : lease_term_id
    LEASES ||--o{ LATE_FEE_POLICY_VERSIONS : lease_id
    LATE_FEE_ASSESSMENTS o|--o| LATE_FEE_ASSESSMENTS : replaces_assessment_id
    LATE_FEE_POLICY_VERSIONS ||--o{ LATE_FEE_ASSESSMENTS : policy_version_id
    RENT_EXPECTATIONS ||--o{ LATE_FEE_ASSESSMENTS : rent_expectation_id
    LEASES ||--o{ LATE_FEE_ASSESSMENTS : lease_id
    LATE_FEE_RECEIPTS o|--o| LATE_FEE_RECEIPTS : replaces_receipt_id
    PARTIES o|--o{ LATE_FEE_RECEIPTS : received_by_party_id
    LEASES ||--o{ LATE_FEE_RECEIPTS : lease_id
    LATE_FEE_ASSESSMENTS ||--o{ LATE_FEE_RECEIPT_ALLOCATIONS : assessment_id
    LATE_FEE_RECEIPTS ||--o{ LATE_FEE_RECEIPT_ALLOCATIONS : receipt_id
    LEASES ||--o{ LATE_FEE_WAIVERS : lease_id
    LATE_FEE_ASSESSMENTS ||--o{ LATE_FEE_WAIVERS : assessment_id
    LEASES ||--o{ LATE_FEE_LEASE_WAIVERS : lease_id
```

## Tables

### `rent_expectations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_id` | `VARCHAR` | No | — | FK → [`leases`](leases-and-inspections.md#leases).`id` |
| `lease_term_id` | `VARCHAR` | No | — | FK → [`lease_term_versions`](leases-and-inspections.md#lease_term_versions).`id` |
| `period_starts_on` | `VARCHAR` | No | — | — |
| `period_ends_on` | `VARCHAR` | No | — | — |
| `due_on` | `VARCHAR` | No | — | — |
| `expected_amount_minor` | `INTEGER` | No | — | — |
| `currency_code` | `VARCHAR` | No | — | — |
| `payment_frequency` | `VARCHAR` | No | — | — |
| `schedule_anchor_on` | `VARCHAR` | No | — | — |
| `is_prorated` | `INTEGER` | No | — | — |
| `proration_numerator_days` | `INTEGER` | Yes | — | — |
| `proration_denominator_days` | `INTEGER` | Yes | — | — |
| `responsibility_boundary_on` | `VARCHAR` | Yes | — | — |
| `responsibility_override_reason` | `VARCHAR` | Yes | — | — |
| `voided_at` | `VARCHAR` | Yes | — | — |
| `void_reason` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `proration_method` | `VARCHAR` | No | `'actual_days'` | — |
| `occurrence_starts_on` | `VARCHAR` | Yes | — | — |
| `occurrence_ends_on` | `VARCHAR` | Yes | — | — |
| `recurring_charges_minor` | `INTEGER` | No | `'0'` | — |
| `charge_breakdown_json` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `rent_expectations_term_due` (`lease_term_id`, `due_on`); INDEX `rent_expectations_lease_due` (`lease_id`, `due_on`)
- **Check constraints:** `proration_method IN ('actual_days', 'thirty_day_month', 'none')`; `proration_method != 'thirty_day_month' OR payment_frequency = 'monthly'`; `(occurrence_starts_on IS NULL AND occurrence_ends_on IS NULL) OR (occurrence_starts_on IS NOT NULL AND occurrence_ends_on IS NOT NULL AND occurrence_starts_on <= period_starts_on AND occurrence_ends_on >= period_ends_on)`; `typeof(recurring_charges_minor) = 'integer' AND recurring_charges_minor >= 0`; `typeof(expected_amount_minor) = 'integer' AND expected_amount_minor > 0`; `currency_code = 'USD'`; `payment_frequency IN ('monthly', 'weekly')`; `period_ends_on > period_starts_on AND due_on >= period_starts_on AND due_on <= period_ends_on`; `is_prorated IN (0, 1)`; `(is_prorated = 0 AND proration_numerator_days IS NULL AND proration_denominator_days IS NULL) OR (is_prorated = 1 AND proration_numerator_days IS NOT NULL AND proration_denominator_days IS NOT NULL AND typeof(proration_numerator_days) = 'integer' AND typeof(proration_denominator_days) = 'integer' AND proration_numerator_days > 0 AND (proration_denominator_days > proration_numerator_days OR (proration_method = 'thirty_day_month' AND proration_denominator_days = 30 AND proration_numerator_days = 30)))`; `(voided_at IS NULL AND void_reason IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) > 0)`

### `rent_coverage_extensions`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `expectation_id` | `VARCHAR` | No | — | FK → `rent_expectations`.`id` |
| `period_starts_on` | `VARCHAR` | No | — | — |
| `period_ends_on` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `rent_coverage_extension_start` (`expectation_id`, `period_starts_on`)
- **Check constraints:** `period_ends_on >= period_starts_on`

### `rent_expectation_adjustments`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_id` | `VARCHAR` | No | — | FK → [`leases`](leases-and-inspections.md#leases).`id` |
| `expectation_id` | `VARCHAR` | No | — | FK → `rent_expectations`.`id` |
| `adjustment_kind` | `VARCHAR` | No | — | — |
| `category` | `VARCHAR` | No | — | — |
| `amount_minor` | `INTEGER` | No | — | — |
| `effective_on` | `VARCHAR` | No | — | — |
| `reason` | `VARCHAR` | No | — | — |
| `notes` | `VARCHAR` | Yes | — | — |
| `voided_at` | `VARCHAR` | Yes | — | — |
| `void_reason` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `rent_expectation_adjustments_lease` (`lease_id`, `effective_on`); INDEX `rent_expectation_adjustments_expectation` (`expectation_id`, `effective_on`, `created_at`, `id`)
- **Check constraints:** `adjustment_kind IN ('credit', 'charge')`; `category IN ('concession', 'repair_credit', 'habitability_credit', 'utility_pass_through', 'nsf_fee', 'deposit_applied', 'other')`; `typeof(amount_minor) = 'integer' AND amount_minor > 0`; `length(trim(reason)) BETWEEN 1 AND 500`; `notes IS NULL OR length(trim(notes)) BETWEEN 1 AND 2000`; `(voided_at IS NULL AND void_reason IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) > 0)`

### `rent_expectation_timeliness_reviews`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `expectation_id` | `VARCHAR` | No | — | FK → `rent_expectations`.`id` |
| `decision` | `VARCHAR` | No | — | — |
| `reason` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `rent_expectation_reviews_order` (`expectation_id`, `created_at`, `id`)
- **Check constraints:** `decision IN ('mark_missed', 'clear_missed')`; `length(trim(reason)) > 0`

### `rent_receipts`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_id` | `VARCHAR` | No | — | FK → [`leases`](leases-and-inspections.md#leases).`id` |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `payment_batch_id` | `VARCHAR` | Yes | — | — |
| `received_on` | `VARCHAR` | No | — | — |
| `amount_minor` | `INTEGER` | No | — | — |
| `currency_code` | `VARCHAR` | No | — | — |
| `payment_method_kind` | `VARCHAR` | No | — | — |
| `payment_method_label` | `VARCHAR` | Yes | — | — |
| `masked_reference` | `VARCHAR` | Yes | — | — |
| `other_payment_method_note` | `VARCHAR` | Yes | — | — |
| `received_by_party_id` | `VARCHAR` | Yes | — | FK → [`parties`](portfolio-and-directory.md#parties).`id` |
| `replaces_receipt_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `rent_receipts`.`id` |
| `notes` | `VARCHAR` | Yes | — | — |
| `voided_at` | `VARCHAR` | Yes | — | — |
| `void_reason` | `VARCHAR` | Yes | — | — |
| `reversal_kind` | `VARCHAR` | Yes | — | — |
| `returned_on` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `rent_receipts_lease_received` (`lease_id`, `received_on`); INDEX `rent_receipts_lifecycle_received` (`voided_at`, `received_on`, `lease_id`, `id`)
- **Check constraints:** `typeof(amount_minor) = 'integer' AND amount_minor > 0`; `currency_code = 'USD'`; `payment_method_kind IN ('automatic_bank_payment', 'bank_transfer', 'check', 'cash', 'online_payment', 'other')`; `payment_method_label IS NULL OR length(trim(payment_method_label)) BETWEEN 1 AND 100`; `masked_reference IS NULL OR length(trim(masked_reference)) BETWEEN 1 AND 80`; `(payment_method_kind = 'other' AND other_payment_method_note IS NOT NULL AND length(trim(other_payment_method_note)) BETWEEN 1 AND 200) OR (payment_method_kind != 'other' AND other_payment_method_note IS NULL)`; `(voided_at IS NULL AND void_reason IS NULL AND reversal_kind IS NULL AND returned_on IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) > 0 AND (reversal_kind IS NULL OR reversal_kind IN ('operator_void', 'nsf_returned')) AND (reversal_kind != 'nsf_returned' OR (returned_on IS NOT NULL AND returned_on >= received_on)))`; `payment_batch_id IS NULL OR (length(payment_batch_id) = 36 AND substr(payment_batch_id, 9, 1) = '-' AND substr(payment_batch_id, 14, 1) = '-' AND substr(payment_batch_id, 19, 1) = '-' AND substr(payment_batch_id, 24, 1) = '-' AND length(replace(payment_batch_id, '-', '')) = 32 AND replace(payment_batch_id, '-', '') NOT GLOB '*[^0-9a-f]*')`
- **Triggers:** `epm_closed_rent_receipts`

### `rent_receipt_allocations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `receipt_id` | `VARCHAR` | No | — | FK → `rent_receipts`.`id` |
| `expectation_id` | `VARCHAR` | No | — | FK → `rent_expectations`.`id` |
| `amount_minor` | `INTEGER` | No | — | — |
| `applied_on` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `rent_receipt_allocations_one_receipt_expectation` (`receipt_id`, `expectation_id`); INDEX `rent_receipt_allocations_expectation` (`expectation_id`)
- **Check constraints:** `typeof(amount_minor) = 'integer' AND amount_minor > 0`

### `prepaid_checks`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `expectation_id` | `VARCHAR` | No | — | FK → `rent_expectations`.`id` |
| `lease_id` | `VARCHAR` | No | — | FK → [`leases`](leases-and-inspections.md#leases).`id` |
| `payer_party_id` | `VARCHAR` | No | — | FK → [`parties`](portfolio-and-directory.md#parties).`id` |
| `received_on` | `VARCHAR` | No | — | — |
| `check_dated_on` | `VARCHAR` | No | — | — |
| `amount_minor` | `INTEGER` | No | — | — |
| `currency_code` | `VARCHAR` | No | — | — |
| `masked_reference` | `VARCHAR` | Yes | — | — |
| `status` | `VARCHAR` | No | — | — |
| `receipt_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `rent_receipts`.`id` |
| `deposited_on` | `VARCHAR` | Yes | — | — |
| `returned_on` | `VARCHAR` | Yes | — | — |
| `returned_reason` | `VARCHAR` | Yes | — | — |
| `voided_at` | `VARCHAR` | Yes | — | — |
| `void_reason` | `VARCHAR` | Yes | — | — |
| `replaces_prepaid_check_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `prepaid_checks`.`id` |
| `replaced_by_prepaid_check_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `prepaid_checks`.`id` |
| `replacement_reason` | `VARCHAR` | Yes | — | — |
| `reminder_task_id` | `VARCHAR` | Yes | — | UNIQUE; FK → [`tasks`](operations-and-communications.md#tasks).`id` |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `prepaid_checks_lease_state_date` (`lease_id`, `status`, `check_dated_on`); UNIQUE INDEX `prepaid_checks_one_scheduled_expectation` (`expectation_id`) `WHERE status = 'scheduled'`; INDEX `prepaid_checks_expectation` (`expectation_id`, `created_at`)
- **Check constraints:** `typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999`; `currency_code = 'USD'`; `received_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND received_on >= '1900-01-01' AND date(received_on, '+0 days') = received_on`; `check_dated_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND check_dated_on >= '1900-01-01' AND date(check_dated_on, '+0 days') = check_dated_on`; `deposited_on IS NULL OR (deposited_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND deposited_on >= '1900-01-01' AND date(deposited_on, '+0 days') = deposited_on)`; `returned_on IS NULL OR (returned_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND returned_on >= '1900-01-01' AND date(returned_on, '+0 days') = returned_on)`; `check_dated_on > received_on`; `masked_reference IS NULL OR length(trim(masked_reference)) BETWEEN 1 AND 80`; `status IN ('scheduled', 'deposited', 'returned', 'voided', 'replaced')`; `(status = 'scheduled' AND receipt_id IS NULL AND deposited_on IS NULL AND returned_on IS NULL AND returned_reason IS NULL AND voided_at IS NULL AND void_reason IS NULL AND replaced_by_prepaid_check_id IS NULL AND replacement_reason IS NULL) OR (status = 'deposited' AND receipt_id IS NOT NULL AND deposited_on IS NOT NULL AND deposited_on >= check_dated_on AND returned_on IS NULL AND returned_reason IS NULL AND voided_at IS NULL AND void_reason IS NULL AND replaced_by_prepaid_check_id IS NULL AND replacement_reason IS NULL) OR (status = 'returned' AND receipt_id IS NOT NULL AND deposited_on IS NOT NULL AND deposited_on >= check_dated_on AND returned_on IS NOT NULL AND returned_on >= deposited_on AND returned_reason IS NOT NULL AND length(trim(returned_reason)) BETWEEN 1 AND 1000 AND voided_at IS NULL AND void_reason IS NULL AND replaced_by_prepaid_check_id IS NULL AND replacement_reason IS NULL) OR (status = 'voided' AND receipt_id IS NULL AND deposited_on IS NULL AND returned_on IS NULL AND returned_reason IS NULL AND voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000 AND replaced_by_prepaid_check_id IS NULL AND replacement_reason IS NULL) OR (status = 'replaced' AND replaced_by_prepaid_check_id IS NOT NULL AND replacement_reason IS NOT NULL AND length(trim(replacement_reason)) BETWEEN 1 AND 1000 AND ((receipt_id IS NOT NULL AND deposited_on IS NOT NULL AND deposited_on >= check_dated_on AND returned_on IS NOT NULL AND returned_on >= deposited_on AND returned_reason IS NOT NULL AND voided_at IS NULL AND void_reason IS NULL) OR (receipt_id IS NULL AND deposited_on IS NULL AND returned_on IS NULL AND returned_reason IS NULL AND voided_at IS NOT NULL AND void_reason IS NOT NULL)))`

### `prepaid_check_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `target_prepaid_check_id` | `VARCHAR` | No | — | FK → `prepaid_checks`.`id` |
| `result_prepaid_check_id` | `VARCHAR` | No | — | FK → `prepaid_checks`.`id` |
| `action` | `VARCHAR` | No | — | — |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `prepaid_check_operations_target` (`target_prepaid_check_id`, `created_at`); UNIQUE (`target_prepaid_check_id`, `action`)
- **Check constraints:** `action IN ('create', 'deposit', 'return', 'void', 'replace')`; `length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0123456789abcdef]*'`
- **Triggers:** `epm_closed_prepaid_check_operations`

### `owner_rent_reports`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_id` | `VARCHAR` | No | — | FK → [`leases`](leases-and-inspections.md#leases).`id` |
| `property_id` | `VARCHAR` | No | — | FK → [`properties`](portfolio-and-directory.md#properties).`id` |
| `space_id` | `VARCHAR` | No | — | FK → [`spaces`](portfolio-and-directory.md#spaces).`id` |
| `property_timezone_snapshot` | `VARCHAR` | No | — | — |
| `owner_party_id` | `VARCHAR` | No | — | FK → [`parties`](portfolio-and-directory.md#parties).`id` |
| `owner_display_name_snapshot` | `VARCHAR` | No | — | — |
| `received_on` | `VARCHAR` | No | — | — |
| `amount_minor` | `INTEGER` | No | — | — |
| `currency_code` | `VARCHAR` | No | — | — |
| `payment_method_kind` | `VARCHAR` | No | — | — |
| `payment_method_label` | `VARCHAR` | Yes | — | — |
| `masked_reference` | `VARCHAR` | Yes | — | — |
| `other_payment_method_note` | `VARCHAR` | Yes | — | — |
| `reported_at_utc` | `VARCHAR` | No | — | — |
| `source_note` | `VARCHAR` | Yes | — | — |
| `status` | `VARCHAR` | No | — | — |
| `verified_receipt_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `rent_receipts`.`id` |
| `reviewed_at` | `VARCHAR` | Yes | — | — |
| `review_note` | `VARCHAR` | Yes | — | — |
| `replaces_report_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `owner_rent_reports`.`id` |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `report_revision` | `INTEGER` | No | — | — |

- **Indexes & uniqueness:** INDEX `owner_rent_reports_owner_received` (`owner_party_id`, `received_on`, `id`); INDEX `owner_rent_reports_lease_received` (`lease_id`, `received_on`, `id`); INDEX `owner_rent_reports_status_received` (`status`, `received_on`, `id`)
- **Check constraints:** `typeof(report_revision) = 'integer' AND report_revision >= 1`; `currency_code = 'USD'`; `typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999`; `length(id)=36 AND substr(id,9,1)='-' AND substr(id,14,1)='-' AND substr(id,19,1)='-' AND substr(id,24,1)='-' AND replace(lower(id),'-','') NOT GLOB '*[^0-9a-f]*'`; `length(lease_id)=36 AND length(property_id)=36 AND length(space_id)=36 AND length(owner_party_id)=36 AND substr(lease_id,9,1)='-' AND substr(property_id,9,1)='-' AND substr(space_id,9,1)='-' AND substr(owner_party_id,9,1)='-' AND replace(lower(lease_id),'-','') NOT GLOB '*[^0-9a-f]*' AND replace(lower(property_id),'-','') NOT GLOB '*[^0-9a-f]*' AND replace(lower(space_id),'-','') NOT GLOB '*[^0-9a-f]*' AND replace(lower(owner_party_id),'-','') NOT GLOB '*[^0-9a-f]*'`; `received_on = date(received_on) AND length(received_on)=10`; `length(property_timezone_snapshot) BETWEEN 1 AND 128`; `length(reported_at_utc) BETWEEN 20 AND 40 AND substr(reported_at_utc,5,1)='-' AND substr(reported_at_utc,8,1)='-' AND substr(reported_at_utc,11,1)='T' AND substr(reported_at_utc,14,1)=':' AND substr(reported_at_utc,17,1)=':' AND (substr(reported_at_utc,-1)='Z' OR substr(reported_at_utc,-6,1) IN ('+','-'))`; `length(created_at) BETWEEN 20 AND 40 AND length(updated_at) BETWEEN 20 AND 40 AND substr(created_at,5,1)='-' AND substr(created_at,8,1)='-' AND substr(created_at,11,1)='T' AND substr(created_at,14,1)=':' AND substr(created_at,17,1)=':' AND (substr(created_at,-1)='Z' OR substr(created_at,-6,1) IN ('+','-')) AND substr(updated_at,5,1)='-' AND substr(updated_at,8,1)='-' AND substr(updated_at,11,1)='T' AND substr(updated_at,14,1)=':' AND substr(updated_at,17,1)=':' AND (substr(updated_at,-1)='Z' OR substr(updated_at,-6,1) IN ('+','-'))`; `payment_method_kind IN ('automatic_bank_payment','bank_transfer','check','cash','online_payment','other')`; `(payment_method_kind='other' AND other_payment_method_note IS NOT NULL AND length(trim(other_payment_method_note)) BETWEEN 1 AND 200) OR (payment_method_kind!='other' AND other_payment_method_note IS NULL)`; `status IN ('pending','verified','rejected')`; `(status='pending' AND verified_receipt_id IS NULL AND reviewed_at IS NULL AND review_note IS NULL) OR (status='verified' AND verified_receipt_id IS NOT NULL AND reviewed_at IS NOT NULL AND review_note IS NOT NULL) OR (status='rejected' AND verified_receipt_id IS NULL AND reviewed_at IS NOT NULL AND review_note IS NOT NULL)`; `replaces_report_id IS NULL OR (replaces_report_id != id AND length(replaces_report_id)=36 AND substr(replaces_report_id,9,1)='-' AND substr(replaces_report_id,14,1)='-' AND substr(replaces_report_id,19,1)='-' AND substr(replaces_report_id,24,1)='-' AND replace(lower(replaces_report_id),'-','') NOT GLOB '*[^0-9a-f]*')`; `length(trim(owner_display_name_snapshot)) BETWEEN 1 AND 240`; `payment_method_label IS NULL OR length(trim(payment_method_label)) BETWEEN 1 AND 100`; `masked_reference IS NULL OR length(trim(masked_reference)) BETWEEN 1 AND 100`; `source_note IS NULL OR length(trim(source_note)) BETWEEN 1 AND 4000`; `review_note IS NULL OR length(trim(review_note)) BETWEEN 1 AND 1000`; `reviewed_at IS NULL OR (length(reviewed_at) BETWEEN 20 AND 40 AND substr(reviewed_at,5,1)='-' AND substr(reviewed_at,8,1)='-' AND substr(reviewed_at,11,1)='T' AND substr(reviewed_at,14,1)=':' AND substr(reviewed_at,17,1)=':' AND (substr(reviewed_at,-1)='Z' OR substr(reviewed_at,-6,1) IN ('+','-')) )`

### `owner_rent_report_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `action` | `VARCHAR` | No | — | — |
| `report_id` | `VARCHAR` | No | — | FK → `owner_rent_reports`.`id` |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `result_receipt_id` | `VARCHAR` | Yes | — | FK → `rent_receipts`.`id` |
| `receipt_created` | `INTEGER` | Yes | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `expected_revision` | `INTEGER` | No | — | — |
| `result_revision` | `INTEGER` | No | — | — |
| `effective` | `INTEGER` | No | — | — |
| `request_json` | `VARCHAR` | No | — | — |
| `response_json` | `VARCHAR` | No | — | — |
| `response_fingerprint` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `owner_report_effective_revision` (`report_id`, `result_revision`) `WHERE effective = 1`; INDEX `owner_rent_report_operations_report` (`report_id`, `created_at`); UNIQUE (`report_id`, `correlation_id`)
- **Check constraints:** `typeof(expected_revision) = 'integer' AND expected_revision >= 0`; `typeof(effective) = 'integer' AND effective IN (0,1)`; `typeof(result_revision) = 'integer' AND result_revision = expected_revision + effective`; `length(response_fingerprint) = 64 AND response_fingerprint NOT GLOB '*[^0-9a-f]*'`; `json_valid(request_json) AND json_type(request_json) = 'object'`; `json_valid(response_json) AND json_type(response_json) = 'object'`; `action IN ('create','patch','verify','reject')`; `length(id)=36 AND substr(id,9,1)='-' AND substr(id,14,1)='-' AND substr(id,19,1)='-' AND substr(id,24,1)='-' AND replace(lower(id),'-','') NOT GLOB '*[^0-9a-f]*'`; `length(idempotency_key)=36 AND length(report_id)=36 AND length(correlation_id)=36 AND substr(idempotency_key,9,1)='-' AND substr(report_id,9,1)='-' AND substr(correlation_id,9,1)='-' AND replace(lower(idempotency_key),'-','') NOT GLOB '*[^0-9a-f]*' AND replace(lower(report_id),'-','') NOT GLOB '*[^0-9a-f]*' AND replace(lower(correlation_id),'-','') NOT GLOB '*[^0-9a-f]*'`; `length(request_fingerprint)=64 AND lower(request_fingerprint) NOT GLOB '*[^0-9a-f]*'`; `length(created_at) BETWEEN 20 AND 40 AND substr(created_at,5,1)='-' AND substr(created_at,8,1)='-' AND substr(created_at,11,1)='T' AND substr(created_at,14,1)=':' AND substr(created_at,17,1)=':' AND (substr(created_at,-1)='Z' OR substr(created_at,-6,1) IN ('+','-'))`; `(action='verify' AND result_receipt_id IS NOT NULL AND receipt_created IN (0,1) AND length(result_receipt_id)=36 AND substr(result_receipt_id,9,1)='-' AND substr(result_receipt_id,14,1)='-' AND substr(result_receipt_id,19,1)='-' AND substr(result_receipt_id,24,1)='-' AND replace(lower(result_receipt_id),'-','') NOT GLOB '*[^0-9a-f]*') OR (action!='verify' AND result_receipt_id IS NULL AND receipt_created IS NULL)`
- **Triggers:** `epm_closed_owner_rent_report_operations`, `owner_rent_report_operations_no_delete`, `owner_rent_report_operations_no_replace`, `owner_rent_report_operations_no_update`

### `late_fee_policy_versions`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_id` | `VARCHAR` | No | — | FK → [`leases`](leases-and-inspections.md#leases).`id` |
| `lease_term_id` | `VARCHAR` | Yes | — | FK → [`lease_term_versions`](leases-and-inspections.md#lease_term_versions).`id` |
| `version_number` | `INTEGER` | No | — | — |
| `effective_on` | `VARCHAR` | No | — | — |
| `ends_on` | `VARCHAR` | Yes | — | — |
| `rule_basis` | `VARCHAR` | No | — | — |
| `grace_period_days` | `INTEGER` | No | — | — |
| `calculation_basis` | `VARCHAR` | No | — | — |
| `formula_kind` | `VARCHAR` | No | — | — |
| `flat_amount_minor` | `INTEGER` | Yes | — | — |
| `percentage_bps` | `INTEGER` | Yes | — | — |
| `daily_amount_minor` | `INTEGER` | Yes | — | — |
| `max_accrual_days` | `INTEGER` | Yes | — | — |
| `per_period_cap_minor` | `INTEGER` | Yes | — | — |
| `per_period_min_minor` | `INTEGER` | Yes | — | — |
| `minimum_unpaid_threshold_minor` | `INTEGER` | No | — | — |
| `rounding_mode` | `VARCHAR` | No | — | — |
| `applies_to_prorated_periods` | `INTEGER` | No | — | — |
| `status` | `VARCHAR` | No | — | — |
| `supersedes_policy_version_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `late_fee_policy_versions`.`id` |
| `notes` | `VARCHAR` | Yes | — | — |
| `operator_confirmed_at` | `VARCHAR` | No | — | — |
| `operator_confirmed_by_actor` | `VARCHAR` | No | — | — |
| `voided_at` | `VARCHAR` | Yes | — | — |
| `void_reason` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `late_fee_policies_lease_effective` (`lease_id`, `status`, `effective_on`, `ends_on`); UNIQUE (`lease_id`, `version_number`)
- **Check constraints:** `length(id) = 36 AND substr(id, 9, 1) = '-' AND substr(id, 14, 1) = '-' AND substr(id, 19, 1) = '-' AND substr(id, 24, 1) = '-' AND length(replace(id, '-', '')) = 32 AND replace(id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(lease_id) = 36 AND substr(lease_id, 9, 1) = '-' AND substr(lease_id, 14, 1) = '-' AND substr(lease_id, 19, 1) = '-' AND substr(lease_id, 24, 1) = '-' AND length(replace(lease_id, '-', '')) = 32 AND replace(lease_id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `lease_term_id IS NULL OR (length(lease_term_id) = 36 AND substr(lease_term_id, 9, 1) = '-' AND substr(lease_term_id, 14, 1) = '-' AND substr(lease_term_id, 19, 1) = '-' AND substr(lease_term_id, 24, 1) = '-' AND length(replace(lease_term_id, '-', '')) = 32 AND replace(lease_term_id, '-', '') NOT GLOB '*[^0-9a-f]*')`; `supersedes_policy_version_id IS NULL OR (length(supersedes_policy_version_id) = 36 AND substr(supersedes_policy_version_id, 9, 1) = '-' AND substr(supersedes_policy_version_id, 14, 1) = '-' AND substr(supersedes_policy_version_id, 19, 1) = '-' AND substr(supersedes_policy_version_id, 24, 1) = '-' AND length(replace(supersedes_policy_version_id, '-', '')) = 32 AND replace(supersedes_policy_version_id, '-', '') NOT GLOB '*[^0-9a-f]*' AND supersedes_policy_version_id != id)`; `typeof(version_number) = 'integer' AND version_number >= 1`; `effective_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND effective_on >= '1900-01-01' AND date(effective_on, '+0 days') = effective_on`; `ends_on IS NULL OR (ends_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND ends_on >= '1900-01-01' AND date(ends_on, '+0 days') = ends_on)`; `ends_on IS NULL OR ends_on > effective_on`; `length(trim(rule_basis)) BETWEEN 1 AND 500`; `typeof(grace_period_days) = 'integer' AND grace_period_days BETWEEN 0 AND 60`; `calculation_basis IN ('unpaid_rent_at_grace_end', 'current_unpaid_rent', 'scheduled_rent')`; `formula_kind IN ('fixed_flat', 'percentage_once', 'daily_flat', 'fixed_plus_daily_flat')`; `flat_amount_minor IS NULL OR (typeof(flat_amount_minor) = 'integer' AND flat_amount_minor BETWEEN 1 AND 9999999999)`; `percentage_bps IS NULL OR (typeof(percentage_bps) = 'integer' AND percentage_bps BETWEEN 1 AND 10000)`; `daily_amount_minor IS NULL OR (typeof(daily_amount_minor) = 'integer' AND daily_amount_minor BETWEEN 1 AND 9999999999)`; `max_accrual_days IS NULL OR (typeof(max_accrual_days) = 'integer' AND max_accrual_days BETWEEN 1 AND 365)`; `per_period_cap_minor IS NULL OR (typeof(per_period_cap_minor) = 'integer' AND per_period_cap_minor BETWEEN 1 AND 9999999999)`; `per_period_min_minor IS NULL OR (typeof(per_period_min_minor) = 'integer' AND per_period_min_minor BETWEEN 1 AND 9999999999)`; `typeof(minimum_unpaid_threshold_minor) = 'integer' AND minimum_unpaid_threshold_minor BETWEEN 0 AND 9999999999`; `rounding_mode IN ('half_up', 'floor')`; `applies_to_prorated_periods IN (0, 1)`; `status IN ('active', 'superseded', 'voided')`; `(formula_kind = 'fixed_flat' AND flat_amount_minor IS NOT NULL AND percentage_bps IS NULL AND daily_amount_minor IS NULL AND max_accrual_days IS NULL) OR (formula_kind = 'percentage_once' AND flat_amount_minor IS NULL AND percentage_bps IS NOT NULL AND daily_amount_minor IS NULL AND max_accrual_days IS NULL) OR (formula_kind = 'daily_flat' AND flat_amount_minor IS NULL AND percentage_bps IS NULL AND daily_amount_minor IS NOT NULL AND (per_period_cap_minor IS NOT NULL OR max_accrual_days IS NOT NULL)) OR (formula_kind = 'fixed_plus_daily_flat' AND flat_amount_minor IS NOT NULL AND percentage_bps IS NULL AND daily_amount_minor IS NOT NULL AND (per_period_cap_minor IS NOT NULL OR max_accrual_days IS NOT NULL))`; `per_period_min_minor IS NULL OR per_period_cap_minor IS NULL OR per_period_min_minor <= per_period_cap_minor`; `notes IS NULL OR length(trim(notes)) BETWEEN 1 AND 1000`; `length(trim(operator_confirmed_by_actor)) BETWEEN 1 AND 200`; `(status = 'voided' AND voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000) OR (status IN ('active', 'superseded') AND voided_at IS NULL AND void_reason IS NULL)`
- **Triggers:** `late_fee_policy_versions_immutable`, `late_fee_policy_versions_no_delete`

### `late_fee_assessments`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_id` | `VARCHAR` | No | — | FK → [`leases`](leases-and-inspections.md#leases).`id` |
| `rent_expectation_id` | `VARCHAR` | No | — | FK → `rent_expectations`.`id` |
| `policy_version_id` | `VARCHAR` | No | — | FK → `late_fee_policy_versions`.`id` |
| `occurrence_number` | `INTEGER` | No | — | — |
| `as_of_date` | `VARCHAR` | No | — | — |
| `accrual_starts_on` | `VARCHAR` | No | — | — |
| `accrual_ends_on` | `VARCHAR` | No | — | — |
| `accrual_days` | `INTEGER` | No | — | — |
| `assessed_amount_minor` | `INTEGER` | No | — | — |
| `currency_code` | `VARCHAR` | No | — | — |
| `time_zone` | `VARCHAR` | No | — | — |
| `rule_basis_snapshot` | `VARCHAR` | No | — | — |
| `calculation_snapshot_json` | `VARCHAR` | No | — | — |
| `calculation_snapshot_hash` | `VARCHAR` | No | — | — |
| `processing_acknowledged` | `INTEGER` | No | — | — |
| `processing_acknowledgment_reason` | `VARCHAR` | Yes | — | — |
| `internal_notes` | `VARCHAR` | Yes | — | — |
| `replaces_assessment_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `late_fee_assessments`.`id` |
| `voided_at` | `VARCHAR` | Yes | — | — |
| `void_reason` | `VARCHAR` | Yes | — | — |
| `assessed_at` | `VARCHAR` | No | — | — |
| `assessed_by_actor` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `late_fee_assessments_expectation` (`rent_expectation_id`, `voided_at`, `occurrence_number`); INDEX `late_fee_assessments_lease_date` (`lease_id`, `voided_at`, `as_of_date`, `id`); UNIQUE INDEX `late_fee_assessments_one_active_occurrence` (`rent_expectation_id`, `occurrence_number`) `WHERE voided_at IS NULL`
- **Check constraints:** `length(id) = 36 AND substr(id, 9, 1) = '-' AND substr(id, 14, 1) = '-' AND substr(id, 19, 1) = '-' AND substr(id, 24, 1) = '-' AND length(replace(id, '-', '')) = 32 AND replace(id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(lease_id) = 36 AND substr(lease_id, 9, 1) = '-' AND substr(lease_id, 14, 1) = '-' AND substr(lease_id, 19, 1) = '-' AND substr(lease_id, 24, 1) = '-' AND length(replace(lease_id, '-', '')) = 32 AND replace(lease_id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(rent_expectation_id) = 36 AND substr(rent_expectation_id, 9, 1) = '-' AND substr(rent_expectation_id, 14, 1) = '-' AND substr(rent_expectation_id, 19, 1) = '-' AND substr(rent_expectation_id, 24, 1) = '-' AND length(replace(rent_expectation_id, '-', '')) = 32 AND replace(rent_expectation_id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(policy_version_id) = 36 AND substr(policy_version_id, 9, 1) = '-' AND substr(policy_version_id, 14, 1) = '-' AND substr(policy_version_id, 19, 1) = '-' AND substr(policy_version_id, 24, 1) = '-' AND length(replace(policy_version_id, '-', '')) = 32 AND replace(policy_version_id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `replaces_assessment_id IS NULL OR (length(replaces_assessment_id) = 36 AND substr(replaces_assessment_id, 9, 1) = '-' AND substr(replaces_assessment_id, 14, 1) = '-' AND substr(replaces_assessment_id, 19, 1) = '-' AND substr(replaces_assessment_id, 24, 1) = '-' AND length(replace(replaces_assessment_id, '-', '')) = 32 AND replace(replaces_assessment_id, '-', '') NOT GLOB '*[^0-9a-f]*' AND replaces_assessment_id != id)`; `typeof(occurrence_number) = 'integer' AND occurrence_number >= 1`; `as_of_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND as_of_date >= '1900-01-01' AND date(as_of_date, '+0 days') = as_of_date`; `accrual_starts_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND accrual_starts_on >= '1900-01-01' AND date(accrual_starts_on, '+0 days') = accrual_starts_on`; `accrual_ends_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND accrual_ends_on >= '1900-01-01' AND date(accrual_ends_on, '+0 days') = accrual_ends_on`; `accrual_ends_on >= accrual_starts_on`; `typeof(accrual_days) = 'integer' AND accrual_days >= 1`; `typeof(assessed_amount_minor) = 'integer' AND assessed_amount_minor BETWEEN 1 AND 9999999999`; `currency_code = 'USD'`; `length(trim(time_zone)) BETWEEN 1 AND 100`; `length(trim(rule_basis_snapshot)) BETWEEN 1 AND 500`; `json_valid(calculation_snapshot_json) AND json_type(calculation_snapshot_json) = 'object' AND length(calculation_snapshot_json) <= 16384`; `length(calculation_snapshot_hash) = 64 AND calculation_snapshot_hash NOT GLOB '*[^0-9a-f]*'`; `processing_acknowledged IN (0, 1)`; `(processing_acknowledged = 0 AND processing_acknowledgment_reason IS NULL) OR (processing_acknowledged = 1 AND processing_acknowledgment_reason IS NOT NULL AND length(trim(processing_acknowledgment_reason)) BETWEEN 1 AND 1000)`; `internal_notes IS NULL OR length(trim(internal_notes)) BETWEEN 1 AND 1000`; `(voided_at IS NULL AND void_reason IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000)`; `length(trim(assessed_by_actor)) BETWEEN 1 AND 200`
- **Triggers:** `late_fee_assessments_immutable`, `late_fee_assessments_no_delete`

### `late_fee_receipts`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_id` | `VARCHAR` | No | — | FK → [`leases`](leases-and-inspections.md#leases).`id` |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `payment_batch_id` | `VARCHAR` | Yes | — | — |
| `received_on` | `VARCHAR` | No | — | — |
| `amount_minor` | `INTEGER` | No | — | — |
| `currency_code` | `VARCHAR` | No | — | — |
| `payment_method_kind` | `VARCHAR` | No | — | — |
| `payment_method_label` | `VARCHAR` | Yes | — | — |
| `masked_reference` | `VARCHAR` | Yes | — | — |
| `other_payment_method_note` | `VARCHAR` | Yes | — | — |
| `received_by_party_id` | `VARCHAR` | Yes | — | FK → [`parties`](portfolio-and-directory.md#parties).`id` |
| `replaces_receipt_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `late_fee_receipts`.`id` |
| `notes` | `VARCHAR` | Yes | — | — |
| `voided_at` | `VARCHAR` | Yes | — | — |
| `void_reason` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `late_fee_receipts_lifecycle_received` (`voided_at`, `received_on`, `lease_id`, `id`); INDEX `late_fee_receipts_lease_received` (`lease_id`, `received_on`)
- **Check constraints:** `length(id) = 36 AND substr(id, 9, 1) = '-' AND substr(id, 14, 1) = '-' AND substr(id, 19, 1) = '-' AND substr(id, 24, 1) = '-' AND length(replace(id, '-', '')) = 32 AND replace(id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(lease_id) = 36 AND substr(lease_id, 9, 1) = '-' AND substr(lease_id, 14, 1) = '-' AND substr(lease_id, 19, 1) = '-' AND substr(lease_id, 24, 1) = '-' AND length(replace(lease_id, '-', '')) = 32 AND replace(lease_id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(idempotency_key) = 36 AND substr(idempotency_key, 9, 1) = '-' AND substr(idempotency_key, 14, 1) = '-' AND substr(idempotency_key, 19, 1) = '-' AND substr(idempotency_key, 24, 1) = '-' AND length(replace(idempotency_key, '-', '')) = 32 AND replace(idempotency_key, '-', '') NOT GLOB '*[^0-9a-f]*'`; `payment_batch_id IS NULL OR (length(payment_batch_id) = 36 AND substr(payment_batch_id, 9, 1) = '-' AND substr(payment_batch_id, 14, 1) = '-' AND substr(payment_batch_id, 19, 1) = '-' AND substr(payment_batch_id, 24, 1) = '-' AND length(replace(payment_batch_id, '-', '')) = 32 AND replace(payment_batch_id, '-', '') NOT GLOB '*[^0-9a-f]*')`; `replaces_receipt_id IS NULL OR (length(replaces_receipt_id) = 36 AND substr(replaces_receipt_id, 9, 1) = '-' AND substr(replaces_receipt_id, 14, 1) = '-' AND substr(replaces_receipt_id, 19, 1) = '-' AND substr(replaces_receipt_id, 24, 1) = '-' AND length(replace(replaces_receipt_id, '-', '')) = 32 AND replace(replaces_receipt_id, '-', '') NOT GLOB '*[^0-9a-f]*' AND replaces_receipt_id != id)`; `received_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND received_on >= '1900-01-01' AND date(received_on, '+0 days') = received_on`; `typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999`; `currency_code = 'USD'`; `payment_method_kind IN ('automatic_bank_payment', 'bank_transfer', 'check', 'cash', 'online_payment', 'other')`; `payment_method_label IS NULL OR length(trim(payment_method_label)) BETWEEN 1 AND 100`; `masked_reference IS NULL OR length(trim(masked_reference)) BETWEEN 1 AND 80`; `(payment_method_kind = 'other' AND other_payment_method_note IS NOT NULL AND length(trim(other_payment_method_note)) BETWEEN 1 AND 200) OR (payment_method_kind != 'other' AND other_payment_method_note IS NULL)`; `notes IS NULL OR length(trim(notes)) BETWEEN 1 AND 4000`; `(voided_at IS NULL AND void_reason IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000)`
- **Triggers:** `epm_closed_late_fee_receipts`

### `late_fee_receipt_allocations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `receipt_id` | `VARCHAR` | No | — | FK → `late_fee_receipts`.`id` |
| `assessment_id` | `VARCHAR` | No | — | FK → `late_fee_assessments`.`id` |
| `amount_minor` | `INTEGER` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `late_fee_receipt_allocations_assessment` (`assessment_id`); UNIQUE (`receipt_id`, `assessment_id`)
- **Check constraints:** `length(id) = 36 AND substr(id, 9, 1) = '-' AND substr(id, 14, 1) = '-' AND substr(id, 19, 1) = '-' AND substr(id, 24, 1) = '-' AND length(replace(id, '-', '')) = 32 AND replace(id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(receipt_id) = 36 AND substr(receipt_id, 9, 1) = '-' AND substr(receipt_id, 14, 1) = '-' AND substr(receipt_id, 19, 1) = '-' AND substr(receipt_id, 24, 1) = '-' AND length(replace(receipt_id, '-', '')) = 32 AND replace(receipt_id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(assessment_id) = 36 AND substr(assessment_id, 9, 1) = '-' AND substr(assessment_id, 14, 1) = '-' AND substr(assessment_id, 19, 1) = '-' AND substr(assessment_id, 24, 1) = '-' AND length(replace(assessment_id, '-', '')) = 32 AND replace(assessment_id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999`

### `late_fee_waivers`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `assessment_id` | `VARCHAR` | No | — | FK → `late_fee_assessments`.`id` |
| `lease_id` | `VARCHAR` | No | — | FK → [`leases`](leases-and-inspections.md#leases).`id` |
| `waived_amount_minor` | `INTEGER` | No | — | — |
| `currency_code` | `VARCHAR` | No | — | — |
| `reason` | `VARCHAR` | No | — | — |
| `internal_notes` | `VARCHAR` | Yes | — | — |
| `waived_on` | `VARCHAR` | No | — | — |
| `waived_at` | `VARCHAR` | No | — | — |
| `waived_by_actor` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `late_fee_waivers_assessment` (`assessment_id`, `waived_at`, `id`)
- **Check constraints:** `length(id) = 36 AND substr(id, 9, 1) = '-' AND substr(id, 14, 1) = '-' AND substr(id, 19, 1) = '-' AND substr(id, 24, 1) = '-' AND length(replace(id, '-', '')) = 32 AND replace(id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(assessment_id) = 36 AND substr(assessment_id, 9, 1) = '-' AND substr(assessment_id, 14, 1) = '-' AND substr(assessment_id, 19, 1) = '-' AND substr(assessment_id, 24, 1) = '-' AND length(replace(assessment_id, '-', '')) = 32 AND replace(assessment_id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(lease_id) = 36 AND substr(lease_id, 9, 1) = '-' AND substr(lease_id, 14, 1) = '-' AND substr(lease_id, 19, 1) = '-' AND substr(lease_id, 24, 1) = '-' AND length(replace(lease_id, '-', '')) = 32 AND replace(lease_id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `typeof(waived_amount_minor) = 'integer' AND waived_amount_minor BETWEEN 1 AND 9999999999`; `currency_code = 'USD'`; `length(trim(reason)) BETWEEN 1 AND 1000`; `internal_notes IS NULL OR length(trim(internal_notes)) BETWEEN 1 AND 1000`; `waived_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND waived_on >= '1900-01-01' AND date(waived_on, '+0 days') = waived_on`; `length(trim(waived_by_actor)) BETWEEN 1 AND 200`
- **Triggers:** `late_fee_waivers_no_delete`, `late_fee_waivers_no_update`

### `late_fee_lease_waivers`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_id` | `VARCHAR` | No | — | FK → [`leases`](leases-and-inspections.md#leases).`id` |
| `status` | `VARCHAR` | No | — | — |
| `reason` | `VARCHAR` | No | — | — |
| `internal_notes` | `VARCHAR` | Yes | — | — |
| `waived_at` | `VARCHAR` | No | — | — |
| `waived_by_actor` | `VARCHAR` | No | — | — |
| `waived_open_assessments_count` | `INTEGER` | No | — | — |
| `revoked_at` | `VARCHAR` | Yes | — | — |
| `revoked_by_actor` | `VARCHAR` | Yes | — | — |
| `revoke_reason` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** INDEX `late_fee_lease_waivers_lease` (`lease_id`, `waived_at`, `id`); UNIQUE INDEX `late_fee_lease_waivers_one_active` (`lease_id`) `WHERE status = 'active'`
- **Check constraints:** `length(id) = 36 AND substr(id, 9, 1) = '-' AND substr(id, 14, 1) = '-' AND substr(id, 19, 1) = '-' AND substr(id, 24, 1) = '-' AND length(replace(id, '-', '')) = 32 AND replace(id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `length(lease_id) = 36 AND substr(lease_id, 9, 1) = '-' AND substr(lease_id, 14, 1) = '-' AND substr(lease_id, 19, 1) = '-' AND substr(lease_id, 24, 1) = '-' AND length(replace(lease_id, '-', '')) = 32 AND replace(lease_id, '-', '') NOT GLOB '*[^0-9a-f]*'`; `status IN ('active', 'revoked')`; `length(trim(reason)) BETWEEN 1 AND 1000`; `internal_notes IS NULL OR length(trim(internal_notes)) BETWEEN 1 AND 1000`; `length(trim(waived_by_actor)) BETWEEN 1 AND 200`; `typeof(waived_open_assessments_count) = 'integer' AND waived_open_assessments_count >= 0`; `(status = 'active' AND revoked_at IS NULL AND revoked_by_actor IS NULL AND revoke_reason IS NULL) OR (status = 'revoked' AND revoked_at IS NOT NULL AND revoked_by_actor IS NOT NULL AND length(trim(revoked_by_actor)) BETWEEN 1 AND 200 AND revoke_reason IS NOT NULL AND length(trim(revoke_reason)) BETWEEN 1 AND 1000)`
- **Triggers:** `late_fee_lease_waivers_immutable`, `late_fee_lease_waivers_no_delete`
