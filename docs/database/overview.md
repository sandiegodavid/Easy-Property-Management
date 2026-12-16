# Database schema overview

<a id="store-ownership-conventions-and-relationships"></a>
<a id="schema-master-and-navigation"></a>

This overview and the linked store dictionaries form the schema master. Each table
has one owning definition. Keep table/column descriptions in those dictionaries and
executable definitions under `application/database/`; feature designs reference them.
Separate guides do not merge databases or change their ownership.

The project remains greenfield through AI triage delivery. Migration work is out of
scope until then. See the [project lifecycle](../PROJECT_LIFECYCLE.md) and
[lifecycle and validation](lifecycle-and-validation.md).

The H07.7 development baseline stores first-sign-in commands in the [Admin outbox](admin-operations.md#invitation_outbox) and the acknowledged revision in [Operator access](operator-access.md#access_meta--h03h04). Business workspace data is unchanged.

## Start here

Read **this overview → the relevant store dictionary → lifecycle and validation**.
For Operator storage/access work, read Admin registry, host inventory and Operator
access together. The store map below links each dictionary and its implementation.

| Your question | Read |
| --- | --- |
| Who owns each store, and what exists? | [Store map](#store-boundaries-and-current-implementation) |
| Where may schema definitions live? | [Resource ownership rules](#required-schema-definition-location) |
| What types and persistence rules apply everywhere? | [Schema conventions](#schema-conventions) |
| How do I discover, initialize or package schemas? | [Schema resource guide](schema-resources.md) |
| How are stores populated, recovered and retained? | [Lifecycle and validation](lifecycle-and-validation.md) |

## Store boundaries and current implementation

Structural readiness is distinct from authentication, application readiness and
release qualification. Implemented baselines create no implicit operators, sessions,
policies or access grants. Planned resources remain unavailable until their owner
delivers and validates them.

| Store | Authority and permitted access | Current resources / implementation | Owning dictionary or guide |
| --- | --- | --- | --- |
| Operator business SQLite | Domain records, business audit and retained files. Only the owning Operator runtime; no Admin, session or billing tables. | Existing [business baseline](../../application/database/sqlite-migrations/versions/0001_initial_schema.py) and [environment](../../application/database/sqlite-migrations/env.py) include [late-fee tables and invariants](../modules/late-fees.md#persistence-and-commands) the [Conversation draft discard lifecycle](../modules/communications.md#draft-discard-lifecycle), and [Inspection history and evidence](../modules/inspections.md#inspection-history-and-evidence). | [Module guides](../README.md#current-modules) · [Persistence](../platform/persistence.md) |
| Main Admin SQLite | Central assignments, desired settings, Admin sessions, infrastructure operations/audit and non-authoritative protection summaries. Admin/control service only; gateway/control consumers use bounded owning ports. | [Admin resources](../../application/database/admin-migrations/): 27-table development baseline including H07.1 jobs, H07.2 admission and [H07.6 protected invitation delivery](admin-operations.md#invitation_outbox) (`admin_0001_initial`), original 22 tables live in Pilot 0 (`H02–H06`) with protected deployment binding, identity, admission, and control-plane services. | [Registry, policies and releases](admin-registry.md) · [Identity and login](admin-identity.md) · [Operations and audit](admin-operations.md) |
| Admin recovery SQLite | Platform/control backup catalog, checkpoints, restore operations/audit and authenticated recovery mode. Admin-owned, independent of the main Admin DB; no extra service or VM implied. | [Admin recovery baseline](../../application/database/admin-recovery-migrations/versions/admin_recovery_0001_initial.py): implemented six-table structural baseline (`admin_recovery_0001_initial`), live in Pilot 0 (`H05–H06`) with resource-derived validation and control backup/restore services. Separate private persistent directory. | [Admin recovery](admin-recovery.md) |
| Host inventory SQLite | Actual resource identities, Operator UID/GID allocations, ingress/fences and child-effect receipts for one host. Privileged agent owns the file; control service reads typed observations only. | [Inventory resources](../../application/database/host-inventory-migrations/): seven-table development baseline (`host_inventory_0001_initial`), original six tables live in Pilot 0 (`H02–H06`) with reservation/receipt adapters, auth-route projections, and scoped native effects. Protected configuration pins host/location. | [Host inventory](host-inventory.md) |
| Per-Operator hosted-access SQLite | Effective access/session authority, source fences and bounded storage admission. Owning runtime only; Admin/agent use authenticated typed commands. | [Access baseline](../../application/database/hosted-access-migrations/versions/access_0001_initial.py): nine tables (`access_0001_initial`), live in Pilot 0 (`H03–H06`) with resource-derived validation, session/step-up/usage services, and explicit binding; H07.7 development baseline adds `access_meta.claim_assignment_revision`. Runtime DDL is removed. | [Operator access, sessions and usage](operator-access.md) |
| Per-Operator recovery SQLite | Workspace backup checkpoints, catalog and restore operations. Operator service owns it through normal/authenticated recovery mode, independently of the replaceable business DB. | [Recovery baseline](../../application/database/recovery-migrations/versions/recovery_0001_initial.py): implemented six-table structural baseline (`recovery_0001_initial`), live in Pilot 0 (`H05–H06`) with resource-derived validation and backup/restore services. Separate private control directory persists with the container's resources. Local recovery need not depend on hosted login. | [Operator recovery](operator-recovery.md) |
| Immutable off-host manifests | Recovery object membership, integrity and key references. Catalog rows are verified projections, not another editable manifest; no table per backed-up object is required. | Verified live on Cloudflare R2 + GCP Cloud KMS in H06. | [Recovery design](../hosting/design/mvp/recovery.md) · [Lifecycle and retention](lifecycle-and-validation.md) |

Keep these boundaries even on one VM:

- No Operator mounts another Operator's tree, the Admin DB or host inventory.
- Cross-store IDs are logical references. Do not add cross-store FKs, SQLite ATTACH
  or an implied transaction across files; use owning commands and original receipts.
- Main Admin recovery state survives replacement of the main Admin DB. Operator
  access/recovery authority stays outside restored business data. There is no offline
  customer-workspace restore/decrypt command.
- Live credentials/keys stay outside business archives. Stored hashes and opaque
  references are not the reusable secret material itself.

## Required schema definition location

Each store has an independent versioned resource set under `application/database/`.
Table/column definitions, constraints, indexes, views/triggers and baseline/revision
DDL belong exclusively there, together with owning Alembic configuration/environment
and packaged resources. Revision files may be Python, following the business pattern;
the restriction concerns runtime DDL, not the migration file language.

Runtime services/adapters may invoke owning runners, reflect existing tables,
query/mutate records and validate installed schema identity. They must not create
an alternate schema with inline SQL/DDL, `Operations.create_table`, ORM
`metadata.create_all` or startup fallbacks under `apps/server/app/`, host-agent modules
or other runtime code. Derive structural fingerprints from the same owning resources;
tests use them too, rather than a separate handwritten validator/test schema.

The hosted-access runtime creator has been removed. Current initialization/validation
APIs and installed-resource failure behavior are documented once in the
[schema resource guide](schema-resources.md), with
[live hosted architecture](../hosting/ARCHITECTURE.md#2-state--store-ownership-6-sqlite-stores) in its
owning guide.

Development uses those same resources with isolated synthetic stores. All four
portals may run locally for development, without merging store/actor authority or
connecting fixtures to production. Production local Operator initializes only its
business/local resources, not hosted Admin/Tenant/Owner authority. See the
[deployment boundary](../hosting/design/mvp/scope.md#development-and-production-deployment-boundary).

## Schema conventions

### Shared types and values

| Convention | Meaning |
| --- | --- |
| `ID` | Canonical lowercase UUID stored as TEXT; never reused, including after retirement. |
| `REF` | Opaque TEXT, at most 1,024 characters; ASCII letters/digits, dot, underscore, colon and hyphen, beginning with a letter/digit. Resolve through registered identities, never caller-selected paths. |
| `HASH` | 64-character lowercase SHA-256 TEXT. |
| `TIME` | UTC epoch milliseconds as INTEGER. Convert external seconds/timestamps at the adapter boundary; business dates retain their domain conventions. |
| `COUNT` / `BYTES` | Nonnegative signed-64-bit INTEGER. |
| `REV` | Starts at 1; owning updates compare expected revision and increment atomically. No implicit SQL default unless explicitly declared. |
| Boolean / enum | Boolean INTEGER CHECK IN (0,1); enums use closed CHECK lists. |
| Column metadata | Dictionaries state nullability/defaults explicitly. `—` means callers must supply the value; no default is implied. |

Text bounds are 120 for names, 254 for email, 63 for slugs, 80 for status/error codes,
1,000 for explanations and 1,024 for object references. Shared idempotency keys use
1–120 registered-reference characters. Command/status/error codes use lowercase
letters/digits/underscore, beginning with a letter. Owners apply their closed
vocabularies, text normalization and reference resolution as well.

### Persistence and authority rules

- Enable SQLite foreign keys on every connection; use RESTRICT deletion unless the
  owning dictionary states otherwise. Policy and release versions are immutable.
- Each store has one owning writer authority, short immediate writes and deferred
  snapshot reads, using shared transaction/error/audit patterns.
- External effects carry original operation identity, semantic request hash and
  source fence. Never hold a SQLite transaction across network or host work.
- Check times, lengths, counts and required state-dependent fields. Persist bounded,
  typed/schema-validated JSON only in explicitly named fields; JSON validity alone
  is insufficient. Never store raw provider tokens, passwords, email-link secrets,
  session cookies or shell output in intent/result/audit records.
- The [shared hosted contracts](../platform/hosted-contracts.md) define canonical
  envelopes and hashes, not executable tables, authentication or durable effects.
  Owning repositories/services enforce those additional boundaries.

### `alembic_version` — each SQLite store

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `version_num` | `TEXT` | No | — | PK identifying the single installed owning Alembic revision. |

Exactly one row per store. Validate the actual resource-derived structure,
constraints/indexes and fingerprint as well as the revision; version text alone is
not readiness. The fingerprint is derived during validation, not another column or
editable registry in this table.

## Relationships

These are representative relationships, not a second full schema. Solid ER edges
are within the main Admin DB; exact columns/FKs remain in the owning dictionaries.

```mermaid
erDiagram
    STORAGE_POLICIES ||--o{ OPERATORS : desired_policy
    QUALIFIED_RELEASES ||--o{ COMPONENT_DEPLOYMENTS : component_release
    OPERATORS o|--o{ COMPONENT_DEPLOYMENTS : workspace_assignment
    OPERATORS ||--o{ INVITATIONS : enrolls
    ADMIN_PRINCIPALS ||--o{ ADMISSION_ATTEMPTS : reviews
    CONTROL_META ||--o| CAPACITY_REFRESH_REQUESTS : requests
    CONTROL_META ||--o{ ADMISSION_ATTEMPTS : scopes
    OPERATORS ||--o{ OPERATIONS : changes
    OPERATIONS ||--o| PROVISIONING_JOBS : authorizes
    PROVISIONING_JOBS ||--o{ PROVISIONING_RECEIPTS : references
    PROVISIONING_JOBS ||--o{ INVITATION_OUTBOX : queues
    INVITATIONS ||--o| INVITATION_OUTBOX : identifies
    OPERATIONS ||--o{ OPERATION_EVENTS : records
    OPERATORS ||--o| WORKSPACE_RECOVERY_STATUS : observes
    ADMIN_PRINCIPALS ||--o{ ADMIN_SESSIONS : authenticates
```

Cross-store arrows below are owning calls, observations or resource bindings, never
cross-store foreign keys or atomic commits.

```mermaid
flowchart LR
    A[Admin registry and desired settings] -->|typed operation and fence| I[Host inventory and actual bindings]
    A -->|owning commands| X[Operator service]
    I -->|pinned private resources| X
    X --> S[(Private hosted-access SQLite)]
    X --> B[(Business SQLite and files)]
    X --> R[(Private recovery SQLite)]
    X -->|consistent capture and verify| M[Immutable off-host workspace manifests]
    X -->|async protection summary only| A
    C[Admin backup and recovery engine] --> A
    C --> Q[(Separate Admin recovery SQLite)]
    C --> O[Off-host control manifests]
```

## Related references

[HOSTED-001 delivery](../hosting/design/mvp/delivery-plan.md#implementation-slices)
owns sequencing; the [hosted design](../hosting/design/HOSTED_MVP_DESIGN.md) owns
future MVP design and [Hosted Live Architecture](../hosting/ARCHITECTURE.md) records
the delivered Pilot 0 architecture. Design acceptance and shipped structure are distinct
from service, provider, native-host and final release qualification.

H03 D1–D16 were accepted November 13, 2026. Its accepted extensions are documented in
[central identity flow state](admin-identity.md#h03-flow-state),
[source authentication state](operator-access.md#h03-authentication-state) and
[protected auth routing](host-inventory.md#h03-authentication-routing-extension).
The current resource status is in the store map; detailed behavior/evidence belongs
in the owning guides rather than being repeated here.

Historical lookup aliases follow. Dated qualification records retain the paths and
hashes from their original commits; reorganizing current prose does not rewrite them.

<details>
<summary>Table lookup and historical anchors</summary>

These links preserve earlier schema-catalog entry points. Column definitions remain
in the owning dictionaries rather than being repeated here.

- <a id="pilot-0-admin-database"></a>[Pilot 0 Admin database](admin-registry.md#pilot-0-admin-database)
- <a id="control_meta--h04-initialization"></a>[`control_meta` — H02 protected initialization](admin-registry.md#control_meta--h02-protected-initialization)
- <a id="storage_policies--h04-free-policy"></a>[`storage_policies` — H04 Free policy](admin-registry.md#storage_policies--h04-free-policy)
- <a id="qualified_releases--h02-release-qualification"></a>[`qualified_releases` — H02 release qualification](admin-registry.md#qualified_releases--h02-release-qualification)
- <a id="component_deployments--h02-shared-admin-h04-operator-assignments"></a>[`component_deployments` — H02 shared Admin; H04 Operator assignments](admin-registry.md#component_deployments--h02-shared-admin-h04-operator-assignments)
- <a id="operators--h03h04-assignment-and-desired-state"></a>[`operators` — H03/H04 assignment and desired state](admin-registry.md#operators--h03h04-assignment-and-desired-state)
- <a id="access-state-decision-and-external-enforcement"></a>[Access-state decision and external enforcement](admin-registry.md#access-state-decision-and-external-enforcement)
- <a id="invitations--h03"></a>[`invitations` — H03](admin-identity.md#invitations--h03)
- <a id="admin_principals--h03"></a>[`admin_principals` — H03](admin-identity.md#admin_principals--h03)
- <a id="admin_sessions--h03"></a>[`admin_sessions` — H03](admin-identity.md#admin_sessions--h03)
- <a id="login_handoffs--h03-central-login"></a>[`login_handoffs` — H03 central login](admin-identity.md#login_handoffs--h03-central-login)
- <a id="operations--h04-supported-manual-effects"></a>[`operations` — H04 supported manual effects](admin-operations.md#operations--h04-supported-manual-effects)
- <a id="operation_events--h04"></a>[`operation_events` — H04](admin-operations.md#operation_events--h04)
- [H07.2 admission attempts and refresh requests](admin-operations.md#admission_attempts)
- [H07.1 jobs, step receipts and invitation outbox](admin-operations.md#h071--automatic-provisioning)
- <a id="admin_audit--h03h04"></a>[`admin_audit` — H03/H04](admin-operations.md#admin_audit--h03h04)
- <a id="workspace_recovery_status--h05"></a>[`workspace_recovery_status` — H05](admin-operations.md#workspace_recovery_status--h05)
- <a id="admin-recovery-database--h05"></a>[Admin recovery database — H05](admin-recovery.md#admin-recovery-database--h05)
- <a id="admin_recovery_meta--h05"></a>[`admin_recovery_meta` — H05](admin-recovery.md#admin_recovery_meta--h05)
- <a id="control_recovery_operations--h05"></a>[`control_recovery_operations` — H05](admin-recovery.md#control_recovery_operations--h05)
- <a id="control_recovery_points--h05"></a>[`control_recovery_points` — H05](admin-recovery.md#control_recovery_points--h05)
- <a id="control_restore_operations--h05"></a>[`control_restore_operations` — H05](admin-recovery.md#control_restore_operations--h05)
- <a id="control_backup_state--h05"></a>[`control_backup_state` — H05](admin-recovery.md#control_backup_state--h05)
- <a id="control_recovery_audit--h05"></a>[`control_recovery_audit` — H05](admin-recovery.md#control_recovery_audit--h05)
- <a id="pilot-0-protected-host-inventory--h02h04"></a>[Pilot 0 protected host inventory — H02/H04](host-inventory.md#pilot-0-protected-host-inventory--h02h04)
- <a id="host_identity"></a>[`host_identity`](host-inventory.md#host_identity)
- [`operator_principals`](host-inventory.md#operator_principals)
- <a id="resource_bindings"></a>[`resource_bindings`](host-inventory.md#resource_bindings)
- <a id="project_assignments--h02-if-project-quotas-qualify"></a>[`project_assignments` — H02 if project quotas qualify](host-inventory.md#project_assignments--h02-if-project-quotas-qualify)
- [`ingress_bindings`](host-inventory.md#ingress_bindings)
- [H07.1 protected provisioning effects](host-inventory.md#provisioning_effects)
- <a id="host_receipts"></a>[`host_receipts`](host-inventory.md#host_receipts)
- <a id="pilot-0-per-operator-access-store"></a>[Pilot 0 per-operator access store](operator-access.md#pilot-0-per-operator-access-store)
- <a id="access_meta--h03h04"></a>[`access_meta` — H03/H04](operator-access.md#access_meta--h03h04)
- <a id="access_sessions--h03"></a>[`access_sessions` — H03](operator-access.md#access_sessions--h03)
- <a id="access_receipts--h03h04"></a>[`access_receipts` — H03/H04](operator-access.md#access_receipts--h03h04)
- <a id="access_audit--h03"></a>[`access_audit` — H03](operator-access.md#access_audit--h03)
- <a id="usage_state--h04"></a>[`usage_state` — H04](operator-access.md#usage_state--h04)
- <a id="usage_reservations--h04"></a>[`usage_reservations` — H04](operator-access.md#usage_reservations--h04)
- <a id="draft_leases--h03-reuse-existing-unfinished-form-fencing"></a>[`draft_leases` — H03 reuse existing unfinished-form fencing](operator-access.md#draft_leases--h03-reuse-existing-unfinished-form-fencing)
- <a id="per-operator-recovery-store--h05-normal-and-recovery-modes"></a>[Per-operator recovery store — H05, normal and recovery modes](operator-recovery.md#per-operator-recovery-store--h05-normal-and-recovery-modes)
- <a id="recovery_meta--h05"></a>[`recovery_meta` — H05](operator-recovery.md#recovery_meta--h05)
- <a id="recovery_operations--h05"></a>[`recovery_operations` — H05](operator-recovery.md#recovery_operations--h05)
- <a id="recovery_points--h05"></a>[`recovery_points` — H05](operator-recovery.md#recovery_points--h05)
- <a id="backup_state--h05"></a>[`backup_state` — H05](operator-recovery.md#backup_state--h05)
- <a id="restore_operations--h05"></a>[`restore_operations` — H05](operator-recovery.md#restore_operations--h05)
- <a id="recovery_audit--h05"></a>[`recovery_audit` — H05](operator-recovery.md#recovery_audit--h05)
- <a id="initialization-recovery-and-retention"></a>[Initialization, recovery and retention](lifecycle-and-validation.md#initialization-recovery-and-retention)
- <a id="later-slice-schema-additions--not-pilot-0-tables"></a>[Later-slice schema additions — not Pilot 0 tables](lifecycle-and-validation.md#later-slice-schema-additions--not-pilot-0-tables)
- <a id="schema-validation-matrix"></a>[Schema validation matrix](lifecycle-and-validation.md#schema-validation-matrix)

</details>

## Lease terms extension in the Operator business store

The [Lease module guide](../modules/leases.md#signed-clauses-and-operating-notes) owns the signed clause and note behavior. `leases` holds the canonical utility responsibility mapping and optional policy fields. `lease_term_versions` holds the proration method, informational notice and ending fields, and deposit suggestion inputs. `lease_operating_notes` is lease-scoped and append-only, with a unique supersession link and an index by lease, recording time and ID. Corrections retain the original note.

The [Finance module guide](../modules/finance.md#lease-terms-extension) owns pricing and coverage. `rent_expectations` retains the applied proration method, billing occurrence, `recurring_charges_minor`, and `charge_breakdown_json`. `rent_coverage_extensions` holds covered dates tied to a source expectation, with a unique start per expectation and support for one-day coverage. These rows have no payable amount.

## Rent workflow real-world gaps (`FIN-011`) in the Operator business store

- `lease_term_recurring_charges` (owned by `leases`, FK → `lease_term_versions.id`, indexed on `(lease_term_id, sort_order, id)`) stores recurring monthly/weekly add-on charges (`charge_kind` in `'pet_rent'`, `'parking'`, `'storage'`, `'utility'`, `'other'`; positive integer `amount_minor`; `prorate` in `0, 1`; non-negative `sort_order`). Snapshotted onto `rent_expectations.recurring_charges_minor` and `charge_breakdown_json` at schedule creation.
- `rent_expectation_adjustments` (owned by `finance`, FK → `leases.id` & `rent_expectations.id`, indexed on `(expectation_id, effective_on, created_at, id)` and `(lease_id, effective_on)`) stores append-only, voidable credits and one-off charges (`adjustment_kind` in `'credit'`, `'charge'`; `category` in `'concession'`, `'repair_credit'`, `'habitability_credit'`, `'utility_pass_through'`, `'nsf_fee'`, `'deposit_applied'`, `'other'`; positive integer `amount_minor`).
- `rent_receipts` adds `reversal_kind` (`'operator_void' | 'nsf_returned'`, null iff `voided_at` is null) and `returned_on` (required when `reversal_kind = 'nsf_returned'` and `>= received_on`).
- `rent_receipt_allocations` adds `applied_on` (ISO date) to record when unapplied tenant overpayment credit is allocated to a rent period.
- Workflow and contract details: [Finance module guide](../modules/finance.md#rent-adjustments-recurring-add-ons-rolling-generation-unapplied-credit-and-nsf-fin-011).

## Security deposit workflow real-world gaps (`FIN-013`) in the Operator business store

- `security_deposit_receipts` adds `reversal_kind` (`'void' | 'nsf_return'`, null iff `voided_at` is null) and `returned_on` (ISO date, required iff `reversal_kind = 'nsf_return'`).
- `security_deposit_deduction_sources` expands `source_kind` to include `'late_fee_assessment'` and adds `apply_to_ledger` (`0 | 1`), `application_status` (`'not_applicable' | 'applied' | 'reversed'`), `applied_rent_adjustment_id` (FK → `rent_expectation_adjustments.id`), and `applied_late_fee_receipt_id` (FK → `late_fee_receipts.id`).
- `security_deposit_settlements` adds `tenant_owes_minor` (non-negative integer when approved/completed, mutually exclusive with `refund_due_minor > 0` so `refund_due_minor - tenant_owes_minor = receipt_total_minor + credit_total_minor - deduction_total_minor`), `deficiency_acknowledged` (`0 | 1`), `forwarding_address`, `notice_sent_on`, `notice_delivery_method` (`'mail' | 'certified_mail' | 'email' | 'hand_delivered' | 'portal' | 'other'`), `notice_reference`, `dispute_status` (`'none' | 'open' | 'resolved'`), `dispute_recorded_on`, `dispute_notes`, and `dispute_resolved_on`.
- `security_deposit_refunds` adds `delivery_status` (`'issued' | 'cleared' | 'returned_unclaimed' | 'escheated'`), `delivery_status_updated_on`, and `delivery_status_notes`.
- `security_deposit_transfers` (owned by `finance`, FKs → `security_deposit_accounts.id` and `leases.id`, indexed on `(from_account_id, transferred_on)` and `(to_account_id, transferred_on)`, unique `idempotency_key`) records internal lease-renewal security-deposit carryovers (`from_account_id != to_account_id`, positive integer `amount_minor`, USD, voidable).
- Workflow and contract details: [Finance module guide](../modules/finance.md#security-deposits).

## Operator business table index

A fresh workspace contained 117 tables on 2026-12-12, including migration metadata.
The [baseline](../../application/database/sqlite-migrations/versions/0001_initial_schema.py)
defines the schema. Each link below identifies the guide for the corresponding
records. The hosted control stores have separate dictionaries above.

| Guide | Tables |
| --- | --- |
| [Ai governance](../modules/ai-governance.md) | `ai_action_limits`, `ai_command_operations`, `ai_drafts`, `ai_external_operations`, `ai_model_connections`, `ai_review_decisions`, `ai_runs`, `ai_settings` |
| [Audit](../modules/audit.md) | `audit_events` |
| [Communications](../modules/communications.md) | `communication_links`, `communication_operations`, `communication_participants`, `communications` |
| [Inspections](../modules/inspections.md) | `condition_areas`, `condition_checklist_template_items`, `condition_checklist_templates`, `condition_comparisons`, `condition_observations`, `condition_report_acknowledgments`, `condition_reports`, `inspection_command_operations` |
| [Finance](../modules/finance.md) | `expense_categories`, `expense_category_command_operations`, `expense_refunds`, `expenses`, `finance_command_operations`, `finance_command_revisions`, `prepaid_check_operations`, `prepaid_checks`, `rent_coverage_extensions`, `rent_expectation_adjustments`, `rent_expectation_timeliness_reviews`, `rent_expectations`, `rent_receipt_allocations`, `rent_receipts`, `security_deposit_accounts`, `security_deposit_credits`, `security_deposit_deduction_sources`, `security_deposit_deductions`, `security_deposit_receipts`, `security_deposit_refunds`, `security_deposit_settlement_receipts`, `security_deposit_settlements`, `security_deposit_transfers` |
| [Files](../modules/files.md) | `file_command_operations`, `file_content_locations`, `file_links`, `file_publication_cleanup_attentions`, `file_records` |
| [Intake](../modules/intake.md) | `intake_evidence_revisions`, `intake_revision_file_links`, `intake_source_duplicate_candidates`, `intake_source_operations`, `intake_sources` |
| [Late fees](../modules/late-fees.md) | `late_fee_assessments`, `late_fee_lease_waivers`, `late_fee_policy_versions`, `late_fee_receipt_allocations`, `late_fee_receipts`, `late_fee_waivers` |
| [Leases](../modules/leases.md) | `lease_command_operations`, `lease_operating_notes`, `lease_participants`, `lease_renewal_options`, `lease_term_recurring_charges`, `lease_term_versions`, `lease_termination_cases`, `lease_termination_proposals`, `leases` |
| [Maintenance](../modules/maintenance.md) | `maintenance_appointments`, `maintenance_assignments`, `maintenance_command_receipts`, `maintenance_cost_contexts`, `maintenance_follow_up_operations`, `maintenance_issue_expense_links`, `maintenance_issues`, `maintenance_quotes`, `maintenance_work_journal_entries` |
| [Operator](../modules/operator.md) | `operator_coverage_reviews`, `operator_operations`, `operator_preferences`, `operator_recovery_records` |
| [Owner management](../modules/owner-management.md) | `owner_concern_command_operations`, `owner_concern_follow_up_operations`, `owner_concerns` |
| [Owner accounting](../modules/owner-accounting.md) | `owner_rent_report_operations`, `owner_rent_reports` |
| [Parties](../modules/parties.md) | `parties`, `party_command_operations`, `party_contact_methods` |
| [Portfolio](../modules/portfolio.md) | `portfolio_inventory_operations`, `properties`, `property_ownerships`, `space_availability`, `space_occupancy_periods`, `space_status_operations`, `spaces` |
| [Providers](../modules/providers.md) | `provider_categories`, `provider_category_assignments`, `provider_category_command_operations`, `provider_command_operations`, `provider_profiles`, `provider_references`, `provider_reputation_links`, `provider_service_areas`, `provider_services`, `provider_work_history` |
| [Tasks](../modules/tasks.md) | `task_creation_operations`, `task_mutation_operations`, `task_reminders`, `task_waiting_operations`, `tasks` |
| [Tenants](../modules/tenants.md) | `tenant_command_operations`, `tenant_profiles` |
| [Workspace](../modules/workspace.md) | `workspace_metadata` |
| [Platform](../platform/persistence.md) | `alembic_version`, `command_attempt_fences` |
