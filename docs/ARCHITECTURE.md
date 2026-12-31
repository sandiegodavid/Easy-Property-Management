# Application architecture

## System at a glance

Easy Property Management (Stedana) is a **hosted-first** modular monolith with one isolated workspace per operator business for US portfolios. It uses React/Vite/TypeScript, FastAPI/Python, SQLAlchemy, a current Alembic SQLite baseline, and a private workspace file store. In production, each operator runs in an isolated hosted container behind the Cloudflare Tunnel + Caddy gateway with managed identity, Admin provisioning, and off-host encrypted Cloudflare R2 + GCP Cloud KMS recovery (see [Hosted Live Architecture](hosting/ARCHITECTURE.md)). Local mode remains supported for development, testing, and synthetic demos. Modules deploy together and keep separate business ownership.

```text
Browser (Operator / Admin · HTTPS via Cloudflare + Caddy · or local dev loopback)
    │ same-origin REST / generated OpenAPI contracts
    ▼
FastAPI · hosted origin/session policy (or local dev loopback) · packaged web assets
    │
    ├─ source-owned domain services and application ports
    ├─ Operator compositions, preferences and form recovery
    └─ shared runtime, audit, errors and storage mechanics
    │
    ├─ private workspace SQLite database (persistent container mount / local dev folder)
    ├─ managed evidence files (local/demo filesystem; hosted Cloudflare R2 CSE under STORAGE-001)
    └─ off-host encrypted recovery (Cloudflare R2 + GCP Cloud KMS; platform secret custody)
```

The backend and core UI-001 browser workflows are implemented, including Money, Maintenance, Tasks/communications, search and information review, manual Intake and capability-gated AI Settings/review. [Current UI guides](ui/operator-experience.md) describe behavior; [validation evidence](ui/validation.md) records completed packaged-browser and restart/restore acceptance. DASH-001 Home aggregation is delivered. [Onboarding](active/onboarding/README.md) and INGEST-002 own their respective intake and review UI; ASST-001 and its transport/source features include assistant setup and health. LEGAL-001 and HOA-001 include their deferred interfaces. A bounded EPM-invoked drafting action may be delivered independently of assistant connection. The [product brief](PRODUCT_BRIEF.md) describes intended scope and the [backlog](FEATURE_BACKLOG.md) tracks delivery; production AI availability remains separately registered and gated.

## Ownership map

| Implemented package | Authority | Current reference |
| --- | --- | --- |
| `workspace` | External workspace identity/readiness and encrypted portable recovery | [Workspace](modules/workspace.md) |
| `audit` | Append-only record history and snapshot read marker | [Audit](modules/audit.md) |
| `files` | Logical file identity, exact storage/integrity and owning links | [Files](modules/files.md) |
| `parties` | Reusable person/organization identity and contact methods | [Parties](modules/parties.md) |
| `portfolio` | Properties, Spaces, ownership, occupancy and availability | [Portfolio](modules/portfolio.md) |
| `tenants` | Tenant role/profile and contact preference | [Tenants](modules/tenants.md) |
| `leases` | Terms, participants, contract lifecycle, renewal and termination | [Leases](modules/leases.md) |
| `inspections` | Condition reports, evidence, acknowledgment and comparison | [Inspections](modules/inspections.md) |
| `maintenance` | Property issues, reporter attribution, quotes, assignments, appointments and work journals | [Maintenance](modules/maintenance.md) |
| `vendors` | Provider profiles, categories, references and reputation links | [Providers](modules/providers.md) |
| `finance` | Expected/recorded rent, actual expenses/refunds, checks, deposits and summaries | [Finance](modules/finance.md) |
| `owner_accounting` | Owner rent claims and verified Finance receipt provenance | [Owner accounting](modules/owner-accounting.md) |
| `owner_management` | Client-owner operational concern lifecycle | [Owner management](modules/owner-management.md) |
| `tasks` | Actions, deadlines, reminders and independent waiting/follow-up | [Tasks](modules/tasks.md) |
| `communications` | Manual recorded interaction history and explicit context | [Communications](modules/communications.md) |
| `intake` | Canonical retained source evidence, identity and revision lineage | [Intake](modules/intake.md) |
| `ai_governance` | Provider-neutral configuration, governed generation/review infrastructure | [AI governance](modules/ai-governance.md) |
| `operator` | Bounded source compositions, information review, preferences and incomplete forms | [Operator](modules/operator.md) |

Hosted control and runtime packages (`host_agent`, `hosted_access`, `hosted_admin`, `hosted_recovery`) live alongside business modules under `application/apps/server/app/modules/` and are documented in [Hosted Live Architecture](hosting/ARCHITECTURE.md).

Navigation names differ from package boundaries. An Owners view can compose Portfolio, concerns, communication and whole-property money; it does not own those records. Documents and interactions are contextual. Operator composes Home from source-module reads in `bootstrap/operator_support.py` and registers those reads in `bootstrap/api.py`. Legal/HOA cases, spreadsheet intake and connected-assistant transport are separate planned delivery, rather than existing modules hidden behind the navigation.

## Module structure and composition

Server modules live in `application/apps/server/app/modules/<module>/`:

- `domain/`: values, invariants and snapshot policies.
- `application/`: use cases, transaction-aware ports and consumer-neutral read facts.
- `infrastructure/`: owning SQLAlchemy models, repositories, units of work and adapters.
- `api/`: strict typed contracts, router validation and stable error mappings.
- `tests/`: focused executable domain/HTTP/persistence specifications.

[bootstrap/api.py](../application/apps/server/app/bootstrap/api.py) wires services and routers. The other bootstrap files compose context validation, File link policies, source adapters, recovery forms and immutable-result readers. Cross-module policy goes through small application protocols; a consumer must not import another domain's ORM model/repository. Source adapters own source queries; consumers own their workflow and presentation.

## Records and coordinated operations

A Property is a top-level reporting aggregate; Space is an independent child with occupancy/availability history and Lease references. Party is shared identity with multi-valued contact methods, while Tenant/Provider profiles and client-owner relationships add roles. File metadata and provider location are centralized; source records store validated associations rather than copied paths/hash metadata.

Source authority must remain visible across coordination:

- Lease contractual transitions use Portfolio's complete source-timeline operation, with independent Lease/Space revisions and one caller transaction.
- Finance explicitly synchronizes Lease terms and records money. Lease execution does not silently create expectations. Quotes, scheduled checks and owner claims are not received income/spending.
- Owner report verification adopts/creates one Finance receipt atomically. Inspection evidence supports reviewed deposit deductions without deciding them.
- Source workflows can create linked Tasks and Files atomically through application ports; Task/appointment/journal completion does not resolve a physical issue automatically.
- Operator recovery prepares an attempt and reads the original owning result; it never dispatches or authorizes the business command itself.

## Shared platform contracts

[Persistence](platform/persistence.md) defines immediate writes, deferred snapshots, current-schema validation, Tier 1 (DDL) vs. Tier 2 (module-scoped) integrity isolation, offline `python -m app.workspace_audit` verification sharing the runtime validator registry, original-result replay, and portable validation. [Command history](platform/command-history.md) defines the shared `app/platform/command_history/` spec, envelope, and chain validation kit. [API contracts](platform/api-contracts.md) defines the shared problem envelope and generated-contract boundary. [Transport and security](platform/security-and-audit.md) defines hosted gateway/session references, local dev Host/Origin controls, secrets and disclosure.

Store monetary values as integer USD cents and exact formatted decimal strings. Use stored Property zones for business dates, aware UTC instants for event time and explicit captured `asOf` for read classifications. Keep aggregate revisions, append markers and runtime epochs distinct.

One server process per workspace owns the writer lock. SQLite in WAL mode suits the per-workspace hosted container workload; network shares/cloud-synchronized live database access are unsupported operating assumptions. Backups use validated consistent snapshots rather than copying live journal files independently. No distributed queue or background job framework is assumed; hosted containers run internal jittered backup/watchdog loops and local dev uses an explicit optional backup scheduler.

## Planned owner accounting

[Owner accounting](active/owner-accounting/README.md) extends the existing module with effective financial agreements, an owner-property subledger, fee and payout obligations and immutable statements. Finance passes classified source components to an application port inside the original write transaction. Post exact allocations or durable exceptions once, including OWNER-003 adoption and corrections. No recursive financial command. Approvals use live authenticated requests, scoped revisions and original-result recovery. Background preparation cannot approve or move funds. FILE publication uses recoverable staging outside the writer. PAY-002 and PORTAL-002 consume qualified results later.

## Planned hosted portfolio setup

[ONBOARD-001–003](active/onboarding/README.md) coordinate source-owned commands inside each hosted workspace. Access controls the temporary Editor and live revocation. Platform Admin receives operational metadata only. Encrypted temporary sources and unapproved preparation survive restarts outside FILE and business backups. Committed operations, provenance and receipts share business recovery. A bounded workspace job applies Primary-approved groups. Restore fences jobs and revokes assistance. Lease and Finance own agreement origin, coverage and opening positions.

## Planned workspace CSV export

[DATA-004](active/DATA-004_DESIGN.md) adds an operator-side `exports` module. A verified Primary selects [allowlisted business projections](active/DATA-004_CSV_CONTRACT.md). A supervised worker reads one pinned snapshot through source-owned ports. Finance independently reconciles the consolidated Money projection on that snapshot. Isolated failures can produce an explicitly partial package of complete files.

The destination runtime owns fresh authorization. A separate protected operational store owns idempotent jobs, audit and expiry. Host admission accounts for private encrypted staging alongside portable export capacity. The ordinary ZIP is delivered only on authorized request. Exclude artifacts and grants from backup and restore. Keep encrypted recovery, document content delivery and import independent.

## Optional AI and future integrations

The production AI action/adapter/redaction/source registries are currently empty. Governance infrastructure, configuration and synthetic tests do not establish production model or assistant capability. Built-in models use registered provider-neutral ports and explicit cloud/device disclosure. Assistant transports require separate grants/adapters and reviewed proposals; no vendor is mandatory.

The [accepted AI design](active/ai/README.md) adds bounded workspace jobs, host-managed inference and Gmail connectivity, review in Home and qualified activation. Redact all PII before egress. Remote MCP is conditional. Local runtime is for development, testing and demos. [Offline recovery](active/SUB-011_DESIGN.md) is a separate future reader. Sheets acquisition is deferred and Universal Reader research is suspended.

## Frontend and deployment

[Frontend architecture](ui/frontend-architecture.md) maps bootstrap, route/capability registry, server/form/recovery state and packaged delivery. In hosted production, each container serves trusted compiled assets behind the Cloudflare Tunnel + Caddy gateway with registered origins and managed sessions; local development explicitly allows an exact loopback Vite origin. Workspace data never enters the public bundle or Git.

## Hosted composition

[HOSTED-001](hosting/design/mvp/delivery-plan.md#implementation-slices) and [Hosted Live Architecture](hosting/ARCHITECTURE.md) define the primary production runtime. The modular business core runs in dedicated non-root operator containers with persistent private SQLite/files, one authoritative writer, registered subdomains, and shared Cloudflare gateway + central managed login. Admin/control jobs, protected inventory/host agent, and effective hosted-access authority remain distinct from each business workspace. PostgreSQL, Kubernetes, staff collaboration, and local/cloud sync are not prerequisites.

Pilot 0 (`H01–H06`) is **LIVE / GO** for invited operators within qualified capacity with isolation, identity, usage safeguards, and nightly verified off-host/control recovery proofs. `H07` (automated Add Operator) is implemented and deployed (live canary smoke & transactional email gates pending), and `STORAGE-001` (Cloudflare R2 evidence storage + quota retirement) is implemented and locally verified (live GCP/Cloudflare Worker rollout pending). Remaining `H08–H12` slices cover commercial subscription management, later provider billing, releases, runtime management, and growth qualification.

**[Workspace subscriptions](hosting/design/mvp/workspace-subscriptions.md) (`SUB-001`–`SUB-003` implemented & locally verified; hosted qualification and `SUB-004`–`SUB-011` pending).** Admin owns versioned `workspace_policies` and `workspace_subscriptions`. Hosted Access applies trusted revisions independently of session revocation. Portfolio counts active Spaces under active parents in the business transaction and enforces unit limits (`unit_limit_exceeded`) pre-commit. A shared workspace guard serializes policy changes and capacity writes across the two stores. Admin displays asynchronous observations. Restore preserves current grants and records restore-time unit overage. Unit caps, infrastructure safeguards (`r2-sqlite-v1`), and service permissions are independent. The `StandaloneUnlimitedPolicy` is limited to development, tests and demos.

PORTAL-001/002 add tenant/owner grants and scoped source compositions after hosting. No portal reuses the broad operator actor or opens another workspace/control database. Operator, tenant and owner rent/lease/payment views share source facts; Maintenance owns tenant issues, Owner management owns owner concerns and Finance owns rent/late-fee accounting. [Portal plan](active/PORTALS_IMPLEMENTATION_PLAN.md) defines UI/backend acceptance; [Finance](modules/late-fees.md) owns reviewed late-fee assessment and publishes source-owned explanations.

All four portals (Admin, Operator, Tenant, Owner) are **hosted-only in production** and support local development/testing with isolated fixtures and explicit test origins. Local dev/demo composition must not expose test-auth adapters in production. The [deployment matrix](hosting/design/mvp/scope.md#development-and-production-deployment-boundary) governs composition; development preserves separate store and actor authority.

Admin, Operator and future Tenant/Owner have independently deployable qualified release artifacts and assignments. Operator versions remain per workspace; shared Admin/portal artifacts use their own deployment assignment. Compatibility manifests gate API/auth/schema combinations; shared source ownership and a single business writer remain unchanged. Frontend-only releases do not run DDL or restore business data. See the [release policy](hosting/design/mvp/releases.md#independently-scheduled-release-upgrades).

## Planned hosted tenant payment boundary

[PAY-001](active/PAY-001_DESIGN.md) owns hosted tenant payment execution and its tenant/operator workflows; PORTAL-001 composes it with published lease terms, FIN-009 assessed fees and issue reporting. PAY-002 supports qualified owner/operator payment directions for PORTAL-002. HOSTED-001 owns operator authentication, effective subscriptions, quotas and recovery; Payments consumes those ports rather than building manual pilot entitlements. Stripe operator billing does not select or qualify the rent processor. No payments or tenant/owner access are included in Pilot 0.

A new Payments module owns processor intent/reservation, mandate, event inbox/outbox, reconciliation and payment-help workflows. Finance remains authoritative for received rent, allocations, fees and corrections through source-owned transactional ports. Payment confirmation and recipient payout are separate. Tenant actors and scoped read/API routes cannot reuse broad operator authority. Processor-hosted screens handle bank details; credentials and live hosted identity/execution authority remain outside portable business data.

Payment initiation persists intent/reservation/audit before external calls, and uses stable provider keys and reconciliation for uncertain outcomes. Restore fences collection until independently reauthorized and reconciled. The design includes worker lifecycle, quota headroom, source-owned excess-funds handling and mandatory tenant/operator browser acceptance. The existing synthetic operator demo does not establish payment or tenant-access readiness.
