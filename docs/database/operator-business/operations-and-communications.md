# Operator business database — Maintenance, tasks, owner concerns and communications

[Operator business index](../operator-business.md) · [Database schema master](../overview.md) · [Schema resource ownership](../schema-resources.md)

Part of the Operator business SQLite schema dictionary ([`0001_initial_schema.py`](../../../application/database/sqlite-migrations/versions/0001_initial_schema.py), 21 tables in this domain). Owning guides: [Maintenance](../../modules/maintenance.md) · [Tasks](../../modules/tasks.md) · [Owner management](../../modules/owner-management.md) · [Communications](../../modules/communications.md).

In this guide: [Entity-relationship diagram](#entity-relationship-diagram) · [`maintenance_issues`](#maintenance_issues) · [`maintenance_cost_contexts`](#maintenance_cost_contexts) · [`maintenance_quotes`](#maintenance_quotes) · [`maintenance_assignments`](#maintenance_assignments) · [`maintenance_appointments`](#maintenance_appointments) · [`maintenance_work_journal_entries`](#maintenance_work_journal_entries) · [`maintenance_issue_expense_links`](#maintenance_issue_expense_links) · [`maintenance_command_receipts`](#maintenance_command_receipts) · [`maintenance_follow_up_operations`](#maintenance_follow_up_operations) · [`tasks`](#tasks) · [`task_reminders`](#task_reminders) · [`task_creation_operations`](#task_creation_operations) · [`task_mutation_operations`](#task_mutation_operations) · [`task_waiting_operations`](#task_waiting_operations) · [`owner_concerns`](#owner_concerns) · [`owner_concern_command_operations`](#owner_concern_command_operations) · [`owner_concern_follow_up_operations`](#owner_concern_follow_up_operations) · [`communications`](#communications) · [`communication_participants`](#communication_participants) · [`communication_links`](#communication_links) · [`communication_operations`](#communication_operations)

## Entity-relationship diagram

```mermaid
erDiagram
    PARTIES o|--o{ MAINTENANCE_ISSUES : reporter_party_id
    CONDITION_OBSERVATIONS o|--o{ MAINTENANCE_ISSUES : inspection_observation_id
    SPACES o|--o{ MAINTENANCE_ISSUES : space_id
    PROPERTIES ||--o{ MAINTENANCE_ISSUES : property_id
    MAINTENANCE_COST_CONTEXTS o|--o| MAINTENANCE_COST_CONTEXTS : replaces_cost_context_id
    MAINTENANCE_ISSUES ||--o{ MAINTENANCE_COST_CONTEXTS : issue_id
    MAINTENANCE_QUOTES o|--o| MAINTENANCE_QUOTES : replaces_quote_id
    PARTIES ||--o{ MAINTENANCE_QUOTES : provider_party_id
    MAINTENANCE_ISSUES ||--o{ MAINTENANCE_QUOTES : issue_id
    MAINTENANCE_ASSIGNMENTS o|--o| MAINTENANCE_ASSIGNMENTS : replaces_assignment_id
    MAINTENANCE_QUOTES o|--o{ MAINTENANCE_ASSIGNMENTS : quote_id
    PARTIES ||--o{ MAINTENANCE_ASSIGNMENTS : provider_party_id
    MAINTENANCE_ISSUES ||--o{ MAINTENANCE_ASSIGNMENTS : issue_id
    PARTIES o|--o{ MAINTENANCE_APPOINTMENTS : provider_party_id
    MAINTENANCE_ASSIGNMENTS o|--o{ MAINTENANCE_APPOINTMENTS : assignment_id
    MAINTENANCE_ISSUES ||--o{ MAINTENANCE_APPOINTMENTS : issue_id
    MAINTENANCE_WORK_JOURNAL_ENTRIES o|--o| MAINTENANCE_WORK_JOURNAL_ENTRIES : corrects_entry_id
    MAINTENANCE_ASSIGNMENTS o|--o{ MAINTENANCE_WORK_JOURNAL_ENTRIES : assignment_id
    MAINTENANCE_ISSUES ||--o{ MAINTENANCE_WORK_JOURNAL_ENTRIES : issue_id
    EXPENSES ||--o{ MAINTENANCE_ISSUE_EXPENSE_LINKS : expense_id
    MAINTENANCE_ISSUES ||--o{ MAINTENANCE_ISSUE_EXPENSE_LINKS : issue_id
    MAINTENANCE_ISSUES ||--o{ MAINTENANCE_COMMAND_RECEIPTS : issue_id
    TASKS ||--o{ MAINTENANCE_FOLLOW_UP_OPERATIONS : task_id
    MAINTENANCE_ISSUES ||--o{ MAINTENANCE_FOLLOW_UP_OPERATIONS : issue_id
    TASKS ||--o{ TASK_REMINDERS : task_id
    TASKS ||--o| TASK_CREATION_OPERATIONS : task_id
    TASKS ||--o{ TASK_MUTATION_OPERATIONS : task_id
    TASKS ||--o{ TASK_WAITING_OPERATIONS : task_id
    OWNER_CONCERNS o|--o| OWNER_CONCERNS : replaces_concern_id
    COMMUNICATIONS o|--o{ OWNER_CONCERNS : originating_communication_id
    PARTIES o|--o{ OWNER_CONCERNS : tenant_party_id
    LEASES o|--o{ OWNER_CONCERNS : lease_id
    SPACES o|--o{ OWNER_CONCERNS : space_id
    PROPERTIES ||--o{ OWNER_CONCERNS : property_id
    PARTIES ||--o{ OWNER_CONCERNS : owner_party_id
    OWNER_CONCERNS ||--o{ OWNER_CONCERN_COMMAND_OPERATIONS : concern_id
    TASKS ||--o{ OWNER_CONCERN_FOLLOW_UP_OPERATIONS : task_id
    OWNER_CONCERNS ||--o{ OWNER_CONCERN_FOLLOW_UP_OPERATIONS : concern_id
    COMMUNICATIONS o|--o| COMMUNICATIONS : superseded_by_communication_id
    COMMUNICATIONS o|--o| COMMUNICATIONS : supersedes_communication_id
    PARTY_CONTACT_METHODS o|--o{ COMMUNICATION_PARTICIPANTS : party_contact_method_id
    PARTIES ||--o{ COMMUNICATION_PARTICIPANTS : party_id
    COMMUNICATIONS ||--o{ COMMUNICATION_PARTICIPANTS : communication_id
    COMMUNICATIONS ||--o{ COMMUNICATION_LINKS : communication_id
    TASKS o|--o{ COMMUNICATION_OPERATIONS : follow_up_task_id
    COMMUNICATIONS o|--o{ COMMUNICATION_OPERATIONS : result_communication_id
    COMMUNICATIONS o|--o{ COMMUNICATION_OPERATIONS : target_communication_id
```

## Tables

### `maintenance_issues`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `revision` | `INTEGER` | No | `'1'` | — |
| `property_id` | `VARCHAR` | No | — | FK → [`properties`](portfolio-and-directory.md#properties).`id` |
| `space_id` | `VARCHAR` | Yes | — | FK → [`spaces`](portfolio-and-directory.md#spaces).`id` |
| `inspection_observation_id` | `VARCHAR` | Yes | — | FK → [`condition_observations`](leases-and-inspections.md#condition_observations).`id` |
| `summary` | `VARCHAR` | No | — | — |
| `description` | `VARCHAR` | No | — | — |
| `category` | `VARCHAR` | No | — | — |
| `category_detail` | `VARCHAR` | Yes | — | — |
| `priority` | `VARCHAR` | No | — | — |
| `status` | `VARCHAR` | No | — | — |
| `reported_at_utc` | `VARCHAR` | No | — | — |
| `reported_timezone` | `VARCHAR` | No | — | — |
| `reporter_role` | `VARCHAR` | No | — | — |
| `reporter_subject_kind` | `VARCHAR` | No | — | — |
| `reporter_party_id` | `VARCHAR` | Yes | — | FK → [`parties`](portfolio-and-directory.md#parties).`id` |
| `reporter_display_name_snapshot` | `VARCHAR` | No | — | — |
| `resolution_summary` | `VARCHAR` | Yes | — | — |
| `resolved_at` | `VARCHAR` | Yes | — | — |
| `cancellation_reason` | `VARCHAR` | Yes | — | — |
| `cancelled_at` | `VARCHAR` | Yes | — | — |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `maintenance_issues_status_priority_reported` (`status`, `priority`, `reported_at_utc`); INDEX `maintenance_issues_property_status` (`property_id`, `status`, `reported_at_utc`); INDEX `ix_maintenance_issues_inspection_observation_id` (`inspection_observation_id`); INDEX `maintenance_issues_reporter_party_reported` (`reporter_party_id`, `reported_at_utc`); INDEX `maintenance_issues_reporter_role_status_reported` (`reporter_role`, `status`, `reported_at_utc`)
- **Check constraints:** `typeof(revision)='integer' AND revision >= 1`; `category IN ('plumbing','electrical','heating_cooling','appliance','structural','safety_security','pest','exterior_grounds','cleaning','other')`; `priority IN ('low','normal','high','urgent')`; `status IN ('open','in_progress','resolved','cancelled')`; `reporter_role IN ('owner','tenant','manager','staff')`; `reporter_subject_kind IN ('party','local_operator')`; `(reporter_subject_kind='party' AND reporter_party_id IS NOT NULL) OR (reporter_subject_kind='local_operator' AND reporter_party_id IS NULL)`; `(reporter_role IN ('manager','staff') AND reporter_subject_kind='local_operator') OR (reporter_role='tenant' AND reporter_subject_kind='party') OR reporter_role='owner'`; `length(trim(reporter_display_name_snapshot)) BETWEEN 1 AND 240`; `(category='other' AND category_detail IS NOT NULL) OR (category!='other' AND category_detail IS NULL)`; `(status='resolved' AND resolution_summary IS NOT NULL AND resolved_at IS NOT NULL AND cancellation_reason IS NULL AND cancelled_at IS NULL) OR (status='cancelled' AND cancellation_reason IS NOT NULL AND cancelled_at IS NOT NULL AND resolution_summary IS NULL AND resolved_at IS NULL) OR (status IN ('open','in_progress') AND resolution_summary IS NULL AND resolved_at IS NULL AND cancelled_at IS NULL AND cancellation_reason IS NULL)`
- **Triggers:** `epm_closed_maintenance_issues`

### `maintenance_cost_contexts`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `issue_id` | `VARCHAR` | No | — | FK → `maintenance_issues`.`id` |
| `context_kind` | `VARCHAR` | No | — | — |
| `label` | `VARCHAR` | No | — | — |
| `amount_minor` | `INTEGER` | No | — | — |
| `currency_code` | `VARCHAR` | No | — | — |
| `observed_on` | `VARCHAR` | No | — | — |
| `source_note` | `VARCHAR` | Yes | — | — |
| `replaces_cost_context_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `maintenance_cost_contexts`.`id` |
| `voided_at` | `VARCHAR` | Yes | — | — |
| `void_reason` | `VARCHAR` | Yes | — | — |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `maintenance_cost_contexts_issue` (`issue_id`, `context_kind`, `observed_on`)
- **Check constraints:** `context_kind IN ('operator_estimate','work_reported')`; `typeof(amount_minor)='integer' AND amount_minor BETWEEN 1 AND 9999999999`; `currency_code='USD'`; `replaces_cost_context_id IS NULL OR replaces_cost_context_id != id`; `(voided_at IS NULL AND void_reason IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL)`
- **Triggers:** `epm_closed_maintenance_cost_contexts`

### `maintenance_quotes`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `issue_id` | `VARCHAR` | No | — | FK → `maintenance_issues`.`id` |
| `provider_party_id` | `VARCHAR` | No | — | FK → [`parties`](portfolio-and-directory.md#parties).`id` |
| `provider_display_name_snapshot` | `VARCHAR` | No | — | — |
| `label` | `VARCHAR` | No | — | — |
| `scope_summary` | `VARCHAR` | No | — | — |
| `amount_minor` | `INTEGER` | No | — | — |
| `currency_code` | `VARCHAR` | No | — | — |
| `received_on` | `VARCHAR` | No | — | — |
| `valid_through` | `VARCHAR` | Yes | — | — |
| `earliest_work_start_on` | `VARCHAR` | Yes | — | — |
| `estimated_work_finish_on` | `VARCHAR` | Yes | — | — |
| `terms_notes` | `VARCHAR` | Yes | — | — |
| `replaces_quote_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `maintenance_quotes`.`id` |
| `withdrawn_at` | `VARCHAR` | Yes | — | — |
| `withdrawal_reason` | `VARCHAR` | Yes | — | — |
| `declined_at` | `VARCHAR` | Yes | — | — |
| `decline_reason` | `VARCHAR` | Yes | — | — |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `maintenance_quotes_issue` (`issue_id`, `withdrawn_at`, `received_on`); INDEX `maintenance_quotes_provider` (`provider_party_id`, `created_at`)
- **Check constraints:** `typeof(amount_minor)='integer' AND amount_minor BETWEEN 1 AND 9999999999`; `currency_code='USD'`; `length(trim(provider_display_name_snapshot)) BETWEEN 1 AND 240`; `length(trim(label)) BETWEEN 1 AND 200`; `length(trim(scope_summary)) BETWEEN 1 AND 4000`; `valid_through IS NULL OR valid_through >= received_on`; `(earliest_work_start_on IS NULL AND estimated_work_finish_on IS NULL) OR (earliest_work_start_on IS NOT NULL AND estimated_work_finish_on IS NOT NULL AND estimated_work_finish_on >= earliest_work_start_on)`; `replaces_quote_id IS NULL OR replaces_quote_id != id`; `(withdrawn_at IS NULL AND withdrawal_reason IS NULL) OR (withdrawn_at IS NOT NULL AND withdrawal_reason IS NOT NULL)`; `(declined_at IS NULL AND decline_reason IS NULL) OR (declined_at IS NOT NULL AND decline_reason IS NOT NULL)`; `NOT (withdrawn_at IS NOT NULL AND declined_at IS NOT NULL)`
- **Triggers:** `epm_closed_maintenance_quotes`

### `maintenance_assignments`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `issue_id` | `VARCHAR` | No | — | FK → `maintenance_issues`.`id` |
| `provider_party_id` | `VARCHAR` | No | — | FK → [`parties`](portfolio-and-directory.md#parties).`id` |
| `provider_display_name_snapshot` | `VARCHAR` | No | — | — |
| `quote_id` | `VARCHAR` | Yes | — | FK → `maintenance_quotes`.`id` |
| `provider_selection_status_snapshot` | `VARCHAR` | No | — | — |
| `selection_reason` | `VARCHAR` | Yes | — | — |
| `avoid_override_reason` | `VARCHAR` | Yes | — | — |
| `instructions` | `VARCHAR` | Yes | — | — |
| `replaces_assignment_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `maintenance_assignments`.`id` |
| `assigned_at` | `VARCHAR` | No | — | — |
| `ended_at` | `VARCHAR` | Yes | — | — |
| `end_reason` | `VARCHAR` | Yes | — | — |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_fingerprint` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `maintenance_assignments_issue` (`issue_id`, `assigned_at`); UNIQUE INDEX `maintenance_assignments_one_current` (`issue_id`) `WHERE ended_at IS NULL`; INDEX `maintenance_assignments_provider` (`provider_party_id`, `assigned_at`)
- **Check constraints:** `length(trim(provider_display_name_snapshot)) BETWEEN 1 AND 240`; `provider_selection_status_snapshot IN ('neutral','preferred','avoid')`; `(quote_id IS NULL AND selection_reason IS NOT NULL) OR quote_id IS NOT NULL`; `(provider_selection_status_snapshot='avoid' AND avoid_override_reason IS NOT NULL) OR (provider_selection_status_snapshot!='avoid' AND avoid_override_reason IS NULL)`; `replaces_assignment_id IS NULL OR replaces_assignment_id != id`; `(ended_at IS NULL AND end_reason IS NULL) OR (ended_at IS NOT NULL AND end_reason IS NOT NULL)`
- **Triggers:** `epm_closed_maintenance_assignments`

### `maintenance_appointments`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `issue_id` | `VARCHAR` | No | — | FK → `maintenance_issues`.`id` |
| `assignment_id` | `VARCHAR` | Yes | — | FK → `maintenance_assignments`.`id` |
| `provider_party_id` | `VARCHAR` | Yes | — | FK → [`parties`](portfolio-and-directory.md#parties).`id` |
| `starts_at_utc` | `VARCHAR` | No | — | — |
| `ends_at_utc` | `VARCHAR` | Yes | — | — |
| `scheduled_timezone` | `VARCHAR` | No | — | — |
| `purpose` | `VARCHAR` | No | — | — |
| `instructions` | `VARCHAR` | Yes | — | — |
| `entry_notice_sent_at` | `VARCHAR` | Yes | — | — |
| `entry_notice_method` | `VARCHAR` | Yes | — | — |
| `entry_notice_notes` | `VARCHAR` | Yes | — | — |
| `status` | `VARCHAR` | No | — | — |
| `completed_at` | `VARCHAR` | Yes | — | — |
| `outcome_note` | `VARCHAR` | Yes | — | — |
| `cancelled_at` | `VARCHAR` | Yes | — | — |
| `cancellation_reason` | `VARCHAR` | Yes | — | — |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `maintenance_appointments_issue_start` (`issue_id`, `starts_at_utc`)
- **Check constraints:** `ends_at_utc IS NULL OR ends_at_utc > starts_at_utc`; `entry_notice_method IS NULL OR entry_notice_method IN ('email','sms','phone','written','in_person','portal','other')`; `entry_notice_method IS NULL OR entry_notice_sent_at IS NOT NULL`; `status IN ('scheduled','completed','cancelled')`; `(status='scheduled' AND completed_at IS NULL AND outcome_note IS NULL AND cancelled_at IS NULL AND cancellation_reason IS NULL) OR (status='completed' AND completed_at IS NOT NULL AND cancelled_at IS NULL AND cancellation_reason IS NULL) OR (status='cancelled' AND completed_at IS NULL AND outcome_note IS NULL AND cancelled_at IS NOT NULL AND cancellation_reason IS NOT NULL)`
- **Triggers:** `epm_closed_maintenance_appointments`

### `maintenance_work_journal_entries`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `issue_id` | `VARCHAR` | No | — | FK → `maintenance_issues`.`id` |
| `assignment_id` | `VARCHAR` | Yes | — | FK → `maintenance_assignments`.`id` |
| `entry_kind` | `VARCHAR` | No | — | — |
| `corrected_entry_kind` | `VARCHAR` | Yes | — | — |
| `source_kind` | `VARCHAR` | No | — | — |
| `occurred_at_utc` | `VARCHAR` | No | — | — |
| `occurred_timezone` | `VARCHAR` | No | — | — |
| `summary` | `VARCHAR` | No | — | — |
| `detail` | `VARCHAR` | Yes | — | — |
| `outcome_status` | `VARCHAR` | Yes | — | — |
| `outcome_summary` | `VARCHAR` | Yes | — | — |
| `follow_up_required` | `INTEGER` | Yes | — | — |
| `operator_verified` | `INTEGER` | Yes | — | — |
| `corrects_entry_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `maintenance_work_journal_entries`.`id` |
| `correction_reason` | `VARCHAR` | Yes | — | — |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `recorded_at_utc` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `maintenance_work_journal_assignment_time` (`assignment_id`, `occurred_at_utc`); INDEX `maintenance_work_journal_issue_time` (`issue_id`, `occurred_at_utc`, `recorded_at_utc`, `id`)
- **Check constraints:** `entry_kind IN ('work_started','progress_update','work_blocked','work_completed','general_note','correction')`; `corrected_entry_kind IS NULL OR corrected_entry_kind IN ('work_started','progress_update','work_blocked','work_completed','general_note')`; `source_kind IN ('operator_observation','provider_report','other_report')`; `source_kind != 'provider_report' OR assignment_id IS NOT NULL`; `outcome_status IS NULL OR outcome_status IN ('completed','partially_completed','unsuccessful')`; `(entry_kind='correction' AND corrected_entry_kind IS NOT NULL AND corrects_entry_id IS NOT NULL AND correction_reason IS NOT NULL AND length(trim(correction_reason)) BETWEEN 1 AND 1000) OR (entry_kind!='correction' AND corrected_entry_kind IS NULL AND corrects_entry_id IS NULL AND correction_reason IS NULL)`; `corrects_entry_id IS NULL OR corrects_entry_id != id`; `((entry_kind='work_completed' OR (entry_kind='correction' AND corrected_entry_kind='work_completed')) AND outcome_status IS NOT NULL AND outcome_summary IS NOT NULL AND length(trim(outcome_summary)) BETWEEN 1 AND 4000 AND follow_up_required IN (0,1) AND operator_verified IN (0,1)) OR ((entry_kind!='work_completed' AND NOT (entry_kind='correction' AND corrected_entry_kind='work_completed')) AND outcome_status IS NULL AND outcome_summary IS NULL AND follow_up_required IS NULL AND operator_verified IS NULL)`; `length(trim(summary)) BETWEEN 1 AND 240`; `detail IS NULL OR length(trim(detail)) BETWEEN 1 AND 4000`
- **Triggers:** `epm_closed_maintenance_work_journal_entries`, `maintenance_work_journal_entries_no_delete`, `maintenance_work_journal_entries_no_update`

### `maintenance_issue_expense_links`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `issue_id` | `VARCHAR` | No | — | FK → `maintenance_issues`.`id` |
| `expense_id` | `VARCHAR` | No | — | FK → [`expenses`](finance-deposits-and-expenses.md#expenses).`id` |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `archived_at` | `VARCHAR` | Yes | — | — |
| `archive_reason` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `maintenance_expense_one_active` (`expense_id`) `WHERE archived_at IS NULL`; INDEX `maintenance_expense_issue` (`issue_id`, `archived_at`)
- **Check constraints:** `(archived_at IS NULL AND archive_reason IS NULL) OR (archived_at IS NOT NULL AND archive_reason IS NOT NULL)`
- **Triggers:** `epm_closed_maintenance_issue_expense_links`

### `maintenance_command_receipts`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `issue_id` | `VARCHAR` | No | — | FK → `maintenance_issues`.`id` |
| `action` | `VARCHAR` | No | — | — |
| `target_kind` | `VARCHAR` | No | — | — |
| `target_id` | `VARCHAR` | Yes | — | — |
| `expected_revision` | `INTEGER` | No | — | — |
| `revision` | `INTEGER` | No | — | — |
| `effective` | `INTEGER` | No | — | — |
| `request_payload` | `VARCHAR` | No | — | — |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `response_payload` | `VARCHAR` | No | — | — |
| `response_fingerprint` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `maintenance_receipts_effective_revision` (`issue_id`, `revision`) `WHERE effective=1`; INDEX `maintenance_receipts_issue_revision` (`issue_id`, `revision`)
- **Check constraints:** `typeof(expected_revision)='integer' AND expected_revision >= 0`; `typeof(revision)='integer' AND revision >= 1`; `typeof(effective)='integer' AND effective IN (0,1)`; `revision = expected_revision + effective`; `target_kind IN ('issue','appointment','cost_context','expense_link','quote','assignment')`; `(action='create_issue' AND target_id IS NULL AND expected_revision=0 AND effective=1) OR (action!='create_issue' AND target_id IS NOT NULL AND expected_revision>=1)`; `json_valid(request_payload) AND json_type(request_payload)='object'`; `json_valid(response_payload) AND json_type(response_payload)='object'`; `length(request_fingerprint)=64 AND length(response_fingerprint)=64`
- **Triggers:** `epm_closed_maintenance_command_receipts`, `maintenance_command_receipts_no_delete`, `maintenance_command_receipts_no_replace`, `maintenance_command_receipts_no_update`

### `maintenance_follow_up_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `idempotency_key` | `VARCHAR` | No | — | PK |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `issue_id` | `VARCHAR` | No | — | FK → `maintenance_issues`.`id` |
| `task_id` | `VARCHAR` | No | — | FK → `tasks`.`id` |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Triggers:** `epm_closed_maintenance_follow_up_operations`, `maintenance_follow_up_operations_no_delete`, `maintenance_follow_up_operations_no_update`

### `tasks`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `deleted_at_utc` | `VARCHAR` | Yes | — | — |
| `id` | `VARCHAR` | No | — | PK |
| `title` | `VARCHAR` | No | — | — |
| `notes` | `VARCHAR` | Yes | — | — |
| `status` | `VARCHAR` | No | — | — |
| `priority` | `VARCHAR` | No | — | — |
| `due_at_utc` | `VARCHAR` | Yes | — | — |
| `due_timezone` | `VARCHAR` | Yes | — | — |
| `is_all_day` | `INTEGER` | No | — | — |
| `completed_at_utc` | `VARCHAR` | Yes | — | — |
| `cancelled_at_utc` | `VARCHAR` | Yes | — | — |
| `outcome_note` | `VARCHAR` | Yes | — | — |
| `related_entity_type` | `VARCHAR` | Yes | — | — |
| `related_entity_id` | `VARCHAR` | Yes | — | — |
| `related_label` | `VARCHAR` | Yes | — | — |
| `created_at_utc` | `VARCHAR` | No | — | — |
| `updated_at_utc` | `VARCHAR` | No | — | — |
| `revision` | `INTEGER` | No | `'1'` | — |
| `waiting_for_kind` | `VARCHAR` | Yes | — | — |
| `waiting_for_label` | `VARCHAR` | Yes | — | — |
| `follow_up_at_utc` | `VARCHAR` | Yes | — | — |
| `follow_up_timezone` | `VARCHAR` | Yes | — | — |
| `waiting_set_at_utc` | `VARCHAR` | Yes | — | — |
| `waiting_cleared_at_utc` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** INDEX `tasks_waiting_follow_up` (`status`, `waiting_for_kind`, `follow_up_at_utc`); INDEX `tasks_related_record` (`related_entity_type`, `related_entity_id`); INDEX `tasks_status_due` (`status`, `due_at_utc`)
- **Check constraints:** `status IN ('open', 'in_progress', 'completed', 'cancelled')`; `priority IN ('low', 'normal', 'high', 'urgent')`; `is_all_day IN (0, 1)`; `typeof(revision) = 'integer' AND revision >= 1`; `deleted_at_utc IS NULL OR (status = 'open' AND waiting_for_kind IS NULL)`; `waiting_for_kind IS NULL OR waiting_for_kind IN ('person','organization','event','other')`; `(waiting_for_kind IS NULL AND waiting_for_label IS NULL AND waiting_set_at_utc IS NULL) OR (waiting_for_kind IS NOT NULL AND waiting_for_label IS NOT NULL AND waiting_set_at_utc IS NOT NULL AND waiting_cleared_at_utc IS NULL)`; `waiting_for_label IS NULL OR (length(waiting_for_label) BETWEEN 1 AND 255 AND waiting_for_label = trim(waiting_for_label))`; `(follow_up_at_utc IS NULL AND follow_up_timezone IS NULL) OR (follow_up_at_utc IS NOT NULL AND follow_up_timezone IS NOT NULL AND waiting_for_kind IS NOT NULL)`; `status IN ('open','in_progress') OR waiting_for_kind IS NULL`

### `task_reminders`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `task_id` | `VARCHAR` | No | — | FK → `tasks`.`id` |
| `remind_at_utc` | `VARCHAR` | No | — | — |
| `status` | `VARCHAR` | No | — | — |
| `acknowledged_at_utc` | `VARCHAR` | Yes | — | — |
| `dismissed_at_utc` | `VARCHAR` | Yes | — | — |
| `created_at_utc` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `task_reminders_status_time` (`status`, `remind_at_utc`)
- **Check constraints:** `status IN ('pending', 'acknowledged', 'dismissed')`

### `task_creation_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `task_id` | `VARCHAR` | No | — | UNIQUE; FK → `tasks`.`id` |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `request_json` | `VARCHAR` | No | — | — |
| `result_json` | `VARCHAR` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at_utc` | `VARCHAR` | No | — | — |

- **Check constraints:** `length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`; `json_valid(request_json)`; `json_valid(result_json)`
- **Triggers:** `epm_closed_task_creation_operations`, `task_creation_operations_no_delete`, `task_creation_operations_no_update`

### `task_mutation_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `task_id` | `VARCHAR` | No | — | FK → `tasks`.`id` |
| `action` | `VARCHAR` | No | — | — |
| `expected_revision` | `INTEGER` | No | — | — |
| `resulting_revision` | `INTEGER` | No | — | — |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `request_json` | `VARCHAR` | No | — | — |
| `result_json` | `VARCHAR` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at_utc` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `task_mutations_effective_revision` (`task_id`, `resulting_revision`) `WHERE resulting_revision > expected_revision`
- **Check constraints:** `action IN ('start','reopen','complete','cancel','add_reminder','acknowledge','dismiss','edit','delete')`; `typeof(expected_revision) = 'integer' AND expected_revision >= 1`; `typeof(resulting_revision) = 'integer' AND resulting_revision IN (expected_revision, expected_revision + 1) AND (action = 'edit' OR resulting_revision = expected_revision + 1)`; `length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`; `json_valid(request_json)`; `json_valid(result_json)`
- **Triggers:** `epm_closed_task_mutation_operations`, `task_mutation_operations_no_delete`, `task_mutation_operations_no_replace`, `task_mutation_operations_no_update`

### `task_waiting_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `task_id` | `VARCHAR` | No | — | FK → `tasks`.`id` |
| `action` | `VARCHAR` | No | — | — |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `expected_revision` | `INTEGER` | No | — | — |
| `resulting_revision` | `INTEGER` | No | — | — |
| `result_json` | `VARCHAR` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at_utc` | `VARCHAR` | No | — | — |
| `request_json` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `task_waiting_operations_task` (`task_id`, `created_at_utc`)
- **Check constraints:** `action IN ('set','clear','reschedule')`; `typeof(expected_revision) = 'integer' AND expected_revision >= 1`; `typeof(resulting_revision) = 'integer' AND resulting_revision IN (expected_revision, expected_revision + 1)`; `length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`; `json_valid(result_json)`; `json_valid(request_json)`
- **Triggers:** `epm_closed_task_waiting_operations`, `task_waiting_operations_no_delete`, `task_waiting_operations_no_update`

### `owner_concerns`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `owner_party_id` | `VARCHAR` | No | — | FK → [`parties`](portfolio-and-directory.md#parties).`id` |
| `owner_display_name_snapshot` | `VARCHAR` | No | — | — |
| `property_id` | `VARCHAR` | No | — | FK → [`properties`](portfolio-and-directory.md#properties).`id` |
| `property_display_name_snapshot` | `VARCHAR` | No | — | — |
| `space_id` | `VARCHAR` | Yes | — | FK → [`spaces`](portfolio-and-directory.md#spaces).`id` |
| `space_display_name_snapshot` | `VARCHAR` | Yes | — | — |
| `lease_id` | `VARCHAR` | Yes | — | FK → [`leases`](leases-and-inspections.md#leases).`id` |
| `lease_display_snapshot` | `VARCHAR` | Yes | — | — |
| `tenant_party_id` | `VARCHAR` | Yes | — | FK → [`parties`](portfolio-and-directory.md#parties).`id` |
| `tenant_display_name_snapshot` | `VARCHAR` | Yes | — | — |
| `originating_communication_id` | `VARCHAR` | Yes | — | FK → `communications`.`id` |
| `concern_type` | `VARCHAR` | No | — | — |
| `summary` | `VARCHAR` | No | — | — |
| `description` | `VARCHAR` | No | — | — |
| `priority` | `VARCHAR` | No | — | — |
| `status` | `VARCHAR` | No | — | — |
| `raised_at_utc` | `VARCHAR` | No | — | — |
| `property_timezone_snapshot` | `VARCHAR` | No | — | — |
| `recorded_at_utc` | `VARCHAR` | No | — | — |
| `updated_at_utc` | `VARCHAR` | No | — | — |
| `resolved_at_utc` | `VARCHAR` | Yes | — | — |
| `resolution_summary` | `VARCHAR` | Yes | — | — |
| `dismissed_at_utc` | `VARCHAR` | Yes | — | — |
| `dismissal_reason` | `VARCHAR` | Yes | — | — |
| `replaces_concern_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `owner_concerns`.`id` |
| `observed_occupancy_status` | `VARCHAR` | Yes | — | — |
| `observed_availability_status` | `VARCHAR` | Yes | — | — |
| `observed_available_on` | `VARCHAR` | Yes | — | — |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `revision` | `INTEGER` | No | `'1'` | — |

- **Indexes & uniqueness:** INDEX `owner_concerns_space_status` (`space_id`, `status`); INDEX `owner_concerns_owner_status_raised` (`owner_party_id`, `status`, `raised_at_utc`); INDEX `owner_concerns_type_status` (`concern_type`, `status`); INDEX `owner_concerns_lease_status` (`lease_id`, `status`); INDEX `owner_concerns_tenant_status` (`tenant_party_id`, `status`); INDEX `owner_concerns_property_status_raised` (`property_id`, `status`, `raised_at_utc`); INDEX `owner_concerns_status_priority_raised` (`status`, `priority`, `raised_at_utc`, `id`)
- **Check constraints:** `typeof(revision)='integer' AND revision>=1`; `concern_type IN ('general_rental','lease','tenant','vacancy')`; `priority IN ('low','normal','high','urgent')`; `status IN ('open','in_progress','resolved','dismissed')`; `length(trim(owner_display_name_snapshot)) BETWEEN 1 AND 240 AND length(trim(property_display_name_snapshot)) BETWEEN 1 AND 240`; `length(trim(summary)) BETWEEN 1 AND 240 AND length(trim(description)) BETWEEN 1 AND 10000`; `(space_id IS NULL AND space_display_name_snapshot IS NULL) OR (space_id IS NOT NULL AND space_display_name_snapshot IS NOT NULL AND length(trim(space_display_name_snapshot)) BETWEEN 1 AND 240)`; `(lease_id IS NULL AND lease_display_snapshot IS NULL) OR (lease_id IS NOT NULL AND lease_display_snapshot IS NOT NULL AND length(trim(lease_display_snapshot)) BETWEEN 1 AND 240)`; `(tenant_party_id IS NULL AND tenant_display_name_snapshot IS NULL) OR (tenant_party_id IS NOT NULL AND tenant_display_name_snapshot IS NOT NULL AND length(trim(tenant_display_name_snapshot)) BETWEEN 1 AND 240)`; `(concern_type IN ('lease','tenant','vacancy') AND space_id IS NOT NULL) OR (concern_type='general_rental')`; `(concern_type IN ('lease','tenant') AND lease_id IS NOT NULL) OR (concern_type NOT IN ('lease','tenant'))`; `(concern_type='tenant' AND tenant_party_id IS NOT NULL) OR (concern_type!='tenant')`; `(status='resolved' AND resolved_at_utc IS NOT NULL AND resolution_summary IS NOT NULL AND length(trim(resolution_summary)) BETWEEN 1 AND 4000 AND dismissed_at_utc IS NULL AND dismissal_reason IS NULL) OR (status='dismissed' AND dismissed_at_utc IS NOT NULL AND dismissal_reason IS NOT NULL AND length(trim(dismissal_reason)) BETWEEN 1 AND 4000 AND resolved_at_utc IS NULL AND resolution_summary IS NULL) OR (status IN ('open','in_progress') AND resolved_at_utc IS NULL AND resolution_summary IS NULL AND dismissed_at_utc IS NULL AND dismissal_reason IS NULL)`; `replaces_concern_id IS NULL OR replaces_concern_id != id`; `length(request_fingerprint)=64 AND lower(request_fingerprint) NOT GLOB '*[^0-9a-f]*'`; `(concern_type='vacancy' AND observed_occupancy_status IN ('occupied','vacant','unknown') AND observed_availability_status IN ('available_now','available_on','not_available','unknown') AND ((observed_availability_status='available_on' AND observed_available_on IS NOT NULL AND length(observed_available_on)=10) OR (observed_availability_status!='available_on' AND observed_available_on IS NULL))) OR (concern_type!='vacancy' AND observed_occupancy_status IS NULL AND observed_availability_status IS NULL AND observed_available_on IS NULL)`
- **Triggers:** `epm_closed_owner_concerns`

### `owner_concern_command_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `concern_id` | `VARCHAR` | No | — | FK → `owner_concerns`.`id` |
| `action` | `VARCHAR` | No | — | — |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_json` | `VARCHAR` | No | — | — |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `expected_revision` | `INTEGER` | No | — | — |
| `resulting_revision` | `INTEGER` | No | — | — |
| `result_json` | `VARCHAR` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at_utc` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `owner_concern_commands_concern` (`concern_id`, `created_at_utc`)
- **Check constraints:** `action IN ('create','patch','in_progress','open','resolved','dismissed','follow_up')`; `typeof(expected_revision)='integer' AND ((action='create' AND expected_revision=0) OR (action!='create' AND expected_revision>=1))`; `typeof(resulting_revision)='integer' AND resulting_revision>=1 AND (resulting_revision=expected_revision+1 OR (action='patch' AND resulting_revision=expected_revision))`; `length(request_fingerprint)=64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`; `json_valid(request_json) AND json_type(request_json)='object' AND json_valid(result_json) AND json_type(result_json)='object'`; `length(id)=36 AND substr(id,9,1)='-' AND substr(id,14,1)='-' AND substr(id,19,1)='-' AND substr(id,24,1)='-' AND replace(lower(id),'-','') NOT GLOB '*[^0-9a-f]*'`; `length(concern_id)=36 AND substr(concern_id,9,1)='-' AND substr(concern_id,14,1)='-' AND substr(concern_id,19,1)='-' AND substr(concern_id,24,1)='-' AND replace(lower(concern_id),'-','') NOT GLOB '*[^0-9a-f]*'`; `length(idempotency_key)=36 AND substr(idempotency_key,9,1)='-' AND substr(idempotency_key,14,1)='-' AND substr(idempotency_key,19,1)='-' AND substr(idempotency_key,24,1)='-' AND replace(lower(idempotency_key),'-','') NOT GLOB '*[^0-9a-f]*'`; `length(correlation_id)=36 AND substr(correlation_id,9,1)='-' AND substr(correlation_id,14,1)='-' AND substr(correlation_id,19,1)='-' AND substr(correlation_id,24,1)='-' AND replace(lower(correlation_id),'-','') NOT GLOB '*[^0-9a-f]*'`; `length(created_at_utc) BETWEEN 25 AND 32 AND substr(created_at_utc,11,1)='T' AND substr(created_at_utc,-6)='+00:00'`
- **Triggers:** `epm_closed_owner_concern_command_operations`, `owner_concern_command_operations_no_delete`, `owner_concern_command_operations_no_replace`, `owner_concern_command_operations_no_update`

### `owner_concern_follow_up_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `concern_id` | `VARCHAR` | No | — | FK → `owner_concerns`.`id` |
| `task_id` | `VARCHAR` | No | — | FK → `tasks`.`id` |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at_utc` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `owner_concern_follow_up_operations_concern` (`concern_id`, `created_at_utc`)
- **Check constraints:** `length(request_fingerprint)=64 AND lower(request_fingerprint) NOT GLOB '*[^0-9a-f]*'`; `length(trim(created_at_utc)) BETWEEN 20 AND 40`
- **Triggers:** `epm_closed_owner_concern_follow_up_operations`, `owner_concern_follow_up_operations_no_delete`, `owner_concern_follow_up_operations_no_update`

### `communications`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `direction` | `VARCHAR` | No | — | — |
| `channel` | `VARCHAR` | No | — | — |
| `subject` | `VARCHAR` | No | — | — |
| `body` | `VARCHAR` | No | — | — |
| `occurred_at_utc` | `VARCHAR` | No | — | — |
| `occurred_timezone` | `VARCHAR` | No | — | — |
| `status` | `VARCHAR` | No | — | — |
| `recorded_at` | `VARCHAR` | Yes | — | — |
| `supersedes_communication_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `communications`.`id` |
| `superseded_by_communication_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `communications`.`id` |
| `correction_reason` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `revision` | `INTEGER` | No | — | — |

- **Indexes & uniqueness:** INDEX `communications_status_occurred` (`status`, `occurred_at_utc`, `id`); INDEX `communications_occurred` (`occurred_at_utc`, `id`)
- **Check constraints:** `revision >= 1`; `direction IN ('inbound','outbound','internal')`; `channel IN ('phone','email','sms','in_person','letter','other')`; `status IN ('draft','recorded','superseded','discarded')`; `length(trim(subject)) BETWEEN 1 AND 240`; `length(trim(body)) BETWEEN 1 AND 10000`; `length(trim(occurred_timezone)) > 0`; `(status IN ('draft','discarded') AND recorded_at IS NULL AND supersedes_communication_id IS NULL AND superseded_by_communication_id IS NULL AND correction_reason IS NULL) OR (status = 'recorded' AND recorded_at IS NOT NULL AND superseded_by_communication_id IS NULL AND ((supersedes_communication_id IS NULL AND correction_reason IS NULL) OR (supersedes_communication_id IS NOT NULL AND correction_reason IS NOT NULL AND length(trim(correction_reason)) BETWEEN 1 AND 1000))) OR (status = 'superseded' AND recorded_at IS NOT NULL AND superseded_by_communication_id IS NOT NULL AND ((supersedes_communication_id IS NULL AND correction_reason IS NULL) OR (supersedes_communication_id IS NOT NULL AND correction_reason IS NOT NULL AND length(trim(correction_reason)) BETWEEN 1 AND 1000)))`

### `communication_participants`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `communication_id` | `VARCHAR` | No | — | FK → `communications`.`id` |
| `party_id` | `VARCHAR` | No | — | FK → [`parties`](portfolio-and-directory.md#parties).`id` |
| `party_contact_method_id` | `VARCHAR` | Yes | — | FK → [`party_contact_methods`](portfolio-and-directory.md#party_contact_methods).`id` |
| `role` | `VARCHAR` | No | — | — |
| `party_display_name_snapshot` | `VARCHAR` | No | — | — |
| `contact_display_snapshot` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** INDEX `communication_participants_communication` (`communication_id`, `id`); INDEX `communication_participants_party` (`party_id`, `communication_id`)
- **Check constraints:** `role IN ('sender','recipient','reporter','other')`; `length(trim(party_display_name_snapshot)) > 0`

### `communication_links`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `communication_id` | `VARCHAR` | No | — | FK → `communications`.`id` |
| `entity_type` | `VARCHAR` | No | — | — |
| `entity_id` | `VARCHAR` | No | — | — |
| `property_timezone_snapshot` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** INDEX `communication_links_target` (`entity_type`, `entity_id`, `communication_id`); UNIQUE (`communication_id`, `entity_type`, `entity_id`)
- **Check constraints:** `entity_type IN ('party','property','space','lease','rent_expectation','rent_receipt','renewal_option','task','maintenance_issue','owner_concern','intake_source')`

### `communication_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `target_communication_id` | `VARCHAR` | Yes | — | FK → `communications`.`id` |
| `result_communication_id` | `VARCHAR` | Yes | — | FK → `communications`.`id` |
| `action` | `VARCHAR` | No | — | — |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `follow_up_task_id` | `VARCHAR` | Yes | — | FK → `tasks`.`id` |
| `expected_revision` | `INTEGER` | No | — | — |
| `result_revision` | `INTEGER` | No | — | — |
| `outcome` | `VARCHAR` | No | — | — |
| `request_json` | `VARCHAR` | No | — | — |
| `response_json` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `communication_operations_result` (`result_communication_id`)
- **Check constraints:** `expected_revision >= 0 AND result_revision >= 1`; `outcome IN ('applied','no_op')`; `outcome = 'applied' OR action = 'patched'`; `(action = 'created' AND expected_revision = 0) OR (action != 'created' AND expected_revision >= 1)`; `action IN ('created','recorded','corrected','patched','discarded')`; `length(request_fingerprint) = 64`
- **Triggers:** `communication_operations_no_delete`, `communication_operations_no_replace`, `communication_operations_no_update`, `epm_closed_communication_operations`
