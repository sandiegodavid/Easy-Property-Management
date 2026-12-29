# Admin operations, audit and protection observations

[Database schema master](overview.md) · [Shared conventions](overview.md)

Part of the schema master. Proposed hosted tables are design contracts, not claims of implemented schema. Executable definitions belong exclusively under `application/database/`; see [resource ownership](overview.md#required-schema-definition-location).

H02 delivers these tables in the complete main-Admin structural baseline. H04 retains
operation/audit/provisioning behavior and H05 owns workspace recovery reporting;
creating the schema neither starts operations nor claims recovery protection.

In this guide: [`operations` — H04 supported manual effects](#operations--h04-supported-manual-effects) · [`operation_events` — H04](#operation_events--h04) · [`admin_audit` — H03/H04](#admin_audit--h03h04) · [`operator_source_observations` — H04](#operator_source_observations--h04) · [`workspace_recovery_status` — H05](#workspace_recovery_status--h05) · [`provisioning_jobs`](#provisioning_jobs) · [`provisioning_receipts`](#provisioning_receipts) · [`invitation_outbox`](#invitation_outbox) · [`admission_attempts`](#admission_attempts) · [`capacity_refresh_requests`](#capacity_refresh_requests)

```mermaid
erDiagram
    OPERATORS o|--o{ OPERATIONS : operator_id
    COMPONENT_DEPLOYMENTS o|--o{ OPERATIONS : component_deployment_id
    ADMIN_PRINCIPALS o|--o{ OPERATIONS : actor_principal_id
    OPERATIONS ||--o{ OPERATION_EVENTS : operation_id
    OPERATIONS o|--o{ ADMIN_AUDIT : operation_id
    OPERATORS o|--o{ ADMIN_AUDIT : operator_id
    OPERATORS ||--o| OPERATOR_SOURCE_OBSERVATIONS : "operator_id, workspace_id"
    OPERATORS ||--o| WORKSPACE_RECOVERY_STATUS : "operator_id, workspace_id"
```

### `operations` — H04 supported manual effects

Tracks one admitted Admin/infrastructure action from immutable intent through verified
outcome, including interrupted or unknown results. Its identity supports safe retry;
workspace and Admin backup/restore have separate owning operation tables.

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `operation_id` | `ID` | No | — | Original owning operation identity; see local FK or logical-reference rules. PK. |
| `operator_id` | `ID` | Yes | — | Operator identity; see table scope and relationship rules. FK operators. |
| `component_deployment_id` | `ID` | Yes | — | Scoped component deployment assignment identity. FK component_deployments. |
| `kind` | `TEXT` | No | — | Typed operation/effect kind; see allowed values below. (`provision`, `repair_runtime`, `disable`, `enable`, `rebind`, `retire`, `maintenance_release`, `reissue_invitation`, `refresh_source`, `apply_policy`, `check_integrity`, `remediate_integrity`, `stage_break_glass_primary_transfer`, `break_glass_primary_transfer`, `cancel_break_glass_primary_transfer`). |
| `idempotency_key` | `TEXT` | No | — | Stable caller key identifying the original semantic request. |
| `request_hash` | `HASH` | No | — | Hash of the canonical consequential request parameters. |
| `request_json` | `TEXT` | No | — | Bounded canonical non-secret request for safe replay/reconciliation. |
| `actor_principal_id` | `ID` | Yes | — | Admin principal authorizing the operation, when applicable. FK admin_principals. |
| `system_actor` | `REF` | Yes | — | Registered system actor for an automated operation. |
| `expected_revision` | `REV` | Yes | — | Owning revision expected by the command. |
| `access_epoch` | `REV` | Yes | — | Access authority fence; stale operations must not override it. |
| `state` | `TEXT` | No | — | Lifecycle state; see table-specific values and transition rules. (`pending`, `running`, `needs_attention`, `unknown`, `succeeded`, `failed`). |
| `effect_reference` | `REF` | Yes | — | Reference to verified external/source effect evidence. |
| `result_json` | `TEXT` | Yes | — | Bounded typed original operation result; excludes secrets. |
| `error_code` | `TEXT` | Yes | — | Safe classified failure code. |
| `created_at` | `TIME` | No | — | Creation time. |
| `updated_at` | `TIME` | No | — | Most recent update time. |
| `revision` | `REV` | No | — | Optimistic concurrency revision. |

UNIQUE `(kind, idempotency_key)` deployment-wide. Require exactly one non-null actor
among actor_principal_id and system_actor. These are main Admin/infrastructure operations;
backup/restore records do not belong here. Admin backup/restore uses the separate
Admin recovery DB; workspace backup/restore uses its own operator recovery DB.
Workspace recovery likewise requires no main Admin DB transaction or availability. Runtime repair instead uses kind=repair_runtime,
with current operator/workspace, resource binding, compatible release and expected fence
in its canonical request. It replaces only the runtime, preserves all business/auth/
recovery data and account identity, and cannot authorize a restore or initialize an
empty portfolio. Original operation/host receipts provide safe repair retry proof.
Schema-validated allowlisted request/result <=16 KiB each, no business content/secrets.
Persist the canonical non-secret intent alongside its hash so retry never reconstructs
old parameters from a subsequently changed assignment. For `provision`, the request
contains `initial_data` (`empty` by default, or `synthetic`), with the selected seed
bundle/version reference when synthetic. Include these in the semantic request hash.
The same request records `capacity_profile_ref` and a typed `admission_commitment`
covering reserved warm memory/CPU and physical workspace/control/scratch byte/inode
budgets. Admission checks active plus pending/unknown commitments in one control
transaction; no hard-coded five-operator limit or duplicate capacity ledger is added.
Five is an initial qualification target. Release commitments only after verified
cleanup/reconciliation; retained data allocations remain counted.
This is historical provisioning intent, not an operator mode or continuing entitlement.
After enablement all operators follow the same access, tier and business rules; never
branch runtime behavior on how their starting records were created. Replaying a completed
provisioning operation returns its result and cannot seed again or overwrite live data. Terminal
result immutable; unknown is not failed. Operator ID required for operator effects, including workspace-scoped releases;
validate it matches the referenced component assignment. Null operator is allowed for a deployment-scoped component release, not for
backup/restore operations owned by another store. A release operation
pins component_deployment_id, target release and expected assignment revision in its
canonical request; a scope mismatch is rejected by the owning transaction. Index `(operator_id, created_at, operation_id)`
and `(state, updated_at, operation_id)`. H04 manually invokes supported tools with this
identity; no job scheduler/lease/step journal required for optional synthetic seeding.

### `operation_events` — H04

Provides ordered, safe progress messages for an operation’s status view. It complements
the operation’s current state without storing raw process logs or a business-write journal.

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `operation_id` | `ID` | No | — | Original owning operation identity; see local FK or logical-reference rules. FK operations. |
| `sequence` | `INTEGER` | No | — | Monotonic event number within an operation. > 0. |
| `event_code` | `TEXT` | No | — | Safe typed progress/result event. |
| `safe_summary` | `TEXT` | No | — | Bounded operator-safe event description. |
| `recorded_at` | `TIME` | No | — | Time the record or event was persisted. |

PK `(operation_id, sequence)`.
Append-only coarse operator-safe progress/result, not raw subprocess logs. Events and
operation status commit together; cursor on PK. This is bounded lifecycle evidence,
not a per-business-write or synthetic-seed replay journal.

### `admin_audit` — H03/H04

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `audit_id` | `ID` | No | — | Immutable audit event identity. PK. |
| `actor_ref` | `REF` | No | — | Safe identity reference for the attributed actor. |
| `action` | `TEXT` | No | — | Audited action code. |
| `operator_id` | `ID` | Yes | — | Operator identity; see table scope and relationship rules. FK operators. |
| `operation_id` | `ID` | Yes | — | Original owning operation identity; see local FK or logical-reference rules. FK operations. |
| `recorded_at` | `TIME` | No | — | Time the record or event was persisted. |
| `safe_facts_json` | `TEXT` | No | — | Bounded allowlisted non-secret audit facts. (<=8 KiB). |

Append-only, allowlisted IDs/revisions/status only; no token/email/body dumps.
Indexes `(operator_id, recorded_at, audit_id)` and `(operation_id)`.
Owning mutation/result/audit commit together; audit failure rolls back its transaction.
Cross-store effects get independent source receipts, not fictitious central atomicity.

### `operator_source_observations` — H04

Admin caches effective access, operational storage and [unit measurements](../hosting/design/mvp/workspace-subscriptions.md#count-the-resulting-portfolio).
Explicit refreshes and bounded background inspections use the same projection writer.
Provisioning and claim receipts initialize or update access independently. Directory,
aggregate and detail reads use the Admin snapshot alone.

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `operator_id` | `ID` | No | — | PK; FK `(operator_id, workspace_id)` to `operators`. |
| `workspace_id` | `ID` | No | — | Logical owning workspace; FK `(operator_id, workspace_id)` to `operators`. |
| `access_epoch` | `REV` | No | — | Verified reporting source epoch. Reads exclude other epochs. |
| `unit_binding_id` | `ID` | Yes | — | Registered source binding for the report. |
| `resource_generation` | `REV` | Yes | — | Workspace generation within this binding. |
| `applied_policy_revision` | `REV` | Yes | — | Applied revision verified against the confirmed Admin assignment and source receipt. |
| `active_units` | `COUNT` | Yes | — | Last successful count in this epoch and generation. Zero is a measured value. |
| `unit_measured_at` | `TIME` | Yes | — | Time of that count, retained on failure. |
| `unit_reported_at` | `TIME` | Yes | — | Capture time of the last accepted report, including unavailable measurements. |
| `unit_source_revision` | `REV` | Yes | — | Ordering watermark independent of access and storage failures. |
| `unit_state` | `CODE` | Yes | — | Null before reporting, otherwise known, stale or unavailable. |
| `unit_overage_since` | `TIME` | Yes | — | Source overage start used for review after 30 days with fresh, matching terms and counts. |
| `effective_enabled` | `BOOLEAN` | Yes | — | Cached source `effective_access = enabled` state when known/stale. |
| `usage_bytes` | `COUNT` | Yes | — | Cached combined logical SQLite + retained local file usage bytes when known/stale. |
| `usable_bytes` | `POSITIVE` | Yes | — | Nullable cached logical allowance bytes (`NULL` under `unmetered_fair_use` in `STORAGE-001.4`). |
| `sqlite_bytes` | `COUNT` | Yes | — | Nullable measured committed SQLite database bytes (`STORAGE-001.5`); `NULL` when unavailable. |
| `r2_dedup_bytes` | `COUNT` | Yes | — | Nullable measured deduplicated R2 evidence bytes (`STORAGE-001.5`); `NULL` when unavailable. |
| `r2_object_count` | `COUNT` | Yes | — | Nullable measured distinct R2 evidence object count (`STORAGE-001.5`); `NULL` when unavailable. |
| `degraded_modules_json` | `TEXT` | Yes | — | Nullable bounded JSON array (`<= 2048` bytes) of canonical Tier 2 degraded module keys for `O(1)` Admin list/detail integrity projection (`ck_source_obs_degraded_modules`). |
| `source_revision` | `REV` | Yes | — | Source revision at observation capture when known/stale. |
| `observed_at` | `TIME` | Yes | — | Timestamp of source capture when known/stale; `checked_at >= observed_at`. |
| `checked_at` | `TIME` | No | — | Timestamp Admin last evaluated or recorded the observation. |
| `freshness_state` | `TEXT` | No | — | CHECK `known`, `stale`, `unknown`, or `unavailable`. |
| `revision` | `REV` | No | — | Monotonic Admin projection revision. |

The `ck_unit_observation` check constrains the eight unit-observation fields (`unit_binding_id`
through `unit_state`) to be null before reporting; `unit_overage_since` is a ninth nullable
column governed by service and overage-review logic.
A reported state requires binding, generation, policy revision, report time and source
revision. Unavailable requires null count and measurement time. Known and stale require
both, with measurement time no later than report time. Reads also treat a superseded
policy or a measurement at least three minutes old as stale. No new index or trigger.

When `freshness_state` is `unknown` or `unavailable`, access and storage columns (including
`sqlite_bytes`, `r2_dedup_bytes`, and `r2_object_count`) must be `NULL`; when `known` or
`stale`, core observed columns (`effective_enabled`, `usage_bytes`, `source_revision`,
`observed_at`) must be non-null while `usable_bytes`, `sqlite_bytes`, `r2_dedup_bytes`, and
`r2_object_count` may be `NULL` when not measured. Indexes
`(freshness_state, checked_at, operator_id)` and `(operator_id, workspace_id)` support
bounded directory reads and FK checks.

### `workspace_recovery_status` — H05

Gives Admin a compact, asynchronously reported view of each workspace’s protection
health. It is a monitoring projection, not the backup catalog or authority to start
or authorize a workspace restore.

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `operator_id` | `ID` | No | — | PK/FK operators; one latest summary per operator. |
| `workspace_id` | `ID` | No | — | Logical owning workspace; validate against registry assignment. |
| `source_epoch` | `REV` | No | — | Verified reporting source incarnation/fence. |
| `source_revision` | `REV` | No | — | Monotonic recovery-store observation revision within that epoch. |
| `latest_point_ref` | `REF` | Yes | — | Logical local/off-host recovery point reference, not an Admin FK. |
| `captured_at` | `TIME` | Yes | — | Actual capture time of the latest protected point. |
| `verified_at` | `TIME` | Yes | — | Actual completed off-host verification time. |
| `checked_at` | `TIME` | No | — | Time the owning source last evaluated protection. |
| `observed_at` | `TIME` | No | — | Time Admin received the observation. |
| `dirty_since` | `TIME` | Yes | — | Earliest known unprotected committed change. |
| `protection_state` | `TEXT` | No | — | CHECK healthy, unchanged, overdue, unavailable or unknown. |
| `active_operation_ref` | `REF` | Yes | — | Logical local recovery operation for support/status. |
| `revision` | `REV` | No | — | Admin projection revision. |

Visibility only: async source-authenticated reports, no recovery authorization or queue.
Accept reports only for the current registered workspace/source epoch and increasing
source_revision. A stopped/unreachable source leaves the last observation stale/unknown,
not zero or healthy. Do not rewrite capture time on heartbeat. Admin outages do not stop
workspace backup or restore; retry publishing the newest summary afterward. Index
`(protection_state, observed_at, operator_id)` supports bounded monitoring.


## H07.1 · Automatic provisioning

Current greenfield baseline. Rows are retained. IDs refer to this deployment only. No plaintext tokens, credentials or provider responses.

### `provisioning_jobs`

PK provision operation. Immutable automatic intent through authorization_ref, nullable digest means empty. Deployment, operator/workspace and release FKs. One unfinished job per operator. Indexed by deployment/profile and state with due time or lease expiry. Only running jobs hold both lease fields. Fence and revision guard takeover.

| Column | Type | Nullable |
| --- | --- | --- |
| `operation_id` | `ID` | No |
| `deployment_id` | `ID` | No |
| `profile` | `CODE` | No |
| `operator_id` | `ID` | No |
| `workspace_id` | `ID` | No |
| `host_id` | `ID` | No |
| `mode` | `CODE` | No |
| `assignment_revision` | `REV` | No |
| `access_epoch` | `REV` | No |
| `release_id` | `ID` | No |
| `seed_digest` | `HASH` | Yes |
| `authorization_ref` | `REF` | No |
| `stage` | `CODE` | No |
| `state` | `CODE` | No |
| `attempt` | `COUNT` | No |
| `next_due_at` | `TIME` | Yes |
| `lease_owner` | `REF` | Yes |
| `lease_until` | `TIME` | Yes |
| `fence` | `COUNT` | No |
| `last_reason` | `CODE` | Yes |
| `revision` | `REV` | No |

### `provisioning_receipts`

Append-only effect PK, unique operation/stage/target revision. Job FK supplies profile and deployment. Require matching running stage and fence. Evidence stays with its issuing authority.

| Column | Type | Nullable |
| --- | --- | --- |
| `effect_id` | `ID` | No |
| `operation_id` | `ID` | No |
| `stage` | `CODE` | No |
| `target_revision` | `REV` | No |
| `fingerprint` | `HASH` | No |
| `fence` | `REV` | No |
| `evidence_ref` | `REF` | No |
| `recorded_at` | `TIME` | No |

### `invitation_outbox`

[H07.6 invitation delivery](../hosting/design/mvp/automated-provisioning.md). One row per generation. The immutable fields are invitation_id (PK and invitations FK), operation_id (provisioning_jobs FK), generation (unique with operation_id), registry_watermark, unique provider_key and nullable unique reissue_key (hash of operation and request key).

Mutable fields include revision, state, sealed_payload, reserved_at (rolling budget), checkpoint_ref, retry_at and unique provider_id. All except revision and state are nullable. Pending requires ciphertext. Sending, uncertain, accepted, delivered and bounced require a reservation and checkpoint. Accepted, delivered, bounced and suppressed forbid ciphertext. Failed is also supported. The outbox_owner trigger checks assignment ownership on insert. The outbox_suppress trigger clears ciphertext and suppresses the generation on invitation expiry, revocation or claim. The outbox_due index covers state, retry_at and invitation_id. The outbox_budget index covers reserved_at. Dispatch evidence lives in the separate recovery journal.

| Column | Type | Nullable |
| --- | --- | --- |
| `invitation_id` | `ID` | No |
| `operation_id` | `ID` | No |
| `generation` | `REV` | No |
| `registry_watermark` | `REV` | No |
| `provider_key` | `HASH` | No |
| `sealed_payload` | `TEXT` | Yes, except pending |
| `state` | `CODE` | No |
| `revision` | `REV` | No |
| `reserved_at` | `TIME` | Yes |
| `checkpoint_ref` | `REF` | Yes |
| `provider_id` | `REF` | Yes |
| `retry_at` | `TIME` | Yes |
| `reissue_key` | `HASH` | Yes |
| `claim_id` | `ID` | Yes |
| `claim_hash` | `HASH` | Yes |
| `claim_subject` | `TEXT` | Yes |
| `claim_phase` | `CODE` | Yes |
| `binding_receipt` | `REF` | Yes |
| `activation_receipt` | `REF` | Yes |

[H07.7 claim reservation and activation](../hosting/design/mvp/automated-provisioning.md#claim-reservation-and-recovery) reserves a unique command ID, fingerprint, subject and phase together. The five `_once` update guards freeze the ID, hash, subject and both receipts once recorded. Phases are reserved, dispatching, unknown, bound, committed, active, attention, refused, expired and revoked. Bound, committed and active require a binding receipt. Only active requires and permits an activation receipt. Partial unique indexes `live_claim_claim_subject` and `live_claim_operation_id` exclude expired, revoked and refused generations. Attention retains both reservations.

### H07.1 constraints and access paths

- Jobs bind a pending provision operation, assignment revision, epoch, workspace and release on insert. Profile is `hosted` or `local_docker` throughout a store. Mode is `automatic`. No job means no automatic authority. States are pending (due time required), running (positive fence), waiting, needs_attention, succeeded and failed. Only the last two release the unique active slot. Revisions advance by one, fences never decrease and a new running owner needs a higher fence.
- Stages are reserve, prepare, initialize, verify, protect, ready, protect_dispatch, send, claim and activate. Receipt insertion requires an unexpired running lease at the recorded time. The database checks ownership. The worker must separately verify external evidence.
- `jobs_next_due_at` and `jobs_lease_until` use deployment, profile, state, timestamp and operation. `jobs_directory` uses deployment, state and operator. `jobs_operator` covers manual exclusions by operator and operation. `jobs_active` is partial and unique. Existing operation events retain operation/sequence order.
- Outbox inserts require a successful job and matching invitation operator and epoch. States are pending, sending, accepted, delivered, bounced, uncertain, suppressed and failed. All three tables reject deletion and replacement. No implicit dispatch or job synthesis occurs.

## H07.2 · Reviewed admission (development)

### `admission_attempts`

Retained operation PK, unique idempotency key and unique review reference. Deployment and principal FKs bind the reviewing Admin. The profile is hosted or local_docker. The attempts_actor index covers principal and creation time. Expiry is exactly 900,000 ms after creation. Only an open attempt can transition to committed or closed. Other fields are immutable and deletion and replacement are rejected.

| Column | Type | Nullable |
| --- | --- | --- |
| `operation_id` | ID | No |
| `idempotency_key` | ID | No |
| `deployment_id` | ID | No |
| `profile` | CODE | No |
| `principal_id` | ID | No |
| `review_ref` | ID | No |
| `draft_hash` | HASH | No |
| `decision_hashes` | JSON | No |
| `created_at` | TIME | No |
| `expires_at` | TIME | No |
| `state` | CODE | No |

### `capacity_refresh_requests`

One request per deployment (PK and control metadata FK). The revision identifies the snapshot visible at request time, or zero if none exists. A newer complete publication measured at or after the request consumes it transactionally. This request conveys no measurement or admission authority.

| Column | Type | Nullable |
| --- | --- | --- |
| `deployment_id` | ID | No |
| `requested_at` | TIME | No |
| `snapshot_revision` | COUNT | No |
