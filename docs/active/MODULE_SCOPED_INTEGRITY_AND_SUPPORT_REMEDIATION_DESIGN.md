# Module-Scoped Integrity & Support-Approved Remediation Design

**Status:** Slices 1–6 Implemented & Verified (2026-12-25; Slice 6 `operator_recovery_records` / `operator_operations` `'quarantined'` greenfield baseline update + `operator.reconcile_or_quarantine_recovery_record` implemented and verified)  
**Owning references:** [Application Architecture](../ARCHITECTURE.md) · [Product Brief](../PRODUCT_BRIEF.md) · [Project Lifecycle & Migration Policy](../PROJECT_LIFECYCLE.md) · [Hosted Live Architecture](../hosting/ARCHITECTURE.md) · [Operator Experience](../ui/operator-experience.md) · [Frontend Architecture](../ui/frontend-architecture.md) · [Admin Operations Schema](../database/admin-operations.md) · [Backup, Restore & Maintenance Runbook](../hosting/operations/backup-restore-and-maintenance.md) · [Post-Deployment Smoke Gate](HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md) · [Active Work Index](README.md)

---

## 1. Problem Statement, Goals & Redesign Rationale

### 1.1 Problem
Today, `WorkspaceRuntime.start()` validates the business SQLite database (`property-management.sqlite`) with a single monolithic `validate_latest_schema()` call. Any row-level domain invariant violation in a single module — for example, a `FIN-007`/`FIN-008` `scheduled` prepaid check coexisting with an active rent receipt allocation, or a stale `operator_recovery_records` fingerprint — raises `ProductSchemaError`, sets `runtime.ready = False` (`workspace_invalid`), and takes down **every** module in the workspace (`portfolio`, `leases`, `maintenance`, `tasks`, `providers`, `communications`, `finance`, `operator`).

### 1.2 Why the v1 Draft & Prototype Were Redesigned
A codebase audit against the live `H01–H06` hosted topology, module validators, backup subsystem, and frontend contracts surfaced six structural defects in the initial v1 draft and uncommitted prototype that must be eliminated before implementation:

1. **Broken Hosted Auth & Route Boundary:** `hosted_access/api/middleware.py` places `"/api/workspace"` in `FORBIDDEN_PREFIXES` (`403 hosted_route_forbidden`). Mounting `/api/workspace/integrity*` and calling `fetch("/api/workspace/integrity")` from `shell.tsx` fails with `403` on hosted deployments. Worse, exposing `/api/workspace/integrity/remediate` on the Operator origin with a caller-supplied `supportActor` string bypasses Admin MFA (`admin.epmdemo.xyz`), Host Agent peer authentication (`SO_PEERCRED`), operator written consent, and `admin_audit`.
2. **Inverted & Incomplete Tier 1 / Tier 2 Validator Split:** Several validators currently combine DDL structural checks and row-level data/command checks inside one function:
   - Putting `validate_intake_schema`, `validate_ai_governance_schema`, and `validate_communication_schema` in Tier 2 moved their DDL checks out of Tier 1.
   - Keeping `validate_operator_schema` (which calls `validate_operator_data`), `validate_lease_schema` (`validate_lease_commands`), `validate_maintenance_schema` (`validate_maintenance_data`), `validate_task_schema` (`validate_task_data`), `validate_portfolio_schema`, `validate_party_schema`, `validate_tenant_schema`, `validate_inspection_schema`, `validate_owner_accounting_schema`, `validate_owner_concern_schema`, `validate_file_schema` (`validate_file_commands`), and `validate_vendor_schema` (`validate_commands`) in Tier 1 left row-level failures in 12 modules still crashing the whole workspace.
3. **Leaky Path-Prefix Isolation & Ignored Cross-Module Coupling:** A static `MODULE_PATH_PREFIXES` middleware missed nested routes (`/api/leases/{lease_id}/rent-expectations/*`, `/api/leases/{lease_id}/security-deposit*`, `/api/rent-expectation-properties`, `/api/expense-categories`, `/api/late-fee-assessments`, `/api/late-fee-receipts`, `/api/rent-adjustments`, `/api/security-deposit-*`), ignored cross-module compositions (`Home`, `Property/Owner Overview`, `Coverage`, `Search`), ignored cross-module transactional writes (`OwnerAccounting -> Finance`, `Maintenance -> Finance`, `Lease renewal -> Deposit`), and did not stop the nightly `WorkspaceBackupScheduler` late-fee job (`build_nightly_late_fee_callback`) from running against a degraded `finance` ledger.
4. **Unsafe Remediation Mechanics:**
   - `runtime.degraded_modules` was mutated unsynchronized across threads without a lock or epoch bump.
   - Remediation bypassed `workspace_mutation_scope` / hosted `commit_guard` / `SourceLifecycle` fences and did not verify a current pre-fix backup before mutating.
   - Re-reading the target's *new* revision on retry hashed a different `expectedRevision` into the domain command's `request_fingerprint`, turning safe retries into `409 Conflict`.
   - Running domain writes outside `operator_actor_scope` caused `AuditRecorder.invocation_actor` to falsely attribute hosted Support repairs to `"local_operator"` instead of an authenticated Support/system actor, and no registered `workspace_remediation` audit snapshot policy existed.
   - `operator.discard_invalid_recovery_record` calling `OperatorService.discard_recovery()` failed on `outcome_unknown` records (`409 An unresolved command cannot be discarded`) and left invalid `payload_json`/`request_fingerprint` values in `operator_recovery_records` that `validate_operator_data` and `validate_command_recovery` still inspect even on `discarded` rows.
5. **Local Pre-Fix Backup Deadlock:** Local `BackupService.create_backup()` calls `WorkspaceService.open(integrity_check=True)` → strict `validate_latest_schema()`, making it impossible for a local single-operator to take the required pre-fix backup of a degraded workspace.
6. **Frontend Contract & Mutation Recovery Violations:** Raw `fetch()` in `shell.tsx` bypassed `@epm/contracts`; `mutations.ts` treats any HTTP `>= 500` (other than `507`) as `outcomeUnknown = true`, forcing forms rejected pre-mutation by a degraded module into bogus `outcome_unknown` reconciliation; and no Admin portal UI or local Settings workflow existed.

### 1.3 Goals
- **Contain Blast Radius:** When a single domain module fails post-migration row-level data/command invariants (Tier 2), isolate only that module and its explicit write/read dependents while keeping all unaffected modules serving `200 OK`.
- **Preserve Truthful Read Semantics:** In composed views (`Home`, `Property/Owner Overview`, `Coverage`, `Search`), affected sections degrade cleanly using existing `OperatorSectionUnavailable` contracts — never returning `$0.00`, blank healthy states, or page-wide crashes.
- **Respect Hosted vs. Local Trust Boundaries:**
  - On **Hosted**, remediation is **Admin-only** (`admin.epmdemo.xyz`, Google + TOTP MFA + recent-MFA window + CSRF + written operator consent + `admin_audit`), dispatched exclusively over the UID-authenticated Host Agent private Unix-socket relay (`SO_PEERCRED` + `IdentityBinding` + `access_epoch`). The Operator HTTPS origin exposes only bounded, non-PII read-only degradation status.
  - On **Local**, the single-operator owns the workspace and can diagnose and remediate locally via CLI or local-only loopback Settings (gated by a mandatory pre-fix local backup and explicit confirmation).
- **Mandatory Pre-Fix Backup & Auditable Deterministic Repair:** Never auto-mutate or auto-delete records at startup. Every remediation requires a verified backup covering the current database state, uses allowlisted deterministic domain services (zero arbitrary SQL), binds idempotency to the inspected finding and revision, writes an attributed audit trail, and clears module degradation live without restarting the container.
- **Zero Per-Request Validation Overhead:** Keep request-path checks `O(1)` in-memory lock-free/snapshot reads; run full Tier 2 drift detection only at startup, post-remediation, on demand, and during scheduled read-only snapshot scans.

### 1.4 Non-Goals
- Never bypass or soften **Tier 1** structural, `alembic_version`, `PRAGMA integrity_check`, `PRAGMA foreign_key_check`, or `audit_events` append-only gates.
- Never allow arbitrary SQL execution, raw table edits, or unapproved self-healing mutations.
- Never allow a hosted Operator session to self-authorize Support/Admin remediations or read internal stack traces/SQL.
- Never alter Pilot 0 operator-only restore authority (`H05 D1/D10`): Admin break-glass remediation executes only registered, targeted domain repairs with written operator consent — it never decrypts R2 backups or triggers customer workspace restores.
- Never replace forward Alembic migrations for structural schema upgrades or bulk write-path bug fixes (see [Backup, Restore & Maintenance Runbook §6](../hosting/operations/backup-restore-and-maintenance.md#6-handling-production-workspace-validation-failures-workspace_invalid)).

---

## 2. Architecture & Deployment-Boundary Topology

The system operates in two distinct deployment modes (`Hosted` vs. `Local`), sharing the same core validation, runtime isolation, and deterministic remediation engine while enforcing strict separation of control planes.

```mermaid
flowchart LR
    subgraph Hosted["Hosted Deployment (Pilot 0 / H01-H06+)"]
        OpBrowser["Operator Browser (<slug>.epmdemo.xyz)"]
        AdminBrowser["Admin Browser (admin.epmdemo.xyz, Google + TOTP MFA)"]
        AdminSvc["Shared Admin Container (admin.sqlite: operations + admin_audit)"]
        HostRelay["Host Agent Identity Relay (SO_PEERCRED Unix Socket)"]
        OpSvc["Isolated Operator Container (WorkspaceRuntime + Business Services)"]
        RecSock["recovery-status.sock (SO_PEERCRED + Ed25519)"]
        BackupRunner["operator_backup_runner.py + epm-backup-proxy (R2 + KMS)"]

        OpBrowser -->|"GET /api/operator/bootstrap (read-only degradedModules)"| OpSvc
        AdminBrowser -->|"MFA + CSRF + Consent + Approval"| AdminSvc
        AdminSvc -->|"InspectIntegrity / RecheckIntegrity / ExecuteRemediation"| HostRelay
        HostRelay -->|"Bound IdentityBinding + access_epoch"| OpSvc
        OpSvc -.->|"Async signed summary"| RecSock
        RecSock -.-> AdminSvc
        BackupRunner -->|"Pre-fix verified off-host backup"| OpSvc
    end

    subgraph Local["Local Single-Operator Deployment (127.0.0.1 loopback)"]
        LocalBrowser["Local Browser (Settings -> Data & Backup)"]
        LocalCLI["Local CLI (diagnose_workspace / remediate_workspace)"]
        LocalSvc["Local FastAPI Server (BrowserTransportPolicy)"]

        LocalBrowser -->|"GET /api/operator/bootstrap & local-only /api/workspace/integrity/*"| LocalSvc
        LocalCLI -->|"Offline/read-only inspect or locked local repair"| LocalSvc
    end
```

### Key Boundary Rules

| Capability | Hosted Deployment (`operator_identity_inputs` / `hosted`) | Local Single-Operator Deployment |
| --- | --- | --- |
| **Operator read-only visibility** | `GET /api/operator/bootstrap` (`degradedModules`) and `GET /api/hosted/settings` (safe non-PII labels, diagnostic code, support reference, support contact). | `GET /api/operator/bootstrap` (`degradedModules`) and local-only `GET /api/workspace/integrity` (detailed local findings & suggested actions). |
| **Detailed diagnostics & on-demand re-check** | **Admin-only:** `GET /api/admin/operators/{id}/integrity` & `POST /api/admin/operators/{id}/integrity/check` → Host Agent Unix relay → Operator `DestinationDispatch`. | Local CLI (`python -m app.platform.diagnose_workspace`) and local-only `POST /api/workspace/integrity/check`. |
| **Executing approved remediation** | **Admin-only:** `POST /api/admin/operators/{id}/integrity/remediate` (Google + TOTP MFA `<= 15 min`, CSRF, written consent ref) → `admin.sqlite` `operations` + `admin_audit` → Host Agent Unix relay → Operator single-writer fenced executor. **Public Operator HTTPS origin NEVER accepts remediation requests** (`FORBIDDEN_PREFIXES` keeps `/api/workspace` blocked `403`). | Local CLI (`python -m app.platform.remediate_workspace`) and local-only `POST /api/workspace/integrity/remediate` (loopback `BrowserTransportPolicy`, explicit UI confirmation, pre-fix local backup required). |
| **Pre-fix backup requirement** | Verified off-host R2+KMS recovery point covering the current live DB fingerprint (`recovery.sqlite` `protection_state in {"healthy", "unchanged"}` and `dirty_since IS NULL` after `mark_dirty_if_diverged()`). | Verified local encrypted backup (Tier-1-validated capture mode) created immediately before repair or verified against current DB fingerprint. |
| **Business audit actor** | `actor_kind = "system"`, `actor_reference = "admin:<principal_id>"` (via `support_actor_scope`), plus paired `workspace_remediation` event referencing `adminOperationId`. | `actor_kind = "local_operator"`, `actor_reference = None`, plus paired `workspace_remediation` event. |

---

## 3. Strict Two-Tier Validation Taxonomy

### 3.1 Tier 1 vs. Tier 2 Separation Principle
Every module validator under `application/apps/server/app/modules/<module>/infrastructure/schema_validation.py` must be cleanly factored into two distinct functions:
- **`validate_<module>_structure(connection)` (Tier 1 — DDL-only):** Verifies tables, columns, SQL types, nullability, primary keys, foreign keys, indexes (including partial `WHERE` clauses), `CHECK` constraints, and triggers. Runs **zero** business-row invariant queries (except foundational `workspace_metadata` identity and `audit_events` append-only triggers + hosted actor UUID format).
- **`validate_<module>_data(connection, ...)` (Tier 2 — Row/Command Invariants):** Verifies domain data consistency, command-operation/audit chains, fingerprints, and cross-table business invariants owned by that module.

### 3.2 Tier 1 — Hard Workspace Structural Gates (Fail-Closed Workspace)
Any failure in Tier 1 sets `runtime.ready = False` (`workspace_invalid` / `workspace_migration_required`) and on hosted boots/remains in Minimal Recovery Mode (`503 recovery_mode_active` when corrupt/missing):
1. Workspace manifest (`workspace.json`), path containment, symlink rejection, and `workspace_metadata` identity match.
2. SQLite `PRAGMA integrity_check` (`== "ok"`) and `PRAGMA foreign_key_check` (empty).
3. Exact table inventory (`actual_tables == expected_tables`) and exact `alembic_version == [current_revision()]`.
4. All 17 modules' DDL-only `validate_<module>_structure(connection)` checks (including `intake`, `communications`, and `ai_governance`, which were mistakenly placed in Tier 2 in v1).
5. Foundational `audit_events` structural checks, append-only triggers (`audit_events_no_update`, `audit_events_no_delete`), and `hosted_operator` UUID actor format validation.

### 3.3 Tier 2 — Canonical Module Registry (Per-Module Isolation)
Each Tier 2 validator runs independently inside `validate_tiered_schema(database_path, *, modules=None)` and catches `MigrationSchemaError` (and unexpected `ValueError`/`TypeError`/`KeyError` wrapped into a structured report) without aborting other modules:

| Canonical `moduleKey` | Tier 1 Structural Validator (DDL-only) | Tier 2 Data / Command Validator (Isolated) | Diagnostic Probe (`module_integrity_findings.py`) |
| --- | --- | --- | --- |
| `finance` | `validate_finance_schema` (already DDL-only) | `validate_finance_data` (prepaid checks, rent expectations/receipts, deposits, expenses, late fees, finance & expense-category commands) | `diagnose_finance_findings` (prepaid-check/receipt conflicts, command chain IDs) |
| `owner_accounting` | `validate_owner_accounting_structure` *(extract from `validate_owner_accounting_schema`)* | `validate_owner_accounting_data` (`validate_owner_commands` + row invariants) | `diagnose_owner_accounting_findings` |
| `leases` | `validate_lease_structure` *(extract from `validate_lease_schema`)* | `validate_lease_data` (`validate_lease_commands` + term/participant/renewal invariants) | `diagnose_lease_findings` |
| `inspections` | `validate_inspection_structure` *(extract from `validate_inspection_schema`)* | `validate_inspection_data` (`validate_inspection_commands` + report/evidence invariants) | `diagnose_inspection_findings` |
| `maintenance` | `validate_maintenance_structure` *(extract from `validate_maintenance_schema`)* | `validate_maintenance_data` (existing) | `diagnose_maintenance_findings` |
| `tasks` | `validate_task_structure` *(extract from `validate_task_schema`)* | `validate_task_data` + `validate_creation_data` + `validate_mutations` | `diagnose_task_findings` |
| `vendors` | `validate_vendor_structure` *(extract `validate_commands` out of `validate_vendor_schema`)* | `validate_vendor_data` + `validate_vendor_commands` | `diagnose_vendor_findings` |
| `parties` | `validate_party_structure` *(extract `validate_party_data` call out of `validate_party_schema`)* | `validate_party_data` (existing) | `diagnose_party_findings` |
| `tenants` | `validate_tenant_structure` *(extract `validate_commands` out of `validate_tenant_schema`)* | `validate_tenant_data` (`validate_commands`) | `diagnose_tenant_findings` |
| `portfolio` | `validate_portfolio_structure` *(extract `_validate_retained_history` & `validate_inventory_commands`)* | `validate_portfolio_data` | `diagnose_portfolio_findings` |
| `owner_management` | `validate_owner_concern_structure` *(extract `_validate_data` & `validate_commands`)* | `validate_owner_concern_data` | `diagnose_owner_concern_findings` |
| `communications` | `validate_communication_structure` *(extract from `validate_communication_schema`)* | `validate_communication_data` (`_validate_data` + context link checks) | `diagnose_communication_findings` |
| `files` | `validate_file_structure` *(extract `validate_file_commands` out of `validate_file_schema`)* | `validate_file_data` + `validate_file_commands` | `diagnose_file_findings` |
| `intake` | `validate_intake_structure` *(extract `validate_intake_data` call out of `validate_intake_schema`)* | `validate_intake_data` (existing) | `diagnose_intake_findings` |
| `ai_governance` | `validate_ai_governance_structure` *(extract `_validate_exact_schema`)* | `validate_ai_governance_data` (runs/drafts/commands/external ops) | `diagnose_ai_governance_findings` |
| `operator_recovery` | `validate_operator_structure` *(extract `validate_operator_data` out of `validate_operator_schema`)* | `validate_operator_recovery_data` (`operator_recovery_records`, `operator_operations` recovery subset, `validate_command_recovery`, `validate_attempt_fences`) | `diagnose_command_recovery` |
| `operator_coverage` | *(shares `validate_operator_structure`)* | `validate_operator_coverage_data` (`_validate_coverage_reviews`, `validate_coverage_targets`, `validate_coverage_recovery`) | `diagnose_coverage_findings` |

*(Note: `operator_preferences` structural + row validation stays in Tier 1 because `operator_preferences` is a single workspace-wide row read during `GET /api/operator/bootstrap`.)*

### 3.4 Strict vs. Tiered Entry Points
- **`validate_latest_schema(database_path)` (Strict — unchanged semantics):** Runs Tier 1 followed by every Tier 2 validator and raises `ProductSchemaError` on the first failure. Retained for unit/integration tests, release/migration qualification, `pilot0_recovery_form_upgrade.py`, `deploy/hosted-mvp/probe.py`, and post-upgrade verification.
- **`validate_tiered_schema(database_path, *, modules=None)` (Tiered):** Raises `ProductSchemaError` on any Tier 1 failure; collects per-module `ModuleIntegrityReport` objects for any Tier 2 failure. Used by `WorkspaceRuntime.start()`/`refresh()`, live targeted re-check, and scheduled background drift scans.

---

## 4. Runtime Isolation, Cross-Module Dependencies & Cadence

### 4.1 Thread-Safe Runtime Integrity State (`WorkspaceRuntime`)
Replace the unsynchronized mutable `dict` with an immutable snapshot swapped atomically under a `threading.RLock`:

```python
@dataclass(frozen=True)
class IntegrityFinding:
    validator: str                 # e.g., "finance_prepaid_check"
    code: str                      # stable machine code, e.g., "FIN-007-SUPERSEDED-SCHEDULED-CHECK"
    target_kind: str               # e.g., "prepaid_check", "operator_recovery"
    target_id: str                 # canonical UUID (never PII)
    target_revision: int | None    # owning concurrency revision (e.g., rentLedgerRevision or recovery revision)
    details: Mapping[str, str | int | bool | None]  # bounded allowlisted non-PII scalar facts

@dataclass(frozen=True)
class SuggestedRemediation:
    action_id: str                 # allowlisted action ID
    target_id: str
    expected_target_revision: int
    finding_digest: str            # SHA-256 over canonical finding facts
    summary: str                   # plain non-PII operator/support description

@dataclass(frozen=True)
class ModuleIntegrityReport:
    module: str                    # canonical moduleKey
    diagnostic_code: str           # e.g., "finance_data_integrity"
    safe_summary: str              # non-PII summary (never raw SQL/paths/tracebacks)
    detected_at_utc: str           # ISO-8601 UTC instant
    finding_digest: str            # SHA-256 of canonical sorted findings
    findings: tuple[IntegrityFinding, ...]
    suggested_actions: tuple[SuggestedRemediation, ...]
```

- `WorkspaceRuntime` stores `self._integrity_lock = RLock()` and `self._degraded: Mapping[str, ModuleIntegrityReport]` (immutable `MappingProxyType`).
- **Epoch rotation:** Whenever the set of degraded modules or any `finding_digest` changes (on re-check, background scan, or remediation), `WorkspaceRuntime` rotates `self.read_epoch = str(uuid4())` so `GET /api/operator/bootstrap` and TanStack Query cleanly re-scope and never serve cached `503` errors after recovery.
- **No PII in reports or logs:** `safe_summary` and `IntegrityFinding.details` contain ONLY allowlisted enum codes, canonical UUIDs, integer revisions/minor-unit counts, and ISO dates — never tenant/owner names, addresses, emails, notes, check numbers, file names, or raw exception payloads containing row values.

### 4.2 Router-Level Isolation & Dependency Matrix (Replacing `MODULE_PATH_PREFIXES`)
Instead of fragile HTTP path-prefix middleware (which silently misses nested routes like `/api/leases/{lease_id}/rent-expectations/*` and `/api/leases/{lease_id}/security-deposit*`), every module router enforces readiness through a shared helper called inside its existing `ready(write=...)` guard:

```python
require_module_ready(runtime, module_key, write=write, extra_modules=...)
```

1. **Direct Module Routers:**
   - Every router in `apps/server/app/modules/<module>/api/` declares its canonical `module_key` (e.g., `finance/api/router.py`, `deposit_router.py`, `expense_router.py`, `late_fee_router.py`, `money_router.py`, `prepaid_check_router.py` all pass `module_key="finance"`).
   - When `runtime.is_module_blocked(module_key)` is true, `require_module_ready()` raises HTTP `503` using the shared `ApiProblem` envelope (`app.platform.api_errors.domain_problem`):
     ```json
     {
       "detail": {
         "code": "module_degraded",
         "module": "finance",
         "diagnosticCode": "finance_data_integrity",
         "supportReference": "a1b2c3d4e5f6",
         "message": "Money features are temporarily unavailable pending review."
       }
     }
     ```
   - **Read vs. Write Policy by Module Safety Class (Maximize Safe Availability):**
     - **All writes (`POST`/`PUT`/`PATCH`/`DELETE`)** on any degraded module are always blocked (`503 module_degraded`) so no mutation can compound invariant drift.
     - **Financial / computed-total modules (`finance`, `owner_accounting`):** **Both reads and writes are blocked (`503 module_degraded`)** because displaying skewed or inconsistent monetary balances/totals violates [Operator Experience](../ui/operator-experience.md) (*"Failed money reads never show zero balances"*) and risks erroneous operator financial actions.
     - **Recovery state (`operator_recovery`):** **Both reads and writes on `/api/operator/recovery*` are blocked (`503 module_degraded`)** because corrupt recovery rows can break deserialization or reconciliation; core domain forms remain usable without OPS autosave recovery.
     - **Non-financial / reference & operational modules (`portfolio`, `parties`, `tenants`, `leases`, `inspections`, `maintenance`, `tasks`, `vendors`, `owner_management`, `communications`, `files`, `intake`, `ai_governance`, `operator_coverage`):** **Writes are blocked (`503 module_degraded`), while safe `GET` reads remain allowed** (tagged with response header `X-EPM-Module-Degraded: <module>` and surfaced via `bootstrap.degradedModules` + a read-only banner) so operators can still look up contacts, lease terms, repair history, and notes safely. If any specific read encounters corrupt row data at runtime, it fails closed cleanly (`503 module_degraded` or `OperatorSectionUnavailable` in composed views) without crashing unrelated sections.
2. **Transitive Cross-Module Write Dependencies:**
   Cross-module write endpoints declare their transactional dependencies via `extra_modules` (only when the operation actually writes to or requires invariants from the dependency):

   | Consumer Workflow | Transitive Dependency | Behavior When Dependency Is Degraded |
   | --- | --- | --- |
   | `owner_accounting` verify/unverify report | `finance` | Returns `503 module_degraded` (`module: "finance"`) because verification creates/adopts a Finance receipt atomically. Draft owner-report reads remain available if `owner_accounting` itself is healthy. |
   | `maintenance` expense link mutations (`/api/maintenance-expense-links`) | `finance` | Returns `503 module_degraded` (`module: "finance"`); core Maintenance issues, appointments, quotes, assignments, and work journals stay `200 OK`. |
   | `leases` renewal deposit transfer / termination financial settlement checks | `finance` | Financial deposit carryover/settlement steps return `503 module_degraded` (`module: "finance"`); non-financial lease reads, notes, participants, and documents stay `200 OK`. |
   | `WorkspaceBackupScheduler` nightly late-fee assessment (`build_nightly_late_fee_callback`) | `finance` | Checks `runtime.is_module_blocked("finance")` inside `validate_runtime()` and `validate_write()`, skips assessment cleanly with `NightlyAssessmentUnavailable` (`outcome = "unavailable"`), and logs a structured warning without mutating Finance. |
   | Any module creating linked Tasks or File links | `tasks` / `files` | Atomic cross-module writes fail closed (`503 module_degraded`) if the target linked module is degraded; standalone operations on the healthy module succeed. |
   | `operator_recovery` degraded | `operator_recovery` | `/api/operator/recovery*` returns `503 module_degraded`; direct domain forms remain usable without OPS autosave recovery (UI notes unfinished-form drafts are temporarily paused). |

3. **Composed Read Surfaces (`Home`, `Property/Owner Overview`, `Coverage`, `Search`):**
   Composed readers **never** return `503` for the entire view when one source module is degraded. Each source adapter checks `runtime.is_module_read_blocked(source_module)` (true for `finance`, `owner_accounting`, `operator_recovery`) before querying and raises the **existing** `OperatorSectionUnavailable` exception; for read-allowed non-financial degraded modules, composed reads continue serving with a visible read-only warning (and still catch any unexpected row-level error into `OperatorSectionUnavailable`):
   - **`HomeCompositionService` (`/api/operator/home`):** If `finance` is degraded, `money` becomes `UnavailableSummary(reason="module_degraded")` and finance-sourced attention items degrade cleanly while `inventory`, `tasks`, `maintenance`, `leases`, and `concerns` continue returning live `200 OK` data.
   - **`OperatorOverviewService` (`/api/operator/properties/{id}`, `/api/operator/owners/{id}`):** Already maps `SECTION_SOURCES` (`money -> finance`, `communications -> communications`, `maintenance -> maintenance`, etc.) and catches `OperatorSectionUnavailable` per section.
   - **`OperatorCoverageService` (`/api/operator/coverage/...`):** Rent/deposit coverage areas check `finance`; if degraded, return `availability: "unavailable"` without breaking occupancy/lease/maintenance coverage.
   - **`OperatorSearchService` (`/api/operator/search`):** Skips read-blocked degraded source providers and returns `partialAvailability` / `unavailableSources` metadata alongside results from healthy/read-safe modules.

### 4.3 Health Probes, Readiness & Rollout Safety Gates
- **`GET /health/live` (Loopback `:8081`):** Returns `200` whenever the process event loop is alive.
- **`GET /health/ready` (Loopback `:8081`):**
  - Returns **`503`** if Tier 1 fails (`not runtime.ready`), in Minimal Recovery Mode, or if identity/access binding failed.
  - Returns **`200`** when Tier 1 is healthy so Docker/systemd does **not** restart-loop a workspace serving healthy modules, with a structured JSON payload:
    ```json
    {
      "status": "ready",
      "tier1Ready": true,
      "degradedModules": []
    }
    ```
    When one or more Tier 2 modules are degraded, `"status"` is `"degraded"` and `"degradedModules"` lists their canonical keys.
- **Deployment Rollout & Canary Smoke Gate ([HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md](HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md)):**
  - `epm-pilot0-rollout.sh` MUST inspect the JSON body of `/health/ready` and require **`status == "ready"` and `degradedModules == []`** (in addition to `SMOKE-01`..`SMOKE-05` passing) before advancing a release cohort or clearing the maintenance window. A newly deployed release that introduces a Tier 2 failure halts rollout immediately!
- **Hosted Business Admission (`_live_business_readiness` in `operator_entry.py`):**
  - Remains `True` when Tier 1 is healthy and backup protection is healthy, so healthy modules stay accessible to the authenticated operator while individual degraded modules are gated inside the app via `require_module_ready`.

### 4.4 Runtime Validation Cadence (Zero Per-Request Scans)
1. **Startup (`WorkspaceRuntime.start()` / `refresh()`):** Runs Tier 1 + all Tier 2 validators once. Emits redacted structured JSON logs for any degraded module (`event: "module_integrity_degraded"`, `module`, `diagnostic_code`, `finding_digest`, `finding_count`, `suggested_action_count`) and triggers `DeduplicatingAlertEmitter` on hosted.
2. **Post-Remediation:** Immediately re-runs Tier 2 validation for the remediated module (plus any dependent module if applicable) on a consistent read snapshot before returning the remediation response.
3. **On-Demand Check:** Triggered by Admin (`POST /api/admin/operators/{id}/integrity/check` via Host Agent relay) or local user (`POST /api/workspace/integrity/check` / CLI). Runs against a **read-only SQLite online backup snapshot** (`sqlite3.backup`) staged in scratch (respecting scratch headroom, cleaned up in `finally`) so it never holds a writer lock or blocks live traffic.
4. **Scheduled Daily Background Drift Check:** Integrated into `WorkspaceBackupScheduler` (once per 24h UTC deterministic jitter slot, running in a shielded worker thread on an isolated read-only online backup copy in scratch, skipping if scratch headroom is insufficient or maintenance is active). If new Tier 2 drift is detected mid-uptime:
   - Atomically updates `runtime._degraded` under lock and rotates `runtime.read_epoch`.
   - Emits a redacted JSON alert and publishes an updated signed summary over `recovery-status.sock` to Admin so Support is alerted *before* the next container restart.
   - **Never** mutates the live database.

---

## 5. Support-Approved Remediation Architecture & Safety Contracts

### 5.1 Deterministic Remediation Registry (No Arbitrary SQL)
Every remediation action is a registered, versioned `RemediationActionSpec` in `application/apps/server/app/platform/remediation_registry.py`:
- `action_id`: stable namespaced identifier (e.g., `finance.void_superseded_prepaid_check`).
- `module_key`: owning Tier 2 module key.
- `version`: integer contract version (`1`).
- `inspect_finding(connection, finding) -> SuggestedRemediation | None`: constructs the exact `target_id`, `expected_target_revision`, `finding_digest`, and non-PII human summary.
- `verify_precondition(connection, target_id, expected_finding_digest) -> None`: re-confirms immediately inside/before the repair transaction that the target **still** exhibits the exact finding approved by Support (rejects with `409 finding_changed` if the underlying state changed since inspection!).
- `execute(services, target_id, *, expected_target_revision, idempotency_key, approval_reason, support_actor_ref) -> Mapping[str, object]`: invokes the owning domain service's standard transactional method so `command_operations`, `audit_events`, and revision counters remain 100% consistent.

#### Qualified Actions in Scope

| `actionId` | Owning Module | Precondition Verified Before Execution | Domain Service Method Invoked | Schema Change Required? |
| --- | --- | --- | --- | --- |
| `finance.void_superseded_prepaid_check` | `finance` | Target `prepaid_checks` row exists with `status = 'scheduled'` AND its `expectation_id` is either voided (`voided_at IS NOT NULL`) or has non-zero active `rent_receipt_allocations`, AND current finding digest matches `expectedFindingDigest`. | `PrepaidCheckService.void(target_id, PrepaidCheckTransitionCommand(idempotency_key=..., confirmed=True, reason=...), expected_revision=expected_target_revision)` | **No** (Slices 1–5) |
| `operator.reconcile_or_quarantine_recovery_record` *(Slice 6)* | `operator_recovery` | Target `operator_recovery_records` row fails `diagnose_command_recovery` / `validate_operator_recovery_data` AND matches `expectedFindingDigest`. **Branch A:** if the owning domain command table already contains a matching committed outcome for `attempt_key`, reconcile to that authoritative receipt. **Branch B:** if no owning committed outcome exists, transition to terminal `status = 'quarantined'` (preserving immutable `operator_operations` and `audit_events` history; closing any open uncommitted `command_attempt_fences`). | Dedicated `OperatorService.remediate_corrupt_recovery(...)` | **Yes** — greenfield `0001_initial_schema.py` (`OperatorRecoveryModel` status CHECK & `OperatorOperationModel` action CHECK adding `'quarantined'`) in Slice 6 |

**Unregistered Findings Policy:** Any Tier 2 finding with no registered action returns `suggestedActions: []` and surfaces explicit operator/support guidance directing Support to capture a backup, run `diagnose_workspace`, and deploy a forward Alembic migration per [Runbook §6](../hosting/operations/backup-restore-and-maintenance.md#6-handling-production-workspace-validation-failures-workspace_invalid).

**Root-Cause Prevention Policy for `operator_recovery`:** New or tightened form-payload validations MUST version `schema_version` (or apply only to new saves) so historical `operator_recovery_records` rows are never retroactively invalidated across releases.

### 5.2 Mandatory Pre-Fix Backup Gate (Fail-Closed)
No remediation executes unless a verified backup covers the exact pre-remediation database state:
- **Hosted:** Before entering the repair write transaction, Operator calls `recovery_service.mark_dirty_if_diverged()` and reads `recovery_service.read_protection_status()`. Remediation proceeds **only if**:
  - `last_point_id is not None` and `last_verified_at is not None`, AND
  - `protection_state in {"healthy", "unchanged"}` AND `dirty_since is None`.
  - Otherwise, Operator fails closed with `409 pre_remediation_backup_required` (including the current `protectionState` and `dirtySince`). Admin UI displays the exact host command (`/opt/epm/pilot0/operator_backup_runner.py --slug <slug> --force`) and disables execution until backup protection is current.
  - The verified `last_point_id` is recorded as `preRemediationPointId` in both `audit_events` (business) and `admin_audit` (`admin.sqlite`).
- **Local:** Extend `WorkspaceArchiveService` / `BackupService` with an explicit `allow_degraded_capture: bool = False` option (used ONLY for pre-remediation backup and explicit degraded-workspace safety export):
  - Still enforces **all Tier 1 checks + `PRAGMA integrity_check` + file hash verification** strictly.
  - Records any Tier 2 degraded modules in the backup audit event and archive header metadata (`degradedModules`).
  - `BackupService.restore()` verifies Tier 1 + `PRAGMA integrity_check` strictly, and runs `validate_tiered_schema()` on the extracted database: if Tier 2 modules were degraded in that backup point, restore succeeds and returns `degradedModules` in `RestoreResult` so the restored workspace accurately preserves the point-in-time state and re-isolates those modules on open until repaired!
  - Local remediation requires an explicit `preRemediationBackupPath` (created automatically by the CLI/UI right before executing or verified against the current DB digest).

### 5.3 Hosted Approval, Relay Transport, Concurrency & Idempotency Protocol

```mermaid
sequenceDiagram
    actor Admin as "Admin / Support (Google + TOTP MFA)"
    participant AdminAPI as "Admin Container (admin.sqlite)"
    participant Relay as "Host Agent Unix Relay (SO_PEERCRED)"
    participant OpSvc as "Operator Container (DestinationDispatch)"
    participant BizDB as "property-management.sqlite"

    Admin->>AdminAPI: "GET /api/admin/operators/{id}/integrity"
    AdminAPI->>Relay: "InspectIntegrity(binding)"
    Relay->>OpSvc: "SO_PEERCRED + IdentityBinding"
    OpSvc-->>AdminAPI: "Non-PII ModuleIntegrityReport + backupReady + lastPointId"
    AdminAPI-->>Admin: "Render findings, backupReady, suggestedActions"

    Note over Admin: "1) Obtain written operator consent (H06 D10)<br/>2) Ensure off-host backup is verified (backupReady=true)"

    Admin->>AdminAPI: "POST /api/admin/operators/{id}/integrity/remediate<br/>(MFA<=15m, CSRF, consentRef, reason, actionId, targetId,<br/>expectedTargetRevision, expectedFindingDigest, idempotencyKey)"
    AdminAPI->>AdminAPI: "Commit pending operation + admin_audit in admin.sqlite"
    AdminAPI->>Relay: "ExecuteIntegrityRemediation(binding, command)"
    Relay->>OpSvc: "SO_PEERCRED + IdentityBinding + access_epoch"
    OpSvc->>OpSvc: "Acquire single-writer lock + maintenance/drain fence + check backupReady"
    OpSvc->>BizDB: "Verify precondition + execute domain service under support_actor_scope<br/>(expected_revision, idempotency_key) + append workspace_remediation audit"
    BizDB-->>OpSvc: "Commit atomic receipt"
    OpSvc->>BizDB: "Targeted Tier 2 re-check (read-only snapshot)"
    OpSvc->>OpSvc: "Update _degraded atomically + rotate read_epoch"
    OpSvc-->>AdminAPI: "RemediationReceipt (operationId, preRemediationPointId, remainingDegraded)"
    AdminAPI->>AdminAPI: "Mark operation succeeded + append completion admin_audit"
    AdminAPI-->>Admin: "Display live cleared status"
```

#### Critical Protocol Invariants
1. **Transport & Peer Authentication:** Extend `app/modules/host_agent/infrastructure/identity_relay.py` and `DestinationDispatch` (`handoff_channel.py`) with three strictly typed, bounded Pydantic relay messages (never exposed over public HTTPS):
   - `InspectIntegrity(binding)` → `IntegrityInspection(binding, degraded_modules, backup_ready, last_point_id, last_verified_at, observed_at)`
   - `RecheckIntegrity(binding, modules)` → `IntegrityInspection(...)`
   - `ExecuteIntegrityRemediation(binding, command)` → `OperationOutcome[RemediationResult]`
   - Every relay call verifies kernel `SO_PEERCRED == relay_uid`, exact `IdentityBinding` (`deployment_id`, `operator_id`, `workspace_id`, `access_epoch`), and `runtime.ready and runtime.can_write`.
2. **Admin Authorization & Consent:**
   - `POST /api/admin/operators/{id}/integrity/remediate` requires `AdminSessions.authenticate(cookie, sensitive=True)` (enforcing `RECENT_MFA_WINDOW_MS = 900_000` / 15-minute TOTP MFA freshness), valid `X-CSRF-Token`, non-empty `consentReference` (H06 D10 written operator consent reference), and non-empty `approvalReason`.
   - Admin persists the immutable intent in `admin.sqlite` (`operations` with `kind = 'remediate_integrity'`, `actor_principal_id`, `idempotency_key`, `request_hash`, `request_json`, `access_epoch`) and `admin_audit` **before** dispatching over the Unix relay (never doing socket I/O inside an `admin.sqlite` transaction!).
   - If the relay times out or disconnects, the Admin operation transitions to `state = 'unknown'` (never blindly marked `failed`) and reconciles safely on retry with the **same** `idempotency_key`!
3. **Single-Writer Fencing & Lock Serialization:**
   - Inside Operator, remediation executes inside the same `lock` + `workspace_mutation_scope` / `commit_guard` used by `ManagedBusiness` and `build_nightly_late_fee_callback`, verifying `maintenance_active() == False` and `access_epoch` unchanged before commit so remediation can never race with active business writes, restores, or maintenance drains.
4. **Exact Idempotency & Retry Safety (Fixing the v1 `409` Bug):**
   - `expectedTargetRevision` and `expectedFindingDigest` are **part of the caller's immutable approved command** (captured during inspection, persisted in `admin.sqlite` `operations.request_json`), NOT re-fetched from the database inside the executor!
   - On first execution: precondition passes, domain service executes with `(expected_revision=expectedTargetRevision, idempotency_key=idempotencyKey)`, commits, and returns its receipt.
   - On retry with the **same** `idempotencyKey` and **same** command parameters: the executor checks the owning domain's command-operation table first (or passes the exact same `expectedTargetRevision` + `idempotencyKey` directly to the domain service), which replays the exact original committed receipt cleanly without failing precondition checks or throwing `409`!
   - On retry with the **same** `idempotencyKey` and **different** parameters: fails closed with `409 SemanticConflict`.
   - If the target record was modified by another operation *before* first execution: `expectedTargetRevision` / `expectedFindingDigest` mismatch fails closed with `409 Conflict` so Support must re-inspect before approving.
5. **Audit Attribution & Policy Registration:**
   - Introduce `SupportActor(principal_id, admin_operation_id)` + `support_actor_scope(...)` in `app/platform/actor_context.py` (mutually exclusive with `operator_actor_scope`).
   - Update `AuditRecorder.invocation_actor` so when `support_actor_scope` is active, audit events record `actor_kind = "system"` and `actor_reference = f"admin:{principal_id}"` (compatible with existing `audit_events` `CHECK` constraint — zero DDL change!).
   - In the same transaction (or immediately correlated via shared `correlation_id`), record a `workspace_remediation` audit event (`entity_type="workspace_remediation"`, `entity_id=remediation_operation_id`, `action="applied"`, bounded non-PII snapshot containing `actionId`, `module`, `targetKind`, `targetId`, `expectedTargetRevision`, `findingDigest`, `preRemediationPointId`, `adminOperationId`, `consentReference`, `recheckCleared`).
   - Register `("workspace_remediation", 1)` in `AuditSnapshotPolicyRegistry` (`application/apps/server/app/bootstrap/api.py`) with a dedicated redacting policy so `GET /api/audit/events` and Activity History render remediation events cleanly without `AuditPresentationPolicyError`.
   - Verify every domain validator (`validate_finance_data`, `validate_finance_commands`, and in Slice 6 `validate_operator_data`) accepts `actor_kind = "system"` with `actor_reference` starting with `"admin:"` for remediated operations (never requiring fake `"hosted_operator"` impersonation).

---

## 6. UI, Accessibility & End-to-End Operator/Admin Experience

Per `AGENTS.md`, UI work and acceptance criteria are first-class parts of this design.

### 6.1 Operator Portal (`application/apps/web`)
1. **Typed Bootstrap Contract (Zero Raw `fetch`):**
   - Extend `BootstrapResponse` (`GET /api/operator/bootstrap`) with:
     ```ts
     degradedModules: Array<{
       module: string;           // canonical moduleKey, e.g. "finance"
       label: string;            // plain-language area name, e.g. "Money"
       accessMode: "blocked" | "read_only"; // "blocked" for finance/owner_accounting/operator_recovery; "read_only" for safe non-financial modules
       diagnosticCode: string;   // safe machine code
       supportReference: string; // first 12 hex chars of finding_digest
       detectedAtUtc: string;    // ISO-8601 UTC instant
     }>;
     ```
   - Regenerate `packages/contracts/openapi.json` and `packages/contracts/src/generated/schema.ts` via `npm run contracts:generate`.
   - Remove the v1 raw `fetch("/api/workspace/integrity")` call from `shell.tsx`. `WorkspaceGate` already loads `GET /api/operator/bootstrap`, and `runtimeEpoch` rotation refreshes admitted queries cleanly when degradation clears.
2. **Non-Blocking Shell Banner (`shell.tsx`):**
   - Rendered inside the admitted shell above `<main>` when `bootstrap.degradedModules.length > 0`.
   - Uses `role="status"` (polite live region, never stealing focus), semantic warning surface tokens (`tokens.css` Light/Dark AA contrast, text + icon + status label, reflow-safe at 320px and 200% zoom).
   - **Hosted copy:** `"<Area(s)> temporarily paused while Support reviews a data consistency check. Your other workspace areas remain available. Reference: <supportReference> · Support: <supportContact>."` (Reads `supportContact` from existing `HostedSettings` / entry metadata.)
   - **Local copy:** `"<Area(s)> temporarily paused because a workspace consistency check needs attention. Other areas remain available."` paired with a link to **Settings → Data & Backup**.
3. **Pre-Mutation `503 module_degraded` Handling (`mutations.ts` & `workspace-gate.tsx`):**
   - Update `normalizeApiError` and `mutation()` in `apps/web/src/shared/mutations.ts`: add `isModuleDegradedRejection(status, code)` (`status === 503 && code === "module_degraded"`) alongside `isStorageQuotaRejection`, setting `outcomeUnknown = false` and `retryable = false` (pre-mutation rejection guarantees zero server-side mutation!).
   - Unsaved form input stays intact without entering `outcome_unknown` reconciliation or triggering full-workspace `WorkspaceGate` lockdown.
4. **Composed Views & Degraded Module Routes:**
   - **Home, Property Detail, Owner Detail, Coverage:** Reuse existing `UnavailableSummary` / section-unavailable components when a read-blocked section (`finance`/`owner_accounting`) is unavailable, displaying `"Temporarily unavailable pending review"` and never displaying `$0.00` or empty healthy indicators.
   - **Degraded Module Primary Views:**
     - For `accessMode === "blocked"` (`finance`, `owner_accounting`): display an accessible, plain-language unavailability card naming the affected area, support reference, and a **← Back to Home** link.
     - For `accessMode === "read_only"` (non-financial modules such as `vendors`, `communications`, `maintenance`): keep read views accessible with an inline `"Read-only while consistency check is under review"` notice, disabling or rejecting mutating actions cleanly (`503 module_degraded`, `outcomeUnknown = false`).
5. **Local-Only Diagnostics & Remediation (`Settings → Data & Backup`):**
   - Visible **only** when `!hostedMode()` and `bootstrap.degradedModules.length > 0` (or via an explicit **Check workspace consistency** button in local Settings).
   - Lists degraded modules, safe finding summaries, and allowlisted remediation actions.
   - Enforces a guided two-step flow: **(1) Create pre-fix backup** (using existing backup passphrase / destination flow with `allow_degraded_capture=True`) → **(2) Apply repair** via accessible confirmation dialog naming the exact record and irreversible consequence (`"Void scheduled prepaid check <id>?"`), followed by immediate in-place refresh showing the module restored to Healthy.

### 6.2 Admin Portal (`application/apps/web/src/admin/AdminWorkspace.tsx` — Hosted Only)
1. **Operator Directory List (`/api/admin/operators`):**
   - Displays a compact **Integrity** status pill (`Healthy`, `Degraded (N)`, or `Unknown`) sourced from `admin.sqlite`'s bounded `operator_source_observations` projection (zero live per-operator socket fan-out!).
2. **Operator Detail View — Workspace Integrity Panel:**
   - Displays cached integrity state alongside a **Re-check integrity** button (calls `POST /api/admin/operators/{id}/integrity/check` → live Host Agent relay snapshot scan).
   - When degraded, renders each non-PII finding (`module`, `validator`, `code`, `targetKind`, `targetId`, `targetRevision`, `findingDigest`) and the workspace's live `backupReady` state (`lastPointId`, `lastVerifiedAt`, `dirtySince`).
   - If `backupReady === false`, renders a warning banner with the exact host command to capture a fresh off-host backup before remediation and keeps **Approve & apply repair** disabled.
   - If `backupReady === true` and a finding has an allowlisted `suggestedAction`, clicking **Approve & apply repair** opens a confirmation modal requiring:
     - **Written operator consent reference** (required text input, e.g., support ticket/email ID per H06 D10),
     - **Approval reason** (required text input),
     - Explicit confirmation checkbox naming the exact `actionId`, `targetId`, `expectedTargetRevision`, and operator slug,
     - Fresh MFA verification (if MFA is older than 15 minutes, prompts step-up before executing).
   - Submits with a stable client-generated `idempotencyKey` (preserved across unknown-outcome retries), displays the operation outcome (`succeeded` / `unknown` / `failed`), and updates the panel live when `degradedModules` clears.

---

## 7. Brownfield Schema & Migration Impact

Following [Project Lifecycle & Migration Policy](../PROJECT_LIFECYCLE.md) and [Database Schema Master](../database/overview.md):

| Store (`HostedStore`) | Slices 1–3 (Core Tiered + Local) | Slices 4–5 (Hosted Relay + Admin UI) | Slice 6 (`operator_recovery` Quarantine) |
| --- | --- | --- | --- |
| `business` (`property-management.sqlite`) | **No DDL change.** Uses existing `audit_events` (`actor_kind='system'` already in `CHECK`), existing `prepaid_check_operations`, and `AuditSnapshotPolicyRegistry`. | **No DDL change.** | **Greenfield baseline update** (`OperatorRecoveryModel` / `OperatorOperationModel` materialized by `0001_initial_schema.py`) adding `'quarantined'` to `operator_recovery_records.status` and `operator_operations.action` CHECK constraints per `AGENTS.md` greenfield scope. |
| `admin` (`admin.sqlite`) | **No DDL change.** | **Greenfield baseline update** (`admin_0001_initial.py`): (1) extend `operations.kind` `CHECK` constraint to include `remediate_integrity` and `check_integrity`; (2) add nullable bounded `degraded_modules_json TEXT` (`length <= 2048`) to `operator_source_observations` so Admin list/detail views remain `O(1)` set-based queries. Updated `docs/database/admin-operations.md`, `overview.md`, and `schema-resources.md`. | **No DDL change.** |
| `hosted-access` (`access.sqlite`) | **No DDL change.** | **No DDL change.** | **No DDL change.** |
| `recovery` (`recovery.sqlite`) | **No DDL change.** | **No DDL change.** | **No DDL change.** |
| `admin-recovery` (`admin-recovery.sqlite`) | **No DDL change.** | **No DDL change.** | **No DDL change.** |
| `host-inventory` (`inventory.sqlite`) | **No DDL change.** | **No DDL change.** | **No DDL change.** |

**Migration Ordering & Rollout Compatibility:**
- `admin_0002` is backward-compatible with older Operator containers (when `InspectSource` from an older Operator omits `degraded_modules`, Admin stores `NULL` / `unknown` without failing).
- Deploy Admin schema upgrade + image first during the maintenance window (after fresh `admin-recovery.sqlite` backup), then roll out Operator containers cohort-by-cohort with `epm-pilot0-rollout.sh` verifying `/health/ready` reports `degradedModules == []` and `SMOKE-01..05` pass.
- For Slice 6 (`business` migration), capture verified off-host backup for each operator before applying Alembic upgrade on stop/upgrade/start.

---

## 8. Ordered Implementation Slices & Working-Tree Disposition

### Pre-Slice Cleanup (Disposition of Uncommitted v1 Prototype)
Before starting Slice 1, revert or cleanly replace the uncommitted v1 prototype files currently in the working tree:
- Remove public `/api/workspace/integrity*` routes from `module_remediation.py` and the naive `isolate_degraded_modules` / `MODULE_PATH_PREFIXES` middleware from `bootstrap/api.py`.
- Remove the raw `fetch("/api/workspace/integrity")` query from `shell.tsx`.
- Replace the inverted Tier 1/Tier 2 split in `product_migrations.py` with the clean structural/data split in Section 3.

### Cohesive Implementation Slices

1. **Slice 1 — Clean Tier 1 / Tier 2 Split, Thread-Safe `WorkspaceRuntime` & Local Degraded Backup Support**
   - Factor all mixed module validators into DDL-only Tier 1 `validate_<module>_structure` and row/command Tier 2 `validate_<module>_data` across all 17 modules.
   - Move `intake`, `communications`, and `ai_governance` DDL checks back into Tier 1; move all 17 modules' row/command checks cleanly into Tier 2.
   - Implement frozen `ModuleIntegrityReport`, `IntegrityFinding`, `SuggestedRemediation`, lock-protected `WorkspaceRuntime._degraded`, and `read_epoch` rotation.
   - Update local `BackupService` / `WorkspaceArchiveService` with `allow_degraded_capture` (Tier-1-strict) and Tier-2-aware restore reporting.
   - Keep `validate_latest_schema()` strict (Tier 1 + all Tier 2).
   - **Validation:** Unit & persistence tests verifying Tier 1 DDL failures in *every* module block the whole workspace, Tier 2 failures isolate only the failing module, and local backup/restore works on a Tier-2-degraded workspace.

2. **Slice 2 — Router-Level Isolation, Cross-Module Dependency Matrix, Composed Section Degradation & Probes**
   - Implement `require_module_ready(runtime, module_key, write=..., extra_modules=...)` and wire it into every module router's `ready()` helper (including all nested Finance/Lease/Maintenance/OwnerAccounting routes).
   - Wire `runtime.is_module_blocked(...)` into `HomeCompositionService`, `OperatorOverviewService`, `OperatorCoverageService`, and `OperatorSearchService` source adapters to emit `OperatorSectionUnavailable`.
   - Guard `build_nightly_late_fee_callback` against degraded `finance`.
   - Expose structured `{"status": "ok" | "degraded", "tier1Ready": true, "degradedModules": [...]}` on `/health/ready` and enforce `degradedModules == []` in `epm-pilot0-rollout.sh` / smoke checks.
   - **Validation:** API integration tests covering nested routes (`/api/leases/{id}/rent-expectations/*`, `/api/leases/{id}/security-deposit*`, `/api/expense-categories`), cross-module writes (`owner_accounting`, `maintenance-expense-links`), Home/Overview/Coverage partial availability (`200 OK`, no `$0.00`), and nightly late-fee skip.

3. **Slice 3 — Deterministic Remediation Engine, Pre-Fix Backup Gate, Audit Attribution & Local CLI/Loopback API**
   - Implement `remediation_registry.py` with `finance.void_superseded_prepaid_check`, precondition re-verification (`expectedFindingDigest`), exact `(expectedTargetRevision, idempotencyKey)` replay safety, `SupportActor` / `support_actor_scope`, and `("workspace_remediation", 1)` `AuditSnapshotPolicyRegistry` entry.
   - Implement fail-closed pre-fix backup verification (hosted `recovery_service` fingerprint check + local backup verification).
   - Add local CLI (`python -m app.platform.remediate_workspace`) and local-only `/api/workspace/integrity*` routes (explicitly rejected if `hosted is not None or operator_identity_inputs is not None`, matching `FORBIDDEN_PREFIXES`).
   - **Validation:** End-to-end tests for happy-path `FIN-007` remediation, live clearing without restart, idempotent retries, `409` on changed revision/finding/conflicting key, `409 pre_remediation_backup_required`, rollback on domain failure, and strict `validate_latest_schema` pass post-repair.

4. **Slice 4 — Hosted Admin ↔ Host Agent Unix Relay, `admin_0002` Migration & Background Drift Scan**
   - Add `admin_0002_integrity_remediation.py` forward Alembic migration on `admin.sqlite` + update `docs/database/admin-operations.md`, `overview.md`, `schema-resources.md`, and `hosted_schema.py`.
   - Add `InspectIntegrity`, `RecheckIntegrity`, and `ExecuteIntegrityRemediation` to `identity_relay.py`, `handoff_channel.py`, and `DestinationDispatch` (`SO_PEERCRED` + `IdentityBinding` + `access_epoch`).
   - Add MFA-fresh (`<= 15 min`), CSRF-protected, consent-audited Admin API endpoints (`/api/admin/operators/{id}/integrity`, `/check`, `/remediate`) and signed summary/source-observation propagation.
   - Add daily read-only online-backup drift scan to `WorkspaceBackupScheduler` with scratch headroom check, deduplicated alerts, and live `runtime._degraded` update.
   - **Validation:** Hosted relay auth/spoof/epoch/MFA/consent tests, Admin `operations` unknown-outcome reconciliation test, `admin_0001 -> admin_0002` brownfield upgrade test, and background drift scan test (zero writer-lock contention).

5. **Slice 5 — Operator UI & Admin Portal UI + Browser Acceptance**
   - Add `degradedModules` to `BootstrapResponse` (`GET /api/operator/bootstrap`) and regenerate `@epm/contracts`.
   - Update `mutations.ts` (`503 module_degraded` → pre-mutation rejected, `outcomeUnknown = false`), `shell.tsx` (hosted & local non-blocking banner), degraded module route cards, composed section unavailability copy, and local-only Settings → Data & Backup diagnostics & backup-first repair UI.
   - Update `AdminWorkspace.tsx` with list Integrity badge, detail Workspace Integrity panel, **Re-check integrity**, backup-ready gate, and MFA/consent confirmation modal.
   - **Validation:** `npm run lint`, `npm run format:check`, `npm run typecheck`, `npm run contracts:check`, `npm run build`, component/Playwright tests (Light/Dark, 390px/900px/1440px, 200% zoom, keyboard/focus, hosted vs local branching).

6. **Slice 6 — `operator_recovery` Quarantine Schema Update, Action & Operational Docs/Manual**
   - Extend `operator_recovery_records` status CHECK to allow `'quarantined'` (in greenfield `0001_initial_schema.py` while greenfield, or via forward Alembic migration post-greenfield), update `validate_operator_data` & `validate_command_recovery`, implement `operator.reconcile_or_quarantine_recovery_record`, and update `docs/database/` and `app/workspace_audit.py`.
   - Update [Backup, Restore & Maintenance Runbook §6](../hosting/operations/backup-restore-and-maintenance.md#6-handling-production-workspace-validation-failures-workspace_invalid), [Pilot 0 Admission & Incidents](../hosting/operations/pilot0-admission-and-incidents.md), and affected `manual/` pages.
   - **Validation:** Brownfield upgrade test from current head revision, `outcome_unknown` reconciliation vs. corrupt draft quarantine tests, and strict `validate_latest_schema` verification.

---

## 9. Validation Test Matrix

| Validation Area | Required Automated & Operational Proofs |
| --- | --- |
| **Happy paths** | Clean DB starts with `degradedModules == []` and `/health/ready` `{"status": "ok"}`. Tier 2 `finance` failure blocks all Finance reads & writes (including nested `/api/leases/{id}/rent-*` and `/api/leases/{id}/security-deposit*`) with `503 module_degraded`, degrades Home/Overview/Coverage money sections cleanly (`200 OK`, no `$0.00`), and keeps Properties/Leases/Tasks/Maintenance/Providers serving `200 OK`. Tier 2 failure in a read-safe non-financial module (e.g., `vendors`) keeps `GET /api/providers` serving `200 OK` with `X-EPM-Module-Degraded: vendors` while blocking `POST`/`PATCH` with `503 module_degraded`. Admin approves `finance.void_superseded_prepaid_check` (with verified backup, fresh MFA, consent ref) → Finance clears live without restart and `read_epoch` rotates. |
| **Invalid combinations & security boundaries** | Tier 1 DDL/Alembic/FK/audit failure in *any* of the 17 modules blocks the entire workspace (`503 workspace_invalid` / hosted Minimal Recovery Mode). Public Operator HTTPS requests to `/api/workspace/integrity*` return `403 hosted_route_forbidden` on hosted. Unregistered `actionId` returns `400`. Missing/stale MFA (`> 15 min`), missing CSRF, missing consent ref, wrong `SO_PEERCRED` UID, stale `access_epoch`, or mismatched `expectedFindingDigest` / `expectedTargetRevision` fail closed (`401`/`403`/`409`). Dirty/unbacked-up workspace refuses remediation (`409 pre_remediation_backup_required`). |
| **Idempotency & retry behavior** | Replaying an approved remediation with the exact same `(idempotencyKey, actionId, targetId, expectedTargetRevision, expectedFindingDigest)` after success (or after simulated relay timeout / `unknown` Admin operation) returns the exact original committed receipt without double-voiding or `409`. Reusing the same `idempotencyKey` with different target/revision/action fails closed with `409 SemanticConflict`. |
| **Transaction rollback** | Injecting an exception mid-remediation (after domain write or during `workspace_remediation` audit append) rolls back the SQLite transaction completely: target row, `command_operations`, and `audit_events` remain unchanged, and the module remains isolated in `runtime.degraded_modules`. |
| **Persistence & schema validation** | After remediation, both `validate_latest_schema()` (strict) and `diagnose_workspace` pass with zero findings; `audit_events` (`actor_kind='system'`, `actor_reference='admin:<principal_id>'` on hosted; `'local_operator'` on local) and `GET /api/audit/events` pass presentation policy validation (`("workspace_remediation", 1)`). Brownfield Alembic upgrades (`admin_0001 -> admin_0002`, Slice 6 `business` migration) preserve all existing rows, IDs, and FKs. |
| **Backup / restore** | Hosted `operator_backup_runner.py` / `HostedWorkspaceRecoveryService` captures a verified off-host point of a Tier-2-degraded workspace without error; restoring that pre-fix point re-detects the same Tier 2 degradation on open. Local `BackupService` captures a Tier-1-verified pre-fix backup of a degraded workspace (`allow_degraded_capture=True`) and restores it preserving degradation status; post-remediation backups pass strict `validate_latest_schema()`. |
| **Query budget / N+1 & lock constraints** | Request-path gating performs zero SQLite queries (`O(1)` in-memory snapshot check). Admin `/api/admin/operators` list reads `operator_source_observations` in a single bounded query with zero per-operator fan-out. Startup/re-check/nightly Tier 2 checks run once per trigger on a read-only `sqlite3.backup` copy (zero live writer-lock blocking) and stay bounded within existing query budgets (`Home` 64/24 SELECT ceilings unchanged). |
| **UI & accessibility acceptance** | Hosted vs. local banner copy and controls branch cleanly; `503 module_degraded` preserves unsaved form input without triggering `outcome_unknown` or full-workspace `WorkspaceGate`; WCAG 2.2 AA contrast in Light/Dark themes, keyboard/focus order, 320px/390px/900px/1440px reflow, and 200% zoom pass without horizontal page scroll. |

---

## 10. Accepted Decisions (Confirmed 2026-12-09)

1. **Maximize safe availability on degraded modules:** Block all writes (`503 module_degraded`) on any degraded module. Block **both reads and writes** for financial/computed-total modules (`finance`, `owner_accounting`) and `operator_recovery` where reading inconsistent state is unsafe; allow **read-only (`GET`) access** (with `X-EPM-Module-Degraded` header and UI read-only notice, failing closed on any row-level error) for non-financial reference/operational modules (`portfolio`, `parties`, `tenants`, `leases`, `inspections`, `maintenance`, `tasks`, `vendors`, `owner_management`, `communications`, `files`, `intake`, `ai_governance`, `operator_coverage`).
2. **Phasing for `operator_recovery` quarantine (Slice 6):** Keep Slices 1–5 free of `business` DB DDL changes (delivering full Tier 1/2 isolation, `finance.void_superseded_prepaid_check`, hosted Admin relay, and Operator/Admin UI first) and deliver the `operator_recovery_records` / `operator_operations` greenfield baseline update (`status = 'quarantined'` / `action = 'quarantined'`) + `operator.reconcile_or_quarantine_recovery_record` in Slice 6 (with greenfield `admin_0001_initial` updates for `remediate_integrity`/`check_integrity` and `degraded_modules_json`).

---

## 11. Implementation Checkpoint (2026-12-09 — Slices 1–5)

- **Pre-Slice Cleanup:** Reverted the uncommitted v1 prototype files (`api.py`, `runtime.py`, `service.py`, `diagnose_workspace.py`, `product_migrations.py`, `shell.tsx`, OpenAPI contracts, and removed `module_integrity_findings.py`, `module_remediation.py`, `test_module_remediation.py`).
- **Slice 1 (Tier 1 DDL-Only vs. Tier 2 Data/Command Split & Thread-Safe Runtime):** Factored all 15 mixed module validators into DDL-only Tier 1 `validate_<module>_structure` and Tier 2 `validate_<module>_data`; created `application/apps/server/app/platform/module_integrity.py` (`ModuleIntegrityReport`, `IntegrityFinding`, `SuggestedRemediation`, `READ_BLOCKED_MODULES` vs. `read_only`); upgraded `WorkspaceRuntime` (`RLock`, immutable `MappingProxyType`, `read_epoch` rotation); added `allow_degraded_capture` / `allow_degraded` to local `BackupService` and `WorkspaceArchiveService`.
- **Slice 2 (Router-Level Isolation, Composed Views & Probes):** Added `module_integrity_dependency` and `require_module_ready` in `application/apps/server/app/platform/api_errors.py`; guarded all 20 module routers in `application/apps/server/app/bootstrap/api.py` (covering nested routes such as `/api/leases/{id}/security-deposit*` and `/api/expense-categories`) plus transitive `finance` write guards on `owner_accounting` and `maintenance` expense links; wired `OperatorSectionUnavailable` in `HomeCompositionService`, `OperatorOverviewService`, and `OperatorCoverageService`; guarded `build_nightly_late_fee_callback`; exposed `degradedModules` on `GET /api/operator/bootstrap` and structured `{"status": "ready" | "degraded", "tier1Ready": true, "degradedModules": [...]}` on loopback `/health/ready`.
- **Slice 3 (Deterministic Remediation Engine, Audit Attribution & Local API/CLI):** Added `SupportActor` / `support_actor_scope` (`actor_kind = "system"`, `actor_reference = "admin:<principal_id>"`) in `actor_context.py` and `AuditRecorder`; registered `("workspace_remediation", 1)` in `AuditSnapshotPolicyRegistry`; implemented `application/apps/server/app/platform/remediation_registry.py` (`finance.void_superseded_prepaid_check`, precondition digest check, exact `(expectedTargetRevision, idempotencyKey)` replay, pre-fix backup gate) and local CLI `remediate_workspace.py` + local-only `/api/workspace/integrity*` routes (omitted on hosted).
- **Slice 4 (Hosted Admin ↔ Host Agent Unix Relay & Daily Drift Scan):** Added `InspectIntegrity`, `RecheckIntegrity`, and `ExecuteIntegrityRemediation` relay messages to `handoff_channel.py`, `identity_relay.py`, `DestinationDispatch`, and `operator_identity_runtime.py`; added MFA-fresh (`sensitive=True`), CSRF-protected, `admin_audit`-logged Admin endpoints `/api/admin/operators/{operator_id}/integrity`, `/check`, and `/remediate` in `hosted_admin/api/router.py` (using existing `admin_audit` without requiring an `admin.sqlite` DDL bump); added daily read-only `sqlite3.backup` drift scan to `WorkspaceBackupScheduler`.
- **Slice 5 (Operator & Admin UI + OpenAPI Contracts):** Regenerated `@epm/contracts`; updated `mutations.ts` (`503 module_degraded` treated as pre-mutation rejection with `outcomeUnknown = false`); replaced raw `fetch` in `shell.tsx` with typed `bootstrap.degradedModules` banner (distinguishing `blocked` vs. `read_only` and hosted vs. local); added Workspace Integrity & Remediation panel to `AdminWorkspace.tsx`.
- **Slice 6 (Implemented & Verified — 2026-12-25, Greenfield Baseline & Review Hardening):**
  - Updated greenfield `OperatorRecoveryModel` (`status IN (..., 'quarantined')`), `OperatorOperationModel` (`action IN (..., 'quarantined')`), `RecoveryMetadata.status` contract, and greenfield `admin_0001_initial.py` (`operations.kind` adding `check_integrity`/`remediate_integrity` + `operator_source_observations.degraded_modules_json`), regenerating `@epm/contracts`.
  - Updated `validate_operator_recovery_data`, `validate_operator_data`, `validate_command_recovery`, `validate_coverage_recovery`, and `_validate_operations` (bypassing historical `recovery_save` `validate_payload` on quarantined records, accounting for `command_attempt_fences` on `recovery_quarantined`, enforcing terminal `quarantined`, and accepting `actor_kind = "system"` / `actor_reference = "admin:*"` for remediated recovery transitions).
  - Shared per-row validators between `schema_validation.py`, `coverage_recovery.py`, and `module_integrity.py` across command-bound and standalone (`coverage.review`, etc.) forms, gated Branch A on `status in {"outcome_unknown", "reconciled"}` + preserved-field history alignment + standalone fingerprint recomputation, and ensured uncommitted non-hex fingerprints still receive a deterministic `command_attempt_fences` closure.
  - Bypassed interactive `ManagedDraftLeases` under `support_actor_scope` (clearing stale draft leases on quarantine), moved `maintenance_active()` inside the hosted single-writer lock with `workspace_mutation_scope` + `access_meta` admission fencing, added configured scratch headroom + deduplicated drift alerting to `run_daily_drift_check`, moved `GET /api/operator/changes` outside `operator_recovery` gating, and safely rejected `GET /api/operator/recovery/{id}` for quarantined rows with HTTP `409`.
  - Split local FastAPI integrity routes/DTOs (`local_integrity_router.py`, typed `RecoveryRemediationResult`, local pre-fix backup endpoint) from Open/Closed `RemediationActionSpec` dispatch in `remediation_registry.py` (rechecking both `operator_recovery` and `operator_coverage`).
  - Fixed `AdminControlService.record_integrity_audit` typo, added idempotent `admin.sqlite` `operations` persistence (`begin_integrity_remediation` / `complete_integrity_remediation`, `unknown` on relay failure, exact `admin_op_id` reuse on retry, `O(1)` `degraded_modules` list projection), implemented local Settings → Data & Backup repair UI (`local-integrity.tsx`), added Admin list Integrity pill, hosted `supportContact` banner, and degraded route blocked/read-only views (`shell.tsx`).
  - Updated `docs/database/` (`operator-business/files-intake-ai-and-platform.md`, `admin-operations.md`, `overview.md`, `schema-resources.md`), operational runbooks (`backup-restore-and-maintenance.md`, `pilot0-admission-and-incidents.md`), `manual/data-and-recovery.md`, and `docs/active/README.md`.
