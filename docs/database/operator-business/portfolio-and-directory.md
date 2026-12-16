# Operator business database — Portfolio, parties, tenants and providers

[Operator business index](../operator-business.md) · [Database schema master](../overview.md) · [Schema resource ownership](../schema-resources.md)

Part of the Operator business SQLite schema dictionary ([`0001_initial_schema.py`](../../../application/database/sqlite-migrations/versions/0001_initial_schema.py), 22 tables in this domain). Owning guides: [Portfolio](../../modules/portfolio.md) · [Parties](../../modules/parties.md) · [Tenants](../../modules/tenants.md) · [Providers](../../modules/providers.md).

In this guide: [Entity-relationship diagram](#entity-relationship-diagram) · [`properties`](#properties) · [`spaces`](#spaces) · [`space_availability`](#space_availability) · [`space_occupancy_periods`](#space_occupancy_periods) · [`property_ownerships`](#property_ownerships) · [`portfolio_inventory_operations`](#portfolio_inventory_operations) · [`space_status_operations`](#space_status_operations) · [`parties`](#parties) · [`party_contact_methods`](#party_contact_methods) · [`party_command_operations`](#party_command_operations) · [`tenant_profiles`](#tenant_profiles) · [`tenant_command_operations`](#tenant_command_operations) · [`provider_profiles`](#provider_profiles) · [`provider_categories`](#provider_categories) · [`provider_category_assignments`](#provider_category_assignments) · [`provider_services`](#provider_services) · [`provider_service_areas`](#provider_service_areas) · [`provider_references`](#provider_references) · [`provider_reputation_links`](#provider_reputation_links) · [`provider_work_history`](#provider_work_history) · [`provider_command_operations`](#provider_command_operations) · [`provider_category_command_operations`](#provider_category_command_operations)

## Entity-relationship diagram

```mermaid
erDiagram
    PROPERTIES ||--o{ SPACES : property_id
    SPACES ||--o| SPACE_AVAILABILITY : space_id
    SPACE_OCCUPANCY_PERIODS o|--o{ SPACE_OCCUPANCY_PERIODS : superseded_by_id
    SPACES ||--o{ SPACE_OCCUPANCY_PERIODS : space_id
    PARTIES o|--o{ PROPERTY_OWNERSHIPS : party_id
    PROPERTIES ||--o{ PROPERTY_OWNERSHIPS : property_id
    PROPERTIES ||--o{ PORTFOLIO_INVENTORY_OPERATIONS : property_id
    SPACES ||--o{ SPACE_STATUS_OPERATIONS : space_id
    PARTIES ||--o{ PARTY_CONTACT_METHODS : party_id
    PARTY_CONTACT_METHODS o|--o{ PARTY_COMMAND_OPERATIONS : contact_method_id
    PARTIES ||--o{ PARTY_COMMAND_OPERATIONS : party_id
    PARTY_CONTACT_METHODS o|--o{ TENANT_PROFILES : preferred_contact_method_id
    PARTIES ||--o| TENANT_PROFILES : party_id
    TENANT_PROFILES ||--o{ TENANT_COMMAND_OPERATIONS : party_id
    PARTIES ||--o| PROVIDER_PROFILES : party_id
    PROVIDER_CATEGORIES ||--o{ PROVIDER_CATEGORY_ASSIGNMENTS : category_id
    PROVIDER_PROFILES ||--o{ PROVIDER_CATEGORY_ASSIGNMENTS : provider_party_id
    PROVIDER_PROFILES ||--o{ PROVIDER_SERVICES : party_id
    PROVIDER_PROFILES ||--o{ PROVIDER_SERVICE_AREAS : party_id
    PROVIDER_PROFILES ||--o{ PROVIDER_REFERENCES : party_id
    PROVIDER_PROFILES ||--o{ PROVIDER_REPUTATION_LINKS : party_id
    PROPERTIES o|--o{ PROVIDER_WORK_HISTORY : property_id
    PROVIDER_PROFILES ||--o{ PROVIDER_WORK_HISTORY : party_id
    PROVIDER_PROFILES ||--o{ PROVIDER_COMMAND_OPERATIONS : party_id
    PROVIDER_CATEGORIES ||--o{ PROVIDER_CATEGORY_COMMAND_OPERATIONS : category_id
```

## Tables

### `properties`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `display_name` | `VARCHAR` | No | — | — |
| `address_line_1` | `VARCHAR` | No | — | — |
| `address_line_2` | `VARCHAR` | Yes | — | — |
| `city` | `VARCHAR` | No | — | — |
| `region` | `VARCHAR` | Yes | — | — |
| `postal_code` | `VARCHAR` | Yes | — | — |
| `country_code` | `VARCHAR` | No | — | — |
| `time_zone` | `VARCHAR` | No | — | — |
| `notes` | `VARCHAR` | Yes | — | — |
| `status` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `archived_at` | `VARCHAR` | Yes | — | — |
| `property_type` | `VARCHAR` | No | — | — |
| `inventory_layout` | `VARCHAR` | No | — | — |
| `property_revision` | `INTEGER` | No | — | — |

- **Indexes & uniqueness:** INDEX `properties_status_name` (`status`, `display_name`)
- **Check constraints:** `typeof(property_revision) = 'integer' AND property_revision >= 1`; `status IN ('active', 'archived')`; `property_type IN ('single_family_home', 'condo', 'townhome', 'office')`; `inventory_layout IN ('single_space', 'whole_office', 'office_suites')`; `length(trim(display_name)) > 0`; `length(trim(address_line_1)) > 0`; `length(trim(city)) > 0`; `length(trim(country_code)) = 2`; `length(trim(time_zone)) > 0`

### `spaces`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `property_id` | `VARCHAR` | No | — | FK → `properties`.`id` |
| `space_kind` | `VARCHAR` | No | — | — |
| `display_name` | `VARCHAR` | No | — | — |
| `normalized_name` | `VARCHAR` | No | — | — |
| `suite_or_floor` | `VARCHAR` | Yes | — | — |
| `notes` | `VARCHAR` | Yes | — | — |
| `status` | `VARCHAR` | No | — | — |
| `status_revision` | `INTEGER` | No | `'0'` | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `archived_at` | `VARCHAR` | Yes | — | — |
| `archived_by_property_operation_id` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `spaces_one_active_name` (`property_id`, `normalized_name`) `WHERE status = 'active'`; INDEX `spaces_property_status_name` (`property_id`, `status`, `display_name`)
- **Check constraints:** `space_kind IN ('whole_home', 'whole_office', 'office_suite')`; `status IN ('active', 'archived')`; `length(trim(display_name)) > 0`

### `space_availability`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `space_id` | `VARCHAR` | No | — | PK; FK → `spaces`.`id` |
| `availability_status` | `VARCHAR` | No | — | — |
| `available_on` | `VARCHAR` | Yes | — | — |
| `source_kind` | `VARCHAR` | No | — | — |
| `source_id` | `VARCHAR` | Yes | — | — |
| `note` | `VARCHAR` | Yes | — | — |
| `updated_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `space_availability_status_date` (`availability_status`, `available_on`)
- **Check constraints:** `availability_status IN ('available_now', 'available_on', 'not_available', 'unknown')`; `(availability_status = 'available_on' AND available_on IS NOT NULL) OR (availability_status != 'available_on' AND available_on IS NULL)`; `(source_kind = 'manual' AND source_id IS NULL) OR (source_kind IN ('listing', 'lease') AND source_id IS NOT NULL)`

### `space_occupancy_periods`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `space_id` | `VARCHAR` | No | — | FK → `spaces`.`id` |
| `occupancy_status` | `VARCHAR` | No | — | — |
| `starts_on` | `VARCHAR` | No | — | — |
| `ends_on` | `VARCHAR` | Yes | — | — |
| `record_state` | `VARCHAR` | No | — | — |
| `superseded_by_id` | `VARCHAR` | Yes | — | FK → `space_occupancy_periods`.`id` |
| `source_kind` | `VARCHAR` | No | — | — |
| `source_id` | `VARCHAR` | Yes | — | — |
| `note` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `ended_at` | `VARCHAR` | Yes | — | — |
| `cancelled_at` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `space_occupancy_periods_one_open` (`space_id`) `WHERE record_state = 'valid' AND ends_on IS NULL`; INDEX `space_occupancy_periods_space_dates` (`space_id`, `starts_on`, `ends_on`)
- **Check constraints:** `occupancy_status IN ('occupied', 'vacant', 'unknown')`; `record_state IN ('valid', 'cancelled', 'superseded')`; `ends_on IS NULL OR ends_on > starts_on`; `(source_kind = 'manual' AND source_id IS NULL) OR (source_kind = 'lease' AND source_id IS NOT NULL)`

### `property_ownerships`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `property_id` | `VARCHAR` | No | — | FK → `properties`.`id` |
| `owner_kind` | `VARCHAR` | No | — | — |
| `party_id` | `VARCHAR` | Yes | — | FK → `parties`.`id` |
| `starts_on` | `VARCHAR` | No | — | — |
| `ends_on` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `ended_at` | `VARCHAR` | Yes | — | — |
| `share_basis_points` | `INTEGER` | Yes | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `property_ownerships_one_active_client` (`property_id`, `party_id`) `WHERE owner_kind = 'client_owner' AND ends_on IS NULL`; UNIQUE INDEX `property_ownerships_one_active_operator` (`property_id`) `WHERE owner_kind = 'local_operator' AND ends_on IS NULL`; INDEX `property_ownerships_party_active` (`party_id`, `ends_on`); INDEX `property_ownerships_property_active` (`property_id`, `ends_on`)
- **Check constraints:** `owner_kind IN ('local_operator', 'client_owner')`; `(owner_kind = 'local_operator' AND party_id IS NULL) OR (owner_kind = 'client_owner' AND party_id IS NOT NULL)`; `ends_on IS NULL OR ends_on >= starts_on`; `share_basis_points IS NULL OR (typeof(share_basis_points) = 'integer' AND share_basis_points BETWEEN 1 AND 10000)`

### `portfolio_inventory_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `property_id` | `VARCHAR` | No | — | FK → `properties`.`id` |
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

- **Indexes & uniqueness:** UNIQUE INDEX `inventory_property_revision` (`property_id`, `result_revision`) `WHERE effective = 1`
- **Check constraints:** `typeof(expected_revision) = 'integer' AND expected_revision >= 0`; `typeof(result_revision) = 'integer' AND result_revision >= 1 AND result_revision = expected_revision + effective`; `typeof(effective) = 'integer' AND effective IN (0, 1)`; `length(trim(idempotency_key)) BETWEEN 1 AND 200 AND idempotency_key = trim(idempotency_key)`; `length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`; `length(response_fingerprint) = 64 AND response_fingerprint NOT GLOB '*[^0-9a-f]*'`
- **Triggers:** `epm_closed_portfolio_inventory_operations`, `portfolio_inventory_operations_no_delete`, `portfolio_inventory_operations_no_replace`, `portfolio_inventory_operations_no_update`

### `space_status_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `space_id` | `VARCHAR` | No | — | FK → `spaces`.`id` |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `result_revision` | `INTEGER` | No | — | — |
| `result_snapshot` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `space_status_operations_space_key` (`space_id`, `idempotency_key`)
- **Triggers:** `epm_closed_space_status_operations`, `space_status_operations_conditional_update`, `space_status_operations_no_delete`, `space_status_operations_no_replace`

### `parties`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `party_kind` | `VARCHAR` | No | — | — |
| `display_name` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `archived_at` | `VARCHAR` | Yes | — | — |
| `revision` | `INTEGER` | No | `'1'` | — |

- **Indexes & uniqueness:** INDEX `parties_active_name` (`archived_at`, `display_name`)
- **Check constraints:** `party_kind IN ('individual', 'organization')`; `length(trim(display_name)) > 0`; `typeof(revision) = 'integer' AND revision >= 1`

### `party_contact_methods`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `party_id` | `VARCHAR` | No | — | FK → `parties`.`id` |
| `method_kind` | `VARCHAR` | No | — | — |
| `display_value` | `VARCHAR` | No | — | — |
| `normalized_value` | `VARCHAR` | No | — | — |
| `extension` | `VARCHAR` | Yes | — | — |
| `label` | `VARCHAR` | Yes | — | — |
| `status` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `archived_at` | `VARCHAR` | Yes | — | — |
| `is_primary` | `BOOLEAN` | No | `'0'` | — |

- **Indexes & uniqueness:** UNIQUE INDEX `party_contact_methods_one_primary` (`party_id`, `method_kind`) `WHERE status = 'active' AND is_primary = 1`; UNIQUE INDEX `party_contact_methods_one_active_value` (`party_id`, `method_kind`, `normalized_value`, `None`) `WHERE status = 'active'`; INDEX `party_contact_methods_party_status` (`party_id`, `status`)
- **Check constraints:** `method_kind IN ('email', 'phone', 'mailing_address')`; `status IN ('active', 'archived')`; `length(trim(display_value)) > 0`; `(status = 'active' AND archived_at IS NULL) OR (status = 'archived' AND archived_at IS NOT NULL)`; `method_kind = 'phone' OR extension IS NULL`; `is_primary IN (0, 1)`; `status = 'active' OR is_primary = 0`

### `party_command_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `party_id` | `VARCHAR` | No | — | FK → `parties`.`id` |
| `contact_method_id` | `VARCHAR` | Yes | — | FK → `party_contact_methods`.`id` |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `action` | `VARCHAR` | No | — | — |
| `request_json` | `VARCHAR` | No | — | — |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `expected_revision` | `INTEGER` | No | — | — |
| `resulting_revision` | `INTEGER` | No | — | — |
| `result_json` | `VARCHAR` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `party_command_operations_party` (`party_id`, `created_at`)
- **Check constraints:** `action IN ('create','patch','archive','restore','contact_add','contact_update','contact_archive','contact_restore')`; `(action IN ('contact_add','contact_update','contact_archive','contact_restore') AND contact_method_id IS NOT NULL) OR (action IN ('create','patch','archive','restore') AND contact_method_id IS NULL)`; `typeof(expected_revision) = 'integer' AND expected_revision >= 0`; `typeof(resulting_revision) = 'integer' AND resulting_revision IN (expected_revision, expected_revision + 1) AND resulting_revision >= 1`; `action IN ('patch','contact_update') OR resulting_revision = expected_revision + 1`; `(action = 'create' AND expected_revision = 0) OR (action != 'create' AND expected_revision >= 1)`; `length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`; `json_valid(request_json) AND json_valid(result_json)`
- **Triggers:** `epm_closed_party_command_operations`, `party_command_operations_no_delete`, `party_command_operations_no_replace`, `party_command_operations_no_update`

### `tenant_profiles`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `party_id` | `VARCHAR` | No | — | PK; FK → `parties`.`id` |
| `preferred_contact_method_id` | `VARCHAR` | Yes | — | FK → `party_contact_methods`.`id` |
| `do_not_contact` | `INTEGER` | No | — | — |
| `official_ids_json` | `VARCHAR` | No | `'[]'` | — |
| `revision` | `INTEGER` | No | `'1'` | — |
| `notes` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `archived_at` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** INDEX `tenant_profiles_active_name` (`archived_at`)
- **Check constraints:** `do_not_contact IN (0, 1)`; `json_valid(official_ids_json) AND json_type(official_ids_json) = 'array' AND json_array_length(official_ids_json) <= 10`; `typeof(revision) = 'integer' AND revision >= 1`

### `tenant_command_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `party_id` | `VARCHAR` | No | — | FK → `tenant_profiles`.`party_id` |
| `action` | `VARCHAR` | No | — | — |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_json` | `VARCHAR` | No | — | — |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `expected_revision` | `INTEGER` | No | — | — |
| `resulting_revision` | `INTEGER` | No | — | — |
| `result_json` | `VARCHAR` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `tenant_command_operations_party` (`party_id`, `created_at`)
- **Check constraints:** `action IN ('create','designate','patch','archive','restore','resolve_contact')`; `typeof(expected_revision) = 'integer' AND expected_revision >= 0`; `typeof(resulting_revision) = 'integer' AND resulting_revision >= 1 AND resulting_revision IN (expected_revision, expected_revision + 1)`; `(action IN ('create','designate') AND expected_revision = 0) OR (action NOT IN ('create','designate') AND expected_revision >= 1)`; `action = 'patch' OR resulting_revision = expected_revision + 1`; `length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`; `json_valid(request_json) AND json_valid(result_json)`
- **Triggers:** `epm_closed_tenant_command_operations`, `tenant_command_operations_no_delete`, `tenant_command_operations_no_replace`, `tenant_command_operations_no_update`

### `provider_profiles`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `party_id` | `VARCHAR` | No | — | PK; FK → `parties`.`id` |
| `selection_status` | `VARCHAR` | No | — | — |
| `selection_reason` | `VARCHAR` | Yes | — | — |
| `notes` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `archived_at` | `VARCHAR` | Yes | — | — |
| `revision` | `INTEGER` | No | `'1'` | — |
| `official_ids_json` | `VARCHAR` | No | `'[]'` | — |

- **Indexes & uniqueness:** INDEX `provider_profiles_selection` (`archived_at`, `selection_status`)
- **Check constraints:** `json_valid(official_ids_json) AND json_type(official_ids_json) = 'array' AND json_array_length(official_ids_json) <= 10`; `typeof(revision) = 'integer' AND revision >= 1`; `selection_status IN ('neutral', 'preferred', 'avoid')`; `selection_status != 'avoid' OR (selection_reason IS NOT NULL AND length(trim(selection_reason)) > 0)`

### `provider_categories`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `display_name` | `VARCHAR` | No | — | — |
| `normalized_name` | `VARCHAR` | No | — | — |
| `description` | `VARCHAR` | Yes | — | — |
| `display_order` | `INTEGER` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `archived_at` | `VARCHAR` | Yes | — | — |
| `archive_reason` | `VARCHAR` | Yes | — | — |
| `create_idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `create_request_fingerprint` | `VARCHAR` | No | — | — |
| `revision` | `INTEGER` | No | `'1'` | — |

- **Indexes & uniqueness:** INDEX `provider_categories_active_order` (`archived_at`, `display_order`, `normalized_name`, `id`); UNIQUE INDEX `provider_categories_one_active_name` (`normalized_name`) `WHERE archived_at IS NULL`
- **Check constraints:** `typeof(revision) = 'integer' AND revision >= 1`; `length(trim(display_name)) BETWEEN 1 AND 160`; `display_order >= 0`; `(archived_at IS NULL AND archive_reason IS NULL) OR (archived_at IS NOT NULL AND archive_reason IS NOT NULL AND length(trim(archive_reason)) BETWEEN 1 AND 1000)`

### `provider_category_assignments`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `provider_party_id` | `VARCHAR` | No | — | FK → `provider_profiles`.`party_id` |
| `category_id` | `VARCHAR` | No | — | FK → `provider_categories`.`id` |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `archived_at` | `VARCHAR` | Yes | — | — |
| `archive_reason` | `VARCHAR` | Yes | — | — |
| `create_idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `create_request_fingerprint` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `provider_category_assignments_provider_status` (`provider_party_id`, `archived_at`, `category_id`); INDEX `provider_category_assignments_category_status` (`category_id`, `archived_at`, `provider_party_id`); UNIQUE INDEX `provider_category_assignments_one_active_pair` (`provider_party_id`, `category_id`) `WHERE archived_at IS NULL`
- **Check constraints:** `(archived_at IS NULL AND archive_reason IS NULL) OR (archived_at IS NOT NULL AND archive_reason IS NOT NULL AND length(trim(archive_reason)) BETWEEN 1 AND 1000)`

### `provider_services`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `party_id` | `VARCHAR` | No | — | FK → `provider_profiles`.`party_id` |
| `display_name` | `VARCHAR` | No | — | — |
| `normalized_name` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `archived_at` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `provider_services_one_active_name` (`party_id`, `normalized_name`) `WHERE archived_at IS NULL`; INDEX `provider_services_party_status` (`party_id`, `archived_at`)
- **Check constraints:** `length(trim(display_name)) > 0`

### `provider_service_areas`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `party_id` | `VARCHAR` | No | — | FK → `provider_profiles`.`party_id` |
| `display_name` | `VARCHAR` | No | — | — |
| `normalized_name` | `VARCHAR` | No | — | — |
| `country_code` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `archived_at` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** UNIQUE INDEX `provider_service_areas_one_active_name` (`party_id`, `normalized_name`, `country_code`) `WHERE archived_at IS NULL`; INDEX `provider_service_areas_party_status` (`party_id`, `archived_at`)
- **Check constraints:** `length(trim(display_name)) > 0`; `country_code = '' OR (length(country_code) = 2 AND country_code = upper(country_code) AND country_code GLOB '[A-Z][A-Z]')`

### `provider_references`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `party_id` | `VARCHAR` | No | — | FK → `provider_profiles`.`party_id` |
| `reference_name` | `VARCHAR` | Yes | — | — |
| `organization_name` | `VARCHAR` | Yes | — | — |
| `relationship` | `VARCHAR` | Yes | — | — |
| `email` | `VARCHAR` | Yes | — | — |
| `phone` | `VARCHAR` | Yes | — | — |
| `notes` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `archived_at` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** INDEX `provider_references_party_status` (`party_id`, `archived_at`)
- **Check constraints:** `length(trim(coalesce(reference_name, ''))) > 0 OR length(trim(coalesce(organization_name, ''))) > 0 OR length(trim(coalesce(relationship, ''))) > 0`

### `provider_reputation_links`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `party_id` | `VARCHAR` | No | — | FK → `provider_profiles`.`party_id` |
| `source_kind` | `VARCHAR` | No | — | — |
| `source_name` | `VARCHAR` | Yes | — | — |
| `normalized_source_key` | `VARCHAR` | No | — | — |
| `url` | `VARCHAR` | No | — | — |
| `normalized_url` | `VARCHAR` | No | — | — |
| `notes` | `VARCHAR` | Yes | — | — |
| `last_checked_on` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `archived_at` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** INDEX `provider_reputation_links_party_status` (`party_id`, `archived_at`); UNIQUE INDEX `provider_reputation_links_one_active_source` (`party_id`, `normalized_source_key`) `WHERE archived_at IS NULL`; UNIQUE INDEX `provider_reputation_links_one_active_url` (`party_id`, `normalized_url`) `WHERE archived_at IS NULL`
- **Check constraints:** `source_kind IN ('google', 'yelp', 'angi', 'other')`; `(source_kind IN ('google', 'yelp', 'angi') AND source_name IS NULL) OR (source_kind = 'other' AND source_name IS NOT NULL AND length(trim(source_name)) > 0)`; `length(trim(normalized_source_key)) > 0`; `length(trim(url)) > 0`; `length(trim(normalized_url)) > 0`

### `provider_work_history`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `party_id` | `VARCHAR` | No | — | FK → `provider_profiles`.`party_id` |
| `property_id` | `VARCHAR` | Yes | — | FK → `properties`.`id` |
| `performed_on` | `VARCHAR` | No | — | — |
| `summary` | `VARCHAR` | No | — | — |
| `outcome_notes` | `VARCHAR` | Yes | — | — |
| `created_at` | `VARCHAR` | No | — | — |
| `updated_at` | `VARCHAR` | No | — | — |
| `archived_at` | `VARCHAR` | Yes | — | — |

- **Indexes & uniqueness:** INDEX `provider_work_history_party_status` (`party_id`, `archived_at`, `performed_on`); INDEX `provider_work_history_property` (`property_id`, `archived_at`)
- **Check constraints:** `length(trim(summary)) > 0`

### `provider_command_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `party_id` | `VARCHAR` | No | — | FK → `provider_profiles`.`party_id` |
| `action` | `VARCHAR` | No | — | — |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_json` | `VARCHAR` | No | — | — |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `expected_revision` | `INTEGER` | No | — | — |
| `resulting_revision` | `INTEGER` | No | — | — |
| `result_json` | `VARCHAR` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `provider_command_operations_party` (`party_id`, `created_at`)
- **Check constraints:** `action IN ('create','designate','patch','archive','restore','assignment_create','assignment_archive','assignment_restore','service_create','service_update','service_archive','service_restore','area_create','area_update','area_archive','area_restore','work_create','work_update','work_archive','work_restore','reference_create','reference_update','reference_archive','reference_restore','reputation_create','reputation_update','reputation_archive','reputation_restore')`; `typeof(expected_revision) = 'integer' AND expected_revision >= 0`; `typeof(resulting_revision) = 'integer' AND resulting_revision >= 1 AND resulting_revision IN (expected_revision, expected_revision + 1)`; `(action IN ('create','designate') AND expected_revision = 0) OR (action NOT IN ('create','designate') AND expected_revision >= 1)`; `action IN ('patch','service_update','area_update','work_update','reference_update','reputation_update','assignment_archive','assignment_restore') OR resulting_revision = expected_revision + 1`; `length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`; `json_valid(request_json) AND json_valid(result_json)`
- **Triggers:** `epm_closed_provider_command_operations`, `provider_command_operations_no_delete`, `provider_command_operations_no_replace`, `provider_command_operations_no_update`

### `provider_category_command_operations`

| Column | Type | Nullable | Default | Keys / References |
| --- | --- | --- | --- | --- |
| `id` | `VARCHAR` | No | — | PK |
| `category_id` | `VARCHAR` | No | — | FK → `provider_categories`.`id` |
| `action` | `VARCHAR` | No | — | — |
| `idempotency_key` | `VARCHAR` | No | — | UNIQUE |
| `request_json` | `VARCHAR` | No | — | — |
| `request_fingerprint` | `VARCHAR` | No | — | — |
| `expected_revision` | `INTEGER` | No | — | — |
| `resulting_revision` | `INTEGER` | No | — | — |
| `result_json` | `VARCHAR` | No | — | — |
| `correlation_id` | `VARCHAR` | No | — | — |
| `created_at` | `VARCHAR` | No | — | — |

- **Indexes & uniqueness:** INDEX `provider_category_command_operations_category` (`category_id`, `created_at`)
- **Check constraints:** `action IN ('create','patch','archive','restore')`; `typeof(expected_revision) = 'integer' AND expected_revision >= 0`; `typeof(resulting_revision) = 'integer' AND resulting_revision >= 1 AND resulting_revision IN (expected_revision, expected_revision + 1)`; `(action IN ('create') AND expected_revision = 0) OR (action NOT IN ('create') AND expected_revision >= 1)`; `action != 'create' OR resulting_revision = expected_revision + 1`; `length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'`; `json_valid(request_json) AND json_valid(result_json)`
- **Triggers:** `epm_closed_provider_category_command_operations`, `provider_category_command_operations_no_delete`, `provider_category_command_operations_no_replace`, `provider_category_command_operations_no_update`
