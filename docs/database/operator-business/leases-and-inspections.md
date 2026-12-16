# Operator business database — Leases and inspections

[Operator business index](../operator-business.md) · [Database schema master](../overview.md) · [Schema resource ownership](../schema-resources.md)

Part of the Operator business SQLite schema dictionary ([`0001_initial_schema.py`](../../../application/database/sqlite-migrations/versions/0001_initial_schema.py), 17 tables in this domain). Owning guides: [Leases](../../modules/leases.md) · [Inspections](../../modules/inspections.md).

In this guide: [Entity-relationship diagram](#entity-relationship-diagram) · [`leases`](#leases) · [`lease_term_versions`](#lease_term_versions) · [`lease_term_recurring_charges`](#lease_term_recurring_charges) · [`lease_participants`](#lease_participants) · [`lease_operating_notes`](#lease_operating_notes) · [`lease_renewal_options`](#lease_renewal_options) · [`lease_termination_cases`](#lease_termination_cases) · [`lease_termination_proposals`](#lease_termination_proposals) · [`lease_command_operations`](#lease_command_operations) · [`condition_checklist_templates`](#condition_checklist_templates) · [`condition_checklist_template_items`](#condition_checklist_template_items) · [`condition_reports`](#condition_reports) · [`condition_areas`](#condition_areas) · [`condition_observations`](#condition_observations) · [`condition_comparisons`](#condition_comparisons) · [`condition_report_acknowledgments`](#condition_report_acknowledgments) · [`inspection_command_operations`](#inspection_command_operations)

## Lease terms extension

The [Lease module guide](../../modules/leases.md#signed-clauses-and-operating-notes) owns signed clause and note behavior. `leases` holds the canonical utility responsibility mapping and optional policy fields. `lease_term_versions` holds the proration method, informational notice and ending fields, and deposit suggestion inputs. `lease_operating_notes` is lease-scoped and append-only, with a unique supersession link and an index by lease, recording time, and ID. Corrections retain the original note.

The [Finance module guide](../../modules/finance.md#lease-terms-extension) owns pricing and coverage (`rent_expectations` and `rent_coverage_extensions` in [Rent, prepaid checks, owner accounting and late fees](finance-rent-and-late-fees.md)).

## Entity-relationship diagram

```mermaid
erDiagram
    SPACES ||--o{ LEASES : space_id
    LEASES ||--o{ LEASE_TERM_VERSIONS : lease_id
    LEASE_TERM_VERSIONS ||--o{ LEASE_TERM_RECURRING_CHARGES : lease_term_id
    TENANT_PROFILES ||--o{ LEASE_PARTICIPANTS : tenant_party_id
    LEASES ||--o{ LEASE_PARTICIPANTS : lease_id
    LEASE_OPERATING_NOTES o|--o| LEASE_OPERATING_NOTES : supersedes_id
    LEASES ||--o{ LEASE_OPERATING_NOTES : lease_id
    LEASES ||--o{ LEASE_RENEWAL_OPTIONS : lease_id
    LEASES ||--o{ LEASE_TERMINATION_CASES : lease_id
    LEASE_TERMINATION_CASES ||--o{ LEASE_TERMINATION_PROPOSALS : termination_case_id
    LEASES ||--o{ LEASE_COMMAND_OPERATIONS : lease_id
    CONDITION_CHECKLIST_TEMPLATES ||--o{ CONDITION_CHECKLIST_TEMPLATE_ITEMS : template_id
    CONDITION_REPORTS o|--o{ CONDITION_REPORTS : supersedes_report_id
    SPACES ||--o{ CONDITION_REPORTS : space_id
    LEASES ||--o{ CONDITION_REPORTS : lease_id
    CONDITION_REPORTS ||--o{ CONDITION_AREAS : condition_report_id
    CONDITION_OBSERVATIONS o|--o{ CONDITION_OBSERVATIONS : prior_observation_id
    CONDITION_AREAS ||--o{ CONDITION_OBSERVATIONS : condition_area_id
    CONDITION_OBSERVATIONS o|--o{ CONDITION_COMPARISONS : post_observation_id
    CONDITION_OBSERVATIONS o|--o{ CONDITION_COMPARISONS : pre_observation_id
    CONDITION_REPORTS ||--o{ CONDITION_COMPARISONS : post_report_id
    CONDITION_REPORTS ||--o{ CONDITION_COMPARISONS : pre_report_id
    LEASES ||--o{ CONDITION_COMPARISONS : lease_id
    LEASE_PARTICIPANTS ||--o{ CONDITION_REPORT_ACKNOWLEDGMENTS : lease_participant_id
    CONDITION_REPORTS ||--o{ CONDITION_REPORT_ACKNOWLEDGMENTS : condition_report_id
    CONDITION_CHECKLIST_TEMPLATES o|--o{ INSPECTION_COMMAND_OPERATIONS : template_id
    LEASES o|--o{ INSPECTION_COMMAND_OPERATIONS : lease_id
```

## Tables

### `leases`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_revision` | `INTEGER` | No | — | — |
| `space_id` | `VARCHAR` | No | — | FK → [`spaces`](portfolio-and-directory.md#spaces).`id` |
| `lease_kind` | `VARCHAR` | No | — | — |
| `status` | `VARCHAR` | No | — | — |
| `contract_starts_on` | `VARCHAR` | No | — | — |
| `contract_ends_on` | `VARCHAR` | Yes | — | — |
| `occupancy_starts_on` | `VARCHAR` | No | — | — |
| `executed_on` | `VARCHAR` | Yes | — | — |
| `actual_move_out_on` | `VARCHAR` | Yes | — | — |
| `end_reason` | `VARCHAR` | Yes | — | — |
| `notes` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `utilities` | `VARCHAR` | No | `'{}'` | — |
| `max_occupants` | `INTEGER` | Yes | — | — |
| `pet_policy` | `VARCHAR` | Yes | — | — |
| `smoking_policy` | `VARCHAR` | Yes | — | — |
| `subletting_policy` | `VARCHAR` | Yes | — | — |
| `short_stay_policy` | `VARCHAR` | Yes | — | — |
| `renters_insurance_required` | `BOOLEAN` | Yes | — | — |
| `renters_insurance_min_liability_minor` | `INTEGER` | Yes | — | — |
| `early_termination_terms` | `VARCHAR` | Yes | — | — |
| `policy_notes` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** INDEX `leases_space_status_dates` (`space_id`, `status`, `contract_starts_on`, `contract_ends_on`)
- **Check constraints:** `json_valid(utilities) AND json_type(utilities) = 'object'`; `max_occupants IS NULL OR (typeof(max_occupants) = 'integer' AND max_occupants BETWEEN 1 AND 100)`; `pet_policy IS NULL OR (lease_kind = 'residential' AND pet_policy IN ('not_allowed', 'allowed', 'allowed_with_approval'))`; `smoking_policy IS NULL OR smoking_policy IN ('not_allowed', 'outdoor_only', 'allowed')`; `subletting_policy IS NULL OR subletting_policy IN ('not_allowed', 'with_written_consent', 'allowed')`; `short_stay_policy IS NULL OR short_stay_policy IN ('not_allowed', 'with_written_consent', 'allowed')`; `renters_insurance_required IS NULL OR (lease_kind = 'residential' AND renters_insurance_required IN (0, 1))`; `renters_insurance_min_liability_minor IS NULL OR (renters_insurance_required IS 1 AND typeof(renters_insurance_min_liability_minor) = 'integer' AND renters_insurance_min_liability_minor BETWEEN 1 AND 9999999999)`; `early_termination_terms IS NULL OR length(trim(early_termination_terms)) BETWEEN 1 AND 1000`; `policy_notes IS NULL OR length(trim(policy_notes)) BETWEEN 1 AND 2000`; `lease_kind IN ('residential', 'commercial')`; `typeof(lease_revision) = 'integer' AND lease_revision >= 1`; `status IN ('draft', 'executed', 'ended', 'terminated', 'void')`; `end_reason IS NULL OR end_reason IN ('contract_completed', 'early_termination', 'mutual_termination', 'other')`; `contract_ends_on IS NULL OR contract_ends_on > contract_starts_on`; `occupancy_starts_on >= contract_starts_on`; `(status = 'draft' AND executed_on IS NULL AND actual_move_out_on IS NULL AND end_reason IS NULL) OR (status = 'executed' AND executed_on IS NOT NULL AND actual_move_out_on IS NULL AND end_reason IS NULL) OR (status = 'ended' AND executed_on IS NOT NULL AND actual_move_out_on IS NOT NULL AND end_reason IS NOT NULL AND end_reason = 'contract_completed') OR (status = 'terminated' AND executed_on IS NOT NULL AND actual_move_out_on IS NOT NULL AND end_reason IS NOT NULL AND end_reason IN ('early_termination', 'mutual_termination', 'other')) OR (status = 'void' AND actual_move_out_on IS NULL AND end_reason IS NULL)`

### `lease_term_versions`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_id` | `VARCHAR` | No | — | FK → `leases`.`id` |
| `effective_on` | `VARCHAR` | No | — | — |
| `ends_on` | `VARCHAR` | Yes | — | — |
| `base_rent_minor` | `INTEGER` | No | — | — |
| `currency_code` | `VARCHAR` | No | — | — |
| `payment_frequency` | `VARCHAR` | No | — | — |
| `payment_due_day` | `INTEGER` | Yes | — | — |
| `agreed_security_deposit_minor` | `INTEGER` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `proration_method` | `VARCHAR` | No | `'actual_days'` | — |
| `notice_clause` | `VARCHAR` | Yes | — | — |
| `end_of_term_behavior` | `VARCHAR` | Yes | — | — |
| `deposit_return_window_days` | `INTEGER` | Yes | — | — |
| `deposit_interest_rate_basis_points` | `INTEGER` | Yes | — | — |
| `deposit_rule_reference` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** INDEX `lease_terms_lease_dates` (`lease_id`, `effective_on`, `ends_on`)
- **Check constraints:** `proration_method IN ('actual_days', 'thirty_day_month', 'none')`; `proration_method != 'thirty_day_month' OR payment_frequency = 'monthly'`; `notice_clause IS NULL OR length(trim(notice_clause)) BETWEEN 1 AND 1000`; `end_of_term_behavior IS NULL OR (ends_on IS NOT NULL AND end_of_term_behavior IN ('month_to_month', 'fixed_end', 'renewal_required'))`; `deposit_return_window_days IS NULL OR (typeof(deposit_return_window_days) = 'integer' AND deposit_return_window_days BETWEEN 0 AND 365)`; `deposit_interest_rate_basis_points IS NULL OR (typeof(deposit_interest_rate_basis_points) = 'integer' AND deposit_interest_rate_basis_points BETWEEN 0 AND 100000)`; `deposit_rule_reference IS NULL OR length(trim(deposit_rule_reference)) BETWEEN 1 AND 500`; `ends_on IS NULL OR ends_on > effective_on`; `typeof(base_rent_minor) = 'integer' AND base_rent_minor > 0`; `length(currency_code) = 3 AND currency_code GLOB '[A-Z][A-Z][A-Z]'`; `payment_frequency IN ('monthly', 'weekly')`; `(payment_frequency = 'monthly' AND payment_due_day BETWEEN 1 AND 31) OR (payment_frequency = 'weekly' AND payment_due_day IS NULL)`; `agreed_security_deposit_minor >= 0`

### `lease_term_recurring_charges`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_term_id` | `VARCHAR` | No | — | FK → `lease_term_versions`.`id` |
| `charge_kind` | `VARCHAR` | No | — | — |
| `label` | `VARCHAR` | No | — | — |
| `amount_minor` | `INTEGER` | No | — | — |
| `prorate` | `INTEGER` | No | `'1'` | — |
| `sort_order` | `INTEGER` | No | `'0'` | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `lease_term_recurring_charges_term` (`lease_term_id`, `sort_order`, `id`)
- **Check constraints:** `charge_kind IN ('pet_rent', 'parking', 'storage', 'utility', 'other')`; `length(trim(label)) BETWEEN 1 AND 100`; `typeof(amount_minor) = 'integer' AND amount_minor > 0`; `prorate IN (0, 1)`; `typeof(sort_order) = 'integer' AND sort_order >= 0`

### `lease_participants`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_id` | `VARCHAR` | No | — | FK → `leases`.`id` |
| `tenant_party_id` | `VARCHAR` | No | — | FK → [`tenant_profiles`](portfolio-and-directory.md#tenant_profiles).`party_id` |
| `participant_role` | `VARCHAR` | No | — | — |
| `starts_on` | `VARCHAR` | No | — | — |
| `ends_on` | `VARCHAR` | Yes | — | — |
| `notes` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `lease_participants_tenant_dates` (`tenant_party_id`, `starts_on`, `ends_on`); INDEX `lease_participants_lease_dates` (`lease_id`, `starts_on`, `ends_on`)
- **Check constraints:** `participant_role IN ('primary_tenant', 'co_tenant', 'guarantor', 'business_signatory')`; `ends_on IS NULL OR ends_on > starts_on`

### `lease_operating_notes`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_id` | `VARCHAR` | No | — | FK → `leases`.`id` |
| `category` | `VARCHAR` | No | — | — |
| `effective_on` | `VARCHAR` | No | — | — |
| `note` | `VARCHAR` | No | — | — |
| `source_reference` | `VARCHAR` | Yes | — | — |
| `actor_kind` | `VARCHAR` | No | — | — |
| `actor_reference` | `VARCHAR` | Yes | — | — |
| `recorded_at` | `VARCHAR` | No | — | — |
| `supersedes_id` | `VARCHAR` | Yes | — | FK → `lease_operating_notes`.`id` |
| `correction_reason` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `lease_operating_notes_superseded` (`supersedes_id`); INDEX `lease_operating_notes_history` (`lease_id`, `recorded_at`, `id`)
- **Check constraints:** `category IN ('permission', 'insurance', 'utilities', 'other')`; `length(trim(note)) BETWEEN 1 AND 2000`; `source_reference IS NULL OR length(trim(source_reference)) BETWEEN 1 AND 500`; `(supersedes_id IS NULL AND correction_reason IS NULL) OR (supersedes_id IS NOT NULL AND correction_reason IS NOT NULL AND length(trim(correction_reason)) BETWEEN 1 AND 1000)`
- **Triggers:** `lease_operating_notes_no_delete`, `lease_operating_notes_no_update`

### `lease_renewal_options`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_id` | `VARCHAR` | No | — | FK → `leases`.`id` |
| `status` | `VARCHAR` | No | — | — |
| `proposed_starts_on` | `VARCHAR` | No | — | — |
| `proposed_ends_on` | `VARCHAR` | Yes | — | — |
| `notice_due_on` | `VARCHAR` | Yes | — | — |
| `response_due_on` | `VARCHAR` | Yes | — | — |
| `decided_on` | `VARCHAR` | Yes | — | — |
| `notes` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `lease_renewals_lease_status_dates` (`lease_id`, `status`, `notice_due_on`, `response_due_on`)
- **Check constraints:** `status IN ('open', 'exercised', 'declined', 'expired', 'withdrawn')`; `proposed_ends_on IS NULL OR proposed_ends_on > proposed_starts_on`; `(status = 'open' AND decided_on IS NULL) OR (status != 'open' AND decided_on IS NOT NULL)`

### `lease_termination_cases`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_id` | `VARCHAR` | No | — | FK → `leases`.`id` |
| `status` | `VARCHAR` | No | — | — |
| `reason` | `VARCHAR` | No | — | — |
| `notice_received_on` | `VARCHAR` | No | — | — |
| `requested_termination_on` | `VARCHAR` | No | — | — |
| `expected_move_out_on` | `VARCHAR` | No | — | — |
| `agreed_termination_on` | `VARCHAR` | Yes | — | — |
| `accepted_on` | `VARCHAR` | Yes | — | — |
| `completed_on` | `VARCHAR` | Yes | — | — |
| `tenant_explanation` | `VARCHAR` | Yes | — | — |
| `contract_clause_reference` | `VARCHAR` | Yes | — | — |
| `operator_notes` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `lease_termination_cases_lease_status` (`lease_id`, `status`, `requested_termination_on`)
- **Check constraints:** `status IN ('requested', 'under_review', 'proposed', 'accepted', 'withdrawn', 'declined', 'completed')`; `reason IN ('job_relocation', 'military', 'habitability', 'mutual', 'other')`; `(status IN ('accepted', 'completed') AND agreed_termination_on IS NOT NULL AND accepted_on IS NOT NULL) OR (status NOT IN ('accepted', 'completed') AND completed_on IS NULL)`; `(status = 'completed' AND completed_on IS NOT NULL) OR status != 'completed'`

### `lease_termination_proposals`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `termination_case_id` | `VARCHAR` | No | — | FK → `lease_termination_cases`.`id` |
| `proposal_version` | `INTEGER` | No | — | — |
| `proposed_termination_on` | `VARCHAR` | No | — | — |
| `expected_move_out_on` | `VARCHAR` | No | — | — |
| `rent_responsibility_ends_on` | `VARCHAR` | Yes | — | — |
| `termination_fee_minor` | `INTEGER` | Yes | — | — |
| `currency_code` | `VARCHAR` | Yes | — | — |
| `fee_waived` | `INTEGER` | No | — | — |
| `replacement_tenant_condition` | `VARCHAR` | Yes | — | — |
| `access_arrangement` | `VARCHAR` | Yes | — | — |
| `other_terms` | `VARCHAR` | Yes | — | — |
| `response_due_on` | `VARCHAR` | Yes | — | — |
| `status` | `VARCHAR` | No | — | — |
| `decided_on` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `lease_termination_proposals_case_version` (`termination_case_id`, `proposal_version`)
- **Check constraints:** `proposal_version > 0`; `termination_fee_minor IS NULL OR termination_fee_minor >= 0`; `fee_waived IN (0, 1)`; `(termination_fee_minor IS NULL AND currency_code IS NULL) OR (termination_fee_minor IS NOT NULL AND length(currency_code) = 3 AND currency_code GLOB '[A-Z][A-Z][A-Z]')`; `status IN ('open', 'accepted', 'rejected', 'countered', 'withdrawn', 'expired')`; `(status = 'open' AND decided_on IS NULL) OR (status != 'open' AND decided_on IS NOT NULL)`

### `lease_command_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_id` | `VARCHAR` | No | — | FK → `leases`.`id` |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `action` | `VARCHAR` | No | — | — |
| `expected_revision` | `INTEGER` | No | — | — |
| `result_revision` | `INTEGER` | No | — | — |
| `effective` | `INTEGER` | No | — | — |
| `request_json` | `VARCHAR` | No | — | — |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `response_json` | `VARCHAR` | No | — | — |
| `response_fingerprint` | `VARCHAR` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `lease_commands_lease_revision` (`lease_id`, `result_revision`) `WHERE effective = 1`
- **Check constraints:** `typeof(expected_revision) = 'integer' AND expected_revision >= 0`; `typeof(result_revision) = 'integer' AND result_revision >= 1 AND result_revision = expected_revision + effective`; `typeof(effective) = 'integer' AND effective IN (0, 1)`; `length(trim(idempotency_key)) BETWEEN 1 AND 200`; `length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`; `length(response_fingerprint) = 64 AND response_fingerprint NOT GLOB '*[^0-9a-f]*'`
- **Triggers:** `epm_closed_lease_command_operations`, `lease_command_operations_no_delete`, `lease_command_operations_no_replace`, `lease_command_operations_no_update`

### `condition_checklist_templates`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `display_name` | `VARCHAR` | No | — | — |
| `normalized_name` | `VARCHAR` | No | — | UNIQUE |
| `applicability` | `VARCHAR` | No | — | — |
| `notes` | `VARCHAR` | Yes | — | — |
| `archived_at` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |

- **Check constraints:** `applicability IN ('residential','office','any')`

### `condition_checklist_template_items`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `template_id` | `VARCHAR` | No | — | FK → `condition_checklist_templates`.`id` |
| `area_display_name` | `VARCHAR` | No | — | — |
| `area_normalized_name` | `VARCHAR` | No | — | — |
| `item_name` | `VARCHAR` | No | — | — |
| `item_normalized_name` | `VARCHAR` | No | — | — |
| `sort_order` | `INTEGER` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `condition_template_item_name` (`template_id`, `area_normalized_name`, `item_normalized_name`)
- **Check constraints:** `sort_order >= 0`

### `condition_reports`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_id` | `VARCHAR` | No | — | FK → `leases`.`id` |
| `space_id` | `VARCHAR` | No | — | FK → [`spaces`](portfolio-and-directory.md#spaces).`id` |
| `report_kind` | `VARCHAR` | No | — | — |
| `status` | `VARCHAR` | No | — | — |
| `walkthrough_on` | `VARCHAR` | No | — | — |
| `conducted_by` | `VARCHAR` | No | — | — |
| `tenant_presence` | `VARCHAR` | No | — | — |
| `supersedes_report_id` | `VARCHAR` | Yes | — | FK → `condition_reports`.`id` |
| `correction_reason` | `VARCHAR` | Yes | — | — |
| `timing_exception_reason` | `VARCHAR` | Yes | — | — |
| `general_notes` | `VARCHAR` | Yes | — | — |
| `finalized_at` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `abandoned_reason` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** INDEX `condition_reports_lease_kind_status` (`lease_id`, `report_kind`, `status`); UNIQUE INDEX `condition_reports_one_current_finalized` (`lease_id`, `report_kind`) `WHERE status = 'finalized'`
- **Check constraints:** `report_kind IN ('pre_move_in','post_move_out')`; `status IN ('draft','finalized','superseded','abandoned')`; `(status = 'abandoned') = (abandoned_reason IS NOT NULL)`; `abandoned_reason IS NULL OR (supersedes_report_id IS NOT NULL AND length(trim(abandoned_reason)) > 0)`; `tenant_presence IN ('present','not_present','declined','not_recorded')`; `(supersedes_report_id IS NULL AND correction_reason IS NULL) OR (supersedes_report_id IS NOT NULL AND length(trim(correction_reason)) > 0)`

### `condition_areas`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `condition_report_id` | `VARCHAR` | No | — | FK → `condition_reports`.`id` |
| `display_name` | `VARCHAR` | No | — | — |
| `normalized_name` | `VARCHAR` | No | — | — |
| `sort_order` | `INTEGER` | No | — | — |
| `notes` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `condition_areas_report_name` (`condition_report_id`, `normalized_name`)
- **Check constraints:** `sort_order >= 0`

### `condition_observations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `condition_area_id` | `VARCHAR` | No | — | FK → `condition_areas`.`id` |
| `item_name` | `VARCHAR` | No | — | — |
| `normalized_name` | `VARCHAR` | No | — | — |
| `condition_state` | `VARCHAR` | No | — | — |
| `cleanliness_state` | `VARCHAR` | Yes | — | — |
| `observed_on` | `VARCHAR` | No | — | — |
| `is_completed` | `BOOLEAN` | No | — | — |
| `completed_at` | `VARCHAR` | Yes | — | — |
| `notes` | `VARCHAR` | Yes | — | — |
| `sort_order` | `INTEGER` | No | — | — |
| `prior_observation_id` | `VARCHAR` | Yes | — | FK → `condition_observations`.`id` |
| `use_prior_evidence` | `BOOLEAN` | No | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `condition_observations_area_name` (`condition_area_id`, `normalized_name`)
- **Check constraints:** `use_prior_evidence = 0 OR prior_observation_id IS NOT NULL`; `condition_state IN ('good','fair','poor','damaged','missing','not_tested','not_applicable')`; `cleanliness_state IS NULL OR cleanliness_state IN ('clean','needs_cleaning','not_assessed')`; `sort_order >= 0`; `(is_completed = 1 AND completed_at IS NOT NULL) OR (is_completed = 0 AND completed_at IS NULL)`

### `condition_comparisons`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `lease_id` | `VARCHAR` | No | — | FK → `leases`.`id` |
| `pre_report_id` | `VARCHAR` | No | — | FK → `condition_reports`.`id` |
| `post_report_id` | `VARCHAR` | No | — | FK → `condition_reports`.`id` |
| `pre_observation_id` | `VARCHAR` | Yes | — | FK → `condition_observations`.`id` |
| `post_observation_id` | `VARCHAR` | Yes | — | FK → `condition_observations`.`id` |
| `comparison_state` | `VARCHAR` | No | — | — |
| `operator_notes` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `superseded_at` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `condition_comparisons_post_once_per_pair` (`pre_report_id`, `post_report_id`, `post_observation_id`) `WHERE post_observation_id IS NOT NULL AND superseded_at IS NULL`; INDEX `condition_comparisons_lease` (`lease_id`); UNIQUE INDEX `condition_comparisons_pre_once_per_pair` (`pre_report_id`, `post_report_id`, `pre_observation_id`) `WHERE pre_observation_id IS NOT NULL AND superseded_at IS NULL`
- **Check constraints:** `comparison_state IN ('unchanged','improved','normal_wear','possible_tenant_damage','maintenance_needed','not_comparable')`; `pre_observation_id IS NOT NULL OR post_observation_id IS NOT NULL`; `comparison_state NOT IN ('possible_tenant_damage','not_comparable') OR length(trim(operator_notes)) > 0`

### `condition_report_acknowledgments`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `condition_report_id` | `VARCHAR` | No | — | FK → `condition_reports`.`id` |
| `lease_participant_id` | `VARCHAR` | No | — | FK → `lease_participants`.`id` |
| `status` | `VARCHAR` | No | — | — |
| `acknowledged_on` | `VARCHAR` | Yes | — | — |
| `notes` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `condition_ack_report_participant` (`condition_report_id`, `lease_participant_id`)
- **Check constraints:** `status IN ('acknowledged','disputed','declined','not_requested','pending')`

### `inspection_command_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `idempotency_key` | `VARCHAR` | No | — | — |
| `action` | `VARCHAR` | No | — | — |
| `request_json` | `VARCHAR` | No | — | — |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `lease_id` | `VARCHAR` | Yes | — | FK → `leases`.`id` |
| `template_id` | `VARCHAR` | Yes | — | FK → `condition_checklist_templates`.`id` |
| `revision` | `INTEGER` | No | — | — |
| `result_json` | `VARCHAR` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `inspection_commands_template_revision` (`template_id`, `revision`); UNIQUE INDEX `inspection_commands_key` (`idempotency_key`); UNIQUE INDEX `inspection_commands_lease_revision` (`lease_id`, `revision`)
- **Check constraints:** `(lease_id IS NULL) != (template_id IS NULL)`; `typeof(revision) = 'integer' AND revision > 0`; `length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`; `json_valid(request_json) AND json_valid(result_json)`; `action IN ('report.create','report.patch','report.areas','report.acknowledge','report.finalize','report.abandon','comparison.review','evidence.attach','template.create','template.patch')`
- **Triggers:** `epm_closed_inspection_command_operations`, `inspection_commands_no_delete`, `inspection_commands_no_replace`, `inspection_commands_no_update`
