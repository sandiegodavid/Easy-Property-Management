# Operator business database — Files, intake, AI governance, operator shell and platform

[Operator business index](../operator-business.md) · [Database schema master](../overview.md) · [Schema resource ownership](../schema-resources.md)

Part of the Operator business SQLite schema dictionary ([`0001_initial_schema.py`](../../../application/database/sqlite-migrations/versions/0001_initial_schema.py), 25 tables in this domain). Owning guides: [Files](../../modules/files.md) · [Intake](../../modules/intake.md) · [AI governance](../../modules/ai-governance.md) · [Operator](../../modules/operator.md) · [Audit](../../modules/audit.md) · [Workspace](../../modules/workspace.md) · [Persistence](../../platform/persistence.md).

In this guide: [Entity-relationship diagram](#entity-relationship-diagram) · [`file_records`](#file_records) · [`file_content_locations`](#file_content_locations) · [`file_links`](#file_links) · [`file_command_operations`](#file_command_operations) · [`file_publication_cleanup_attentions`](#file_publication_cleanup_attentions) · [`intake_sources`](#intake_sources) · [`intake_evidence_revisions`](#intake_evidence_revisions) · [`intake_revision_file_links`](#intake_revision_file_links) · [`intake_source_duplicate_candidates`](#intake_source_duplicate_candidates) · [`intake_source_operations`](#intake_source_operations) · [`ai_model_connections`](#ai_model_connections) · [`ai_settings`](#ai_settings) · [`ai_action_limits`](#ai_action_limits) · [`ai_external_operations`](#ai_external_operations) · [`ai_runs`](#ai_runs) · [`ai_drafts`](#ai_drafts) · [`ai_review_decisions`](#ai_review_decisions) · [`ai_command_operations`](#ai_command_operations) · [`operator_recovery_records`](#operator_recovery_records) · [`operator_operations`](#operator_operations) · [`operator_preferences`](#operator_preferences) · [`operator_coverage_reviews`](#operator_coverage_reviews) · [`audit_events`](#audit_events) · [`workspace_metadata`](#workspace_metadata) · [`command_attempt_fences`](#command_attempt_fences)

## Entity-relationship diagram

```mermaid
erDiagram
    FILE_RECORDS ||--o| FILE_CONTENT_LOCATIONS : file_id
    FILE_RECORDS ||--o{ FILE_LINKS : file_id
    FILE_LINKS ||--o{ FILE_COMMAND_OPERATIONS : link_id
    FILE_RECORDS ||--o{ FILE_COMMAND_OPERATIONS : file_id
    INTAKE_SOURCES o|--o| INTAKE_SOURCES : superseded_by_source_id
    INTAKE_SOURCES o|--o| INTAKE_SOURCES : supersedes_source_id
    INTAKE_EVIDENCE_REVISIONS ||--o{ INTAKE_SOURCES : current_revision_id
    INTAKE_EVIDENCE_REVISIONS o|--o| INTAKE_EVIDENCE_REVISIONS : superseded_by_revision_id
    INTAKE_EVIDENCE_REVISIONS o|--o| INTAKE_EVIDENCE_REVISIONS : supersedes_revision_id
    INTAKE_SOURCES ||--o{ INTAKE_EVIDENCE_REVISIONS : source_id
    FILE_LINKS ||--o{ INTAKE_REVISION_FILE_LINKS : file_link_id
    INTAKE_EVIDENCE_REVISIONS ||--o{ INTAKE_REVISION_FILE_LINKS : revision_id
    INTAKE_SOURCES ||--o{ INTAKE_SOURCE_DUPLICATE_CANDIDATES : candidate_source_id
    INTAKE_SOURCES ||--o{ INTAKE_SOURCE_DUPLICATE_CANDIDATES : source_id
    INTAKE_EVIDENCE_REVISIONS o|--o{ INTAKE_SOURCE_OPERATIONS : result_revision_id
    INTAKE_SOURCES ||--o{ INTAKE_SOURCE_OPERATIONS : source_id
    AI_MODEL_CONNECTIONS o|--o{ AI_SETTINGS : default_connection_id
    AI_MODEL_CONNECTIONS o|--o{ AI_ACTION_LIMITS : connection_id
    AI_MODEL_CONNECTIONS ||--o{ AI_EXTERNAL_OPERATIONS : connection_id
    AI_MODEL_CONNECTIONS o|--o{ AI_RUNS : connection_id
    AI_DRAFTS o|--o{ AI_RUNS : requested_supersedes_draft_id
    AI_DRAFTS o|--o| AI_DRAFTS : supersedes_draft_id
    AI_RUNS ||--o| AI_DRAFTS : run_id
    AI_DRAFTS ||--o{ AI_REVIEW_DECISIONS : draft_id
    OPERATOR_RECOVERY_RECORDS o|--o{ OPERATOR_OPERATIONS : recovery_id
    FILE_PUBLICATION_CLEANUP_ATTENTIONS
    AI_COMMAND_OPERATIONS
    OPERATOR_PREFERENCES
    OPERATOR_COVERAGE_REVIEWS
    AUDIT_EVENTS
    WORKSPACE_METADATA
    COMMAND_ATTEMPT_FENCES
```

Standalone tables with no foreign keys in this domain: `file_publication_cleanup_attentions`, `ai_command_operations`, `operator_preferences`, `operator_coverage_reviews`, `audit_events`, `workspace_metadata`, `command_attempt_fences`.

## Tables

### `file_records`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `original_name` | `VARCHAR` | No | — | — |
| `media_type` | `VARCHAR` | No | — | — |
| `size_bytes` | `INTEGER` | No | — | — |
| `content_sha256` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `file_records_content` (`content_sha256`)
- **Check constraints:** `size_bytes >= 0`

### `file_content_locations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `file_id` | `VARCHAR` | No | — | PK; FK → `file_records`.`id` |
| `storage_provider` | `VARCHAR` | No | — | — |
| `storage_state` | `VARCHAR` | No | — | — |
| `local_relative_path` | `VARCHAR` | Yes | — | — |
| `r2_object_key` | `VARCHAR` | Yes | — | — |
| `encryption_format` | `VARCHAR` | Yes | — | — |
| `kek_id` | `VARCHAR` | Yes | — | — |
| `integrity_check_state` | `VARCHAR` | No | `'verified'` | — |
| `provider_etag` | `VARCHAR` | Yes | — | — |
| `verified_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `file_content_locations_provider` (`storage_provider`, `local_relative_path`)
- **Check constraints:** `storage_provider IN ('local', 'r2')`; `storage_state IN ('available', 'missing', 'quarantined')`; `integrity_check_state IN ('verified', 'verification_pending')`; `(storage_provider = 'local' AND local_relative_path IS NOT NULL AND r2_object_key IS NULL AND encryption_format IS NULL AND kek_id IS NULL) OR (storage_provider = 'r2' AND local_relative_path IS NULL AND r2_object_key IS NOT NULL AND encryption_format IS NOT NULL AND encryption_format = 'epm-evidence-cse-v1' AND kek_id IS NOT NULL)`

### `file_links`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `file_id` | `VARCHAR` | No | — | FK → `file_records`.`id` |
| `entity_type` | `VARCHAR` | No | — | — |
| `entity_id` | `VARCHAR` | No | — | — |
| `purpose` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `archived_at` | `VARCHAR` | Yes | — | — |
| `archive_reason` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `file_links_one_active_association` (`file_id`, `entity_type`, `entity_id`, `purpose`) `WHERE archived_at IS NULL`; INDEX `file_links_entity` (`entity_type`, `entity_id`)
- **Check constraints:** `(archived_at IS NULL AND archive_reason IS NULL) OR (archived_at IS NOT NULL AND archive_reason IS NOT NULL AND length(trim(archive_reason)) BETWEEN 1 AND 1000)`

### `file_command_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `idempotency_key` | `VARCHAR` | No | — | — |
| `action` | `VARCHAR` | No | — | — |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `request_json` | `VARCHAR` | No | — | — |
| `file_id` | `VARCHAR` | No | — | FK → `file_records`.`id` |
| `link_id` | `VARCHAR` | No | — | FK → `file_links`.`id` |
| `result_json` | `VARCHAR` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `file_command_operations_key` (`idempotency_key`)
- **Check constraints:** `action IN ('upload', 'archive_link')`; `length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`; `json_valid(request_json) AND json_type(request_json) = 'object'`; `json_valid(result_json) AND json_type(result_json) = 'object'`
- **Triggers:** `epm_closed_file_command_operations`, `file_command_operations_no_delete`, `file_command_operations_no_replace`, `file_command_operations_no_update`

### `file_publication_cleanup_attentions`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `publication_id` | `VARCHAR` | No | — | PK |
| `provider` | `VARCHAR` | No | — | — |
| `opened_at` | `VARCHAR` | No | — | — |
| `resolved_at` | `VARCHAR` | Yes | — | — |

### `intake_sources`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `source_revision` | `INTEGER` | No | — | — |
| `source_kind` | `VARCHAR` | No | — | — |
| `channel` | `VARCHAR` | No | — | — |
| `origin_system` | `VARCHAR` | No | — | — |
| `external_source_id` | `VARCHAR` | Yes | — | — |
| `conversation_ref` | `VARCHAR` | Yes | — | — |
| `account_scope_hash` | `VARCHAR` | Yes | — | — |
| `account_identity_state` | `VARCHAR` | No | — | — |
| `account_display_hint` | `VARCHAR` | Yes | — | — |
| `submitter_kind` | `VARCHAR` | No | — | — |
| `submitter_reference` | `VARCHAR` | Yes | — | — |
| `occurred_at_utc` | `VARCHAR` | No | — | — |
| `received_at_utc` | `VARCHAR` | No | — | — |
| `technical_status` | `VARCHAR` | No | — | — |
| `attention_status` | `VARCHAR` | No | — | — |
| `current_revision_id` | `VARCHAR` | No | — | FK → `intake_evidence_revisions`.`id` |
| `supersedes_source_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `intake_sources`.`id` |
| `superseded_by_source_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `intake_sources`.`id` |
| `failure_code` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `intake_sources_status` (`technical_status`, `attention_status`, `received_at_utc`, `id`); UNIQUE INDEX `intake_sources_trusted_external` (`origin_system`, `account_scope_hash`, `source_kind`, `external_source_id`) `WHERE account_identity_state IN ('transport_verified','operator_confirmed') AND external_source_id IS NOT NULL AND superseded_by_source_id IS NULL`; INDEX `intake_sources_received` (`received_at_utc`, `id`)
- **Check constraints:** `typeof(source_revision) = 'integer' AND source_revision >= 1`; `source_kind IN ('email_message','sms_message','chat_message','operator_note','voice_transcript')`; `channel IN ('email','sms','chat','internal','voice')`; `(source_kind='email_message' AND channel='email') OR (source_kind='sms_message' AND channel='sms') OR (source_kind='chat_message' AND channel='chat') OR (source_kind='operator_note' AND channel='internal') OR (source_kind='voice_transcript' AND channel='voice')`; `account_identity_state IN ('transport_verified','operator_confirmed','unverified_claim','not_applicable')`; `submitter_kind IN ('local_operator','assistant_connection','voice_workflow')`; `technical_status IN ('ready','failed','superseded')`; `(technical_status != 'failed' AND failure_code IS NULL) OR (technical_status = 'failed' AND failure_code IN ('attachment_content_unavailable'))`; `attention_status IN ('unprocessed','in_review','resolved','dismissed')`; `length(trim(origin_system)) BETWEEN 1 AND 500`

### `intake_evidence_revisions`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `source_id` | `VARCHAR` | No | — | FK → `intake_sources`.`id` |
| `revision_number` | `INTEGER` | No | — | — |
| `envelope_schema_version` | `INTEGER` | No | — | — |
| `revision_kind` | `VARCHAR` | No | — | — |
| `envelope_json` | `VARCHAR` | No | — | — |
| `content_fingerprint` | `VARCHAR` | No | — | — |
| `correction_reason` | `VARCHAR` | Yes | — | — |
| `actor_kind` | `VARCHAR` | No | — | — |
| `actor_reference` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `supersedes_revision_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `intake_evidence_revisions`.`id` |
| `superseded_by_revision_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `intake_evidence_revisions`.`id` |

- **Indexes & uniqueness:** INDEX `intake_revisions_source` (`source_id`, `revision_number`); UNIQUE (`source_id`, `revision_number`)
- **Check constraints:** `revision_number > 0`; `envelope_schema_version = 1`; `revision_kind IN ('submitted','operator_correction','transcript_revision')`; `length(content_fingerprint)=64`

### `intake_revision_file_links`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `revision_id` | `VARCHAR` | No | — | PK (1); FK → `intake_evidence_revisions`.`id` |
| `file_link_id` | `VARCHAR` | No | — | PK (2); FK → `file_links`.`id` |
| `attachment_role` | `VARCHAR` | No | — | — |
| `display_order` | `INTEGER` | No | — | — |

- **Indexes & uniqueness:** UNIQUE (`revision_id`, `display_order`)
- **Check constraints:** `attachment_role IN ('source_attachment','raw_source')`; `display_order >= 0`

### `intake_source_duplicate_candidates`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `source_id` | `VARCHAR` | No | — | FK → `intake_sources`.`id` |
| `candidate_source_id` | `VARCHAR` | No | — | FK → `intake_sources`.`id` |
| `reason` | `VARCHAR` | No | — | — |
| `confidence_label` | `VARCHAR` | No | — | — |
| `confidence_provenance` | `VARCHAR` | No | — | — |
| `disposition` | `VARCHAR` | No | — | — |
| `decided_at` | `VARCHAR` | Yes | — | — |
| `decision_reason` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** UNIQUE (`source_id`, `candidate_source_id`, `reason`)
- **Check constraints:** `source_id < candidate_source_id`; `reason IN ('content_fingerprint','conversation_similarity')`; `confidence_label IN ('low','medium','high')`; `disposition IN ('unreviewed','distinct','same_source')`

### `intake_source_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `operation_type` | `VARCHAR` | No | — | — |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `request_payload_json` | `VARCHAR` | No | — | — |
| `source_id` | `VARCHAR` | No | — | FK → `intake_sources`.`id` |
| `result_revision_id` | `VARCHAR` | Yes | — | FK → `intake_evidence_revisions`.`id` |
| `result_json` | `VARCHAR` | Yes | — | — |
| `outcome` | `VARCHAR` | No | — | — |
| `error_code` | `VARCHAR` | Yes | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `actor_kind` | `VARCHAR` | No | — | — |
| `actor_reference` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `intake_operations_source` (`source_id`, `created_at`)
- **Check constraints:** `operation_type IN ('admit','integrity_failed','integrity_restored','correct','supersede','attention_transition')`; `outcome IN ('succeeded','failed')`; `length(request_fingerprint)=64`; `length(request_payload_json) BETWEEN 2 AND 200000`; `operation_type IN ('integrity_failed','integrity_restored') OR (result_json IS NOT NULL AND json_valid(result_json))`
- **Triggers:** `epm_closed_intake_source_operations`, `intake_source_operations_no_delete`, `intake_source_operations_no_update`

### `ai_model_connections`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `label` | `VARCHAR` | No | — | — |
| `revision` | `INTEGER` | No | — | — |
| `adapter_id` | `VARCHAR` | No | — | — |
| `adapter_version` | `VARCHAR` | No | — | — |
| `model_identifier` | `VARCHAR` | No | — | — |
| `execution_location` | `VARCHAR` | No | — | — |
| `model_artifact_digest` | `VARCHAR` | Yes | — | — |
| `quantization` | `VARCHAR` | Yes | — | — |
| `runtime_id` | `VARCHAR` | Yes | — | — |
| `runtime_version` | `VARCHAR` | Yes | — | — |
| `enabled` | `INTEGER` | No | — | — |
| `cloud_data_classes` | `TEXT` | No | — | — |
| `disclosure_version` | `VARCHAR` | Yes | — | — |
| `disclosure_accepted_at` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `ai_model_connections_enabled` (`enabled`, `execution_location`)
- **Check constraints:** `revision >= 1`; `execution_location IN ('on_device','cloud')`; `enabled IN (0,1)`; `length(trim(label)) BETWEEN 1 AND 120`; `length(adapter_id) BETWEEN 1 AND 80 AND length(adapter_version) BETWEEN 1 AND 80 AND length(model_identifier) BETWEEN 1 AND 240`

### `ai_settings`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `singleton` | `INTEGER` | No | — | PK |
| `kill_switch` | `INTEGER` | No | — | — |
| `built_in_enabled` | `INTEGER` | No | — | — |
| `default_connection_id` | `VARCHAR` | Yes | — | FK → `ai_model_connections`.`id` |
| `updated_at` | `VARCHAR` | No | — | — |
| `revision` | `INTEGER` | No | — | — |

- **Check constraints:** `singleton=1`; `typeof(revision)='integer' AND revision>=1`; `kill_switch IN (0,1) AND built_in_enabled IN (0,1)`

### `ai_action_limits`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `action_type` | `VARCHAR` | No | — | PK |
| `enabled` | `INTEGER` | No | — | — |
| `connection_id` | `VARCHAR` | Yes | — | FK → `ai_model_connections`.`id` |
| `max_runs_per_utc_day` | `INTEGER` | No | — | — |
| `max_prompt_tokens` | `INTEGER` | No | — | — |
| `max_completion_tokens` | `INTEGER` | No | — | — |
| `allowed_models` | `TEXT` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `revision` | `INTEGER` | No | — | — |

- **Check constraints:** `enabled IN (0,1)`; `typeof(revision)='integer' AND revision>=1`; `max_runs_per_utc_day>0 AND max_prompt_tokens>0 AND max_completion_tokens>0`

### `ai_external_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `connection_id` | `VARCHAR` | No | — | FK → `ai_model_connections`.`id` |
| `action` | `VARCHAR` | No | — | — |
| `expected_revision` | `INTEGER` | No | — | — |
| `revision` | `INTEGER` | No | — | — |
| `request_json` | `TEXT` | No | — | — |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `result_json` | `TEXT` | Yes | — | — |
| `completed_at` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** INDEX `ai_external_connection` (`connection_id`, `created_at`); UNIQUE INDEX `ai_external_pending_connection` (`connection_id`) `WHERE result_json IS NULL`
- **Check constraints:** `length(id)=36 AND length(idempotency_key)=36 AND length(correlation_id)=36`; `action IN ('credential_set','credential_delete','connection_probe')`; `typeof(expected_revision)='integer' AND expected_revision>=1`; `typeof(revision)='integer' AND revision=expected_revision+1`; `length(request_fingerprint)=64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`; `json_valid(request_json)`; `(result_json IS NULL) = (completed_at IS NULL)`; `result_json IS NULL OR (json_valid(result_json) AND json_extract(result_json,'$.status') IN ('completed','abandoned'))`
- **Triggers:** `ai_external_finish_only`, `ai_external_no_delete`, `ai_external_no_replace`, `epm_closed_ai_external_operations`

### `ai_runs`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `execution_kind` | `VARCHAR` | No | — | — |
| `action_type` | `VARCHAR` | No | — | — |
| `owning_module` | `VARCHAR` | No | — | — |
| `source_entity_type` | `VARCHAR` | No | — | — |
| `source_entity_id` | `VARCHAR` | No | — | — |
| `source_revision` | `VARCHAR` | No | — | — |
| `source_fingerprint` | `VARCHAR` | No | — | — |
| `requested_supersedes_draft_id` | `VARCHAR` | Yes | — | FK → `ai_drafts`.`id` |
| `connection_id` | `VARCHAR` | Yes | — | FK → `ai_model_connections`.`id` |
| `configuration_revision` | `INTEGER` | Yes | — | — |
| `transport_provider` | `VARCHAR` | Yes | — | — |
| `adapter_version` | `VARCHAR` | Yes | — | — |
| `model_identifier` | `VARCHAR` | Yes | — | — |
| `execution_location` | `VARCHAR` | Yes | — | — |
| `model_artifact_digest` | `VARCHAR` | Yes | — | — |
| `quantization` | `VARCHAR` | Yes | — | — |
| `runtime_id` | `VARCHAR` | Yes | — | — |
| `runtime_version` | `VARCHAR` | Yes | — | — |
| `assistant_name` | `VARCHAR` | Yes | — | — |
| `assistant_connection_id` | `VARCHAR` | Yes | — | — |
| `delegation_id` | `VARCHAR` | Yes | — | — |
| `reported_model_identifier` | `VARCHAR` | Yes | — | — |
| `prompt_template_id` | `VARCHAR` | Yes | — | — |
| `prompt_template_version` | `INTEGER` | Yes | — | — |
| `output_schema_version` | `INTEGER` | No | — | — |
| `redaction_profile` | `VARCHAR` | No | — | — |
| `redaction_profile_version` | `INTEGER` | No | — | — |
| `governed_input_json` | `TEXT` | No | — | — |
| `input_fingerprint` | `VARCHAR` | No | — | — |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `status` | `VARCHAR` | No | — | — |
| `prompt_tokens` | `INTEGER` | Yes | — | — |
| `completion_tokens` | `INTEGER` | Yes | — | — |
| `provider_request_id` | `VARCHAR` | Yes | — | — |
| `error_code` | `VARCHAR` | Yes | — | — |
| `error_detail` | `VARCHAR` | Yes | — | — |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `correlation_id` | `VARCHAR` | No | — | — |
| `started_at` | `VARCHAR` | Yes | — | — |
| `finished_at` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `ai_runs_source` (`source_entity_type`, `source_entity_id`, `created_at`); INDEX `ai_runs_action_status_started` (`action_type`, `status`, `started_at`)
- **Check constraints:** `execution_kind IN ('provider_generation','external_proposal')`; `status IN ('reserved','running','succeeded','failed','blocked')`; `length(input_fingerprint)=64 AND length(request_fingerprint)=64 AND length(source_fingerprint)=64`; `(status IN ('failed','blocked')) = (error_code IS NOT NULL)`
- **Triggers:** `epm_closed_ai_runs`

### `ai_drafts`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `run_id` | `VARCHAR` | No | — | UNIQUE; FK → `ai_runs`.`id` |
| `entity_kind` | `VARCHAR` | No | — | — |
| `draft_payload` | `TEXT` | No | — | — |
| `confidence` | `TEXT` | Yes | — | — |
| `status` | `VARCHAR` | No | — | — |
| `supersedes_draft_id` | `VARCHAR` | Yes | — | UNIQUE; FK → `ai_drafts`.`id` |
| `version` | `INTEGER` | No | — | — |
| `terminal_at` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `ai_drafts_status_updated` (`status`, `updated_at`)
- **Check constraints:** `status IN ('proposed','edited','approved','dismissed','superseded')`; `version>=1`; `(status IN ('approved','dismissed','superseded')) = (terminal_at IS NOT NULL)`

### `ai_review_decisions`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `draft_id` | `VARCHAR` | No | — | FK → `ai_drafts`.`id` |
| `decision` | `VARCHAR` | No | — | — |
| `draft_version_before` | `INTEGER` | No | — | — |
| `draft_version_after` | `INTEGER` | No | — | — |
| `operator_note` | `VARCHAR` | Yes | — | — |
| `result_entity_type` | `VARCHAR` | Yes | — | — |
| `result_entity_id` | `VARCHAR` | Yes | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `decided_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `ai_review_decisions_draft` (`draft_id`, `decided_at`)
- **Check constraints:** `decision IN ('edited','approved','dismissed')`; `draft_version_after>=draft_version_before`

### `ai_command_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `action` | `VARCHAR` | No | — | — |
| `target_id` | `VARCHAR` | No | — | — |
| `request_json` | `TEXT` | No | — | — |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `result_json` | `TEXT` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `ai_commands_target` (`target_id`, `created_at`)
- **Check constraints:** `length(id)=36 AND length(idempotency_key)=36 AND length(correlation_id)=36`; `length(request_fingerprint)=64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`; `action IN ('settings','connection_create','connection_update','disclosure','limit','edited','dismissed','approved')`; `json_valid(request_json) AND json_valid(result_json)`
- **Triggers:** `ai_command_operations_no_delete`, `ai_command_operations_no_replace`, `ai_command_operations_no_update`, `epm_closed_ai_command_operations`

### `operator_recovery_records`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `owner_member_id` | `VARCHAR` | Yes | — | Nullable canonical UUID owning member (`NULL` in standalone local mode; `SEC-002`) |
| `form_key` | `VARCHAR` | No | — | — |
| `schema_version` | `INTEGER` | No | — | — |
| `source_kind` | `VARCHAR` | Yes | — | — |
| `source_id` | `VARCHAR` | Yes | — | — |
| `base_source_revision` | `VARCHAR` | Yes | — | — |
| `payload_json` | `VARCHAR` | No | — | — |
| `revision` | `INTEGER` | No | — | — |
| `status` | `VARCHAR` | No | — | — |
| `attempt_key` | `VARCHAR` | Yes | — | — |
| `request_fingerprint` | `VARCHAR` | Yes | — | — |
| `receipt_json` | `VARCHAR` | Yes | — | — |
| `saved_at` | `VARCHAR` | No | — | — |
| `expires_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `operator_recovery_status_expiry` (`status`, `expires_at`, `id`); INDEX `operator_recovery_attempt` (`attempt_key`); INDEX `operator_recovery_status_saved` (`status`, `saved_at`, `id`); INDEX `operator_recovery_owner_status_saved` (`owner_member_id`, `status`, `saved_at`, `id`)
- **Check constraints:** `length(id) = 36`; `owner_member_id IS NULL OR <canonical 36-char lowercase UUID>`; `form_key IN ('coverage.review','task.create','maintenance.issue.create','communication.record','portfolio.property.create','portfolio.property.patch','portfolio.property.archive','portfolio.property.restore','portfolio.ownerships.replace','portfolio.space.create','portfolio.space.patch','portfolio.space.archive','portfolio.space.restore','file.upload','file.link.archive','party.create','party.patch','party.archive','party.restore','party.contact.add','party.contact.update','party.contact.archive','party.contact.restore','tenant.create','tenant.designate','tenant.profile.patch','tenant.archive','tenant.restore','provider.create','provider.designate','provider.profile.patch','provider.archive','provider.restore','provider.category.create','provider.category.patch','provider.category.archive','provider.category.restore','provider.category_assignment.assign','provider.category_assignment.archive','provider.category_assignment.restore','provider.service.add','provider.service.update','provider.service.archive','provider.service.restore','provider.area.add','provider.area.update','provider.area.archive','provider.area.restore','provider.work_history.add','provider.work_history.update','provider.work_history.archive','provider.work_history.restore','provider.reference.add','provider.reference.update','provider.reference.archive','provider.reference.restore','provider.reputation_link.add','provider.reputation_link.update','provider.reputation_link.archive','provider.reputation_link.restore','owner_concern.create','owner_concern.patch','owner_concern.in_progress','owner_concern.open','owner_concern.resolved','owner_concern.dismissed','owner_concern.follow_up','ai.settings.update','ai.connection.create','ai.connection.update','ai.connection.disclosure','ai.action_limit.update','ai.draft.edit','ai.draft.approve','ai.draft.dismiss','ai.connection.credential.set','ai.connection.credential.delete','ai.connection.probe','inspection.report.create','inspection.report.patch','inspection.report.areas.replace','inspection.report.acknowledge','inspection.report.finalize','inspection.report.correct','inspection.evidence.attach','inspection.comparison.review','inspection.template.create','inspection.template.patch','intake.source.admit','intake.source.import','intake.source.correct','intake.source.supersede','intake.source.dismiss','intake.source.reopen','finance.expense.create','finance.expense.patch','finance.expense.void','finance.expense_refund.create','finance.expense_refund.void','finance.expense_category.create','finance.expense_category.patch','finance.expense_category.archive','finance.expense_category.restore','finance.deposit_account.create','finance.deposit_receipt.create','finance.deposit_receipt.create_for_lease','finance.deposit_receipt.void','finance.deposit_settlement.create','finance.deposit_settlement.create_for_lease','finance.deposit_settlement.patch','finance.deposit_settlement.approve','finance.deposit_settlement.complete','finance.deposit_settlement.void','finance.deposit_deduction.create','finance.deposit_deduction.update','finance.deposit_deduction.delete','finance.deposit_credit.create','finance.deposit_credit.update','finance.deposit_credit.delete','finance.deposit_deduction_source.add','finance.deposit_deduction_source.delete','finance.deposit_refund.create','finance.deposit_refund.void','owner_rent_report.create','owner_rent_report.patch','owner_rent_report.verify','owner_rent_report.reject','task.edit','task.delete','task.start','task.complete','task.cancel','task.reopen','task.reminder.add','task.reminder.acknowledge','task.reminder.dismiss','task.waiting.set','task.waiting.clear','task.waiting.reschedule','communication.create','communication.patch','communication.draft.record','communication.correct','maintenance.issue.patch','maintenance.reporter.correct','maintenance.issue.start','maintenance.issue.return_to_open','maintenance.issue.resolve','maintenance.issue.cancel','maintenance.issue.reopen','maintenance.appointment.create','maintenance.appointment.update','maintenance.appointment.finish','maintenance.cost.create','maintenance.cost.void','maintenance.expense.link','maintenance.expense.archive','maintenance.quote.create','maintenance.quote.withdraw','maintenance.quote.decline','maintenance.assignment.create','maintenance.assignment.end','maintenance.follow_up.create','maintenance.journal.record','portfolio.occupancy.change','portfolio.occupancy.cancel','portfolio.occupancy.replace','portfolio.occupancy.correct','portfolio.occupancy.reschedule','portfolio.availability.change','portfolio.space.classify','lease.create','lease.patch','lease.term.replace','lease.operating_note.record','lease.participant.add','lease.participant.update','lease.participant.remove','lease.execute','lease.end','lease.early_move_out','lease.correct_move_out','lease.terminate','lease.void','lease.correct_start_date','lease.renewal.add','lease.renewal.update','lease.renewal.decide','lease.termination.create','lease.termination.proposal.add','lease.termination.proposal.accept','lease.termination.transition','lease.termination.complete','finance.rent_expectation.synchronize','finance.rent_expectation.void','finance.rent_expectation.timeliness_review','finance.rent_adjustment.create','finance.rent_adjustment.void','finance.rent_receipt.return_nsf','finance.rent_credit.apply','finance.rent_receipt.create','finance.rent_receipt.void','finance.prepaid_check.create','finance.prepaid_check.deposit','finance.prepaid_check.return','finance.prepaid_check.void','finance.prepaid_check.replace','finance.late_fee_policy.create','finance.late_fee_policy.void','finance.late_fee_assessment.create','finance.late_fee_assessment.waive','finance.late_fee_assessment.void','finance.late_fee_lease_waiver.create','finance.late_fee_lease_waiver.revoke','finance.late_fee_receipt.create','finance.late_fee_receipt.void','finance.combined_receipt.create')`; `typeof(schema_version) = 'integer' AND schema_version >= 1`; `typeof(revision) = 'integer' AND revision >= 1`; `json_valid(payload_json) AND json_type(payload_json) = 'object' AND length(cast(payload_json AS BLOB)) <= 65536`; `status IN ('active','outcome_unknown','reconciled','discarded','expired','quarantined')`; `(source_kind IS NULL AND source_id IS NULL AND base_source_revision IS NULL) OR (source_kind IS NOT NULL AND source_id IS NOT NULL)`; `(attempt_key IS NULL AND request_fingerprint IS NULL) OR (length(attempt_key) = 36 AND length(request_fingerprint) = 64)`; `status != 'outcome_unknown' OR (attempt_key IS NOT NULL AND receipt_json IS NULL)`; `status != 'reconciled' OR receipt_json IS NOT NULL`; `receipt_json IS NULL OR json_valid(receipt_json)`

### `operator_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `entity_type` | `VARCHAR` | No | — | — |
| `entity_id` | `VARCHAR` | No | — | — |
| `action` | `VARCHAR` | No | — | — |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `request_json` | `VARCHAR` | No | — | — |
| `expected_revision` | `INTEGER` | No | — | — |
| `resulting_revision` | `INTEGER` | No | — | — |
| `result_json` | `VARCHAR` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `recovery_id` | `VARCHAR` | Yes | — | FK → `operator_recovery_records`.`id` |

- **Indexes & uniqueness:** INDEX `operator_operations_entity_time` (`entity_type`, `entity_id`, `created_at`)
- **Check constraints:** `length(id) = 36 AND length(idempotency_key) = 36 AND length(correlation_id) = 36`; `entity_type IN ('operator_preferences','operator_recovery')`; `action IN ('updated','saved','discarded','expired','reconciled','quarantined')`; `length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`; `json_valid(request_json) AND json_type(request_json) = 'object'`; `typeof(expected_revision) = 'integer' AND expected_revision >= 0`; `typeof(resulting_revision) = 'integer' AND resulting_revision = expected_revision + 1`; `json_valid(result_json) AND json_type(result_json) = 'object'`
- **Triggers:** `epm_closed_operator_operations`, `operator_operations_no_delete`, `operator_operations_no_update`

### `operator_preferences`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `appearance` | `VARCHAR` | No | — | — |
| `destination_order` | `VARCHAR` | No | — | — |
| `hidden_destination_ids` | `VARCHAR` | No | — | — |
| `revision` | `INTEGER` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |

- **Check constraints:** `id = 'workspace' OR <canonical 36-char lowercase UUID>`; `appearance IN ('light','dark')`; `json_valid(destination_order) AND json_type(destination_order) = 'array'`; `json_valid(hidden_destination_ids) AND json_type(hidden_destination_ids) = 'array'`; `typeof(revision) = 'integer' AND revision >= 1`

### `workspace_member_profiles`

Non-secret, non-authoritative portable display table for team member audit attribution (`SEC-002` Slice 1). Zero emails, subjects, roles, or session identifiers are stored here.

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `member_id` | `VARCHAR` | No | — | PK (canonical 36-char lowercase UUID) |
| `display_name` | `VARCHAR` | No | — | Sanitized non-email label (`1..120` chars, no `@` or control/`<>` chars) |
| `status_label` | `VARCHAR` | No | — | `'active'`, `'former'`, or `'legacy_operator'` |
| `created_at` | `VARCHAR` | No | — | UTC ISO 8601 |
| `updated_at` | `VARCHAR` | No | — | UTC ISO 8601 |
| `archived_at` | `VARCHAR` | Yes | — | Non-null iff `status_label = 'former'` |

- **Check constraints:** `<canonical 36-char lowercase UUID on member_id>`; `length(trim(display_name)) BETWEEN 1 AND 120 AND instr(display_name, '@') = 0 AND <no control or <> chars>`; `status_label IN ('active','former','legacy_operator')`; `(status_label = 'former' AND archived_at IS NOT NULL) OR (status_label != 'former' AND archived_at IS NULL)`

### `operator_coverage_reviews`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `subject_kind` | `VARCHAR` | No | — | — |
| `subject_id` | `VARCHAR` | No | — | — |
| `area` | `VARCHAR` | No | — | — |
| `time_zone` | `VARCHAR` | No | — | — |
| `evidence_revision` | `VARCHAR` | No | — | — |
| `basis` | `VARCHAR` | No | — | — |
| `reason` | `VARCHAR` | No | — | — |
| `next_review_on` | `VARCHAR` | Yes | — | — |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `request_json` | `VARCHAR` | No | — | — |
| `result_json` | `VARCHAR` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `operator_coverage_subject_time` (`subject_kind`, `subject_id`, `area`, `created_at`, `id`)
- **Check constraints:** `length(id) = 36 AND length(subject_id) = 36 AND length(idempotency_key) = 36 AND length(correlation_id) = 36`; `(area = 'maintenance' AND subject_kind = 'property') OR (area IN ('occupancy','lease','rent','deposit') AND subject_kind = 'space')`; `basis IN ('acknowledged','not_applicable')`; `length(trim(time_zone)) > 0`; `length(trim(reason)) BETWEEN 1 AND 1000`; `length(evidence_revision) = 64 AND evidence_revision NOT GLOB '*[^0-9a-f]*'`; `length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`; `json_valid(request_json) AND json_type(request_json) = 'object'`; `json_valid(result_json) AND json_type(result_json) = 'object'`
- **Triggers:** `epm_closed_operator_coverage_reviews`, `operator_coverage_reviews_no_delete`, `operator_coverage_reviews_no_update`

### `audit_events`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `occurred_at` | `VARCHAR` | No | — | — |
| `entity_type` | `VARCHAR` | No | — | — |
| `entity_id` | `VARCHAR` | No | — | — |
| `action` | `VARCHAR` | No | — | — |
| `before_snapshot` | `VARCHAR` | Yes | — | — |
| `after_snapshot` | `VARCHAR` | Yes | — | — |
| `changed_fields` | `VARCHAR` | No | — | — |
| `reason` | `VARCHAR` | Yes | — | — |
| `actor_kind` | `VARCHAR` | No | — | — |
| `actor_reference` | `VARCHAR` | Yes | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `schema_version` | `INTEGER` | No | — | — |

- **Indexes & uniqueness:** INDEX `audit_events_activity` (`occurred_at`, `action`, `actor_kind`); INDEX `audit_events_correlation` (`correlation_id`, `occurred_at`, `id`); INDEX `audit_events_entity_time` (`entity_type`, `entity_id`, `occurred_at`, `id`)
- **Check constraints:** `length(trim(entity_type)) > 0`; `length(trim(entity_id)) > 0`; `length(trim(action)) > 0`; `actor_kind IN ('local_operator', 'hosted_operator', 'system', 'connector', 'ai_assistant')`; `actor_kind != 'hosted_operator' OR (actor_reference IS NOT NULL AND length(actor_reference) = 36)`
- **Triggers:** `audit_events_no_delete`, `audit_events_no_update`

### `workspace_metadata`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `singleton` | `INTEGER` | No | — | PK |
| `workspace_id` | `VARCHAR` | No | — | UNIQUE |
| `format_version` | `INTEGER` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Check constraints:** `singleton = 1`

### `command_attempt_fences`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `attempt_key` | `VARCHAR` | No | — | — |
| `receipt_table` | `VARCHAR` | No | — | — |
| `recovery_id` | `VARCHAR` | No | — | — |
| `form_key` | `VARCHAR` | No | — | — |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** UNIQUE (`receipt_table`, `attempt_key`)
- **Check constraints:** `length(id) = 36 AND length(recovery_id) = 36`; `length(attempt_key) = 36`; `length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`
- **Triggers:** `command_attempt_fences_no_delete`, `command_attempt_fences_no_replace`, `command_attempt_fences_no_update`
