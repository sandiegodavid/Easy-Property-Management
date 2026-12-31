# Developer documentation

**Planned owner accounting** · [Owner balances, fees, disbursements and statements](active/owner-accounting/README.md) with ordered delivery and cross-module qualification.

**Planned customer setup** · [Hosted onboarding, design and release gates](active/onboarding/README.md) covers personal assistance, portfolio intake, existing tenancies and financial cutover.

Operators should start with the separate [operator manual](../manual/README.md), which covers installation/setup and task-based use. This directory is the developer reference.

## Start here

Read these in order for the whole project. Easy Property Management (Stedana) is **hosted-first**: production runs as dedicated hosted Operator containers with managed identity, Admin provisioning, and off-host encrypted recovery. Local is for development, tests and synthetic demos. See the planned [offline recovery edition](active/SUB-011_DESIGN.md).

1. [Repository README](../README.md): hosted-first overview, container/local development setup, and test commands.
2. [Hosting hub](hosting/README.md) and [Hosted Live Architecture](hosting/ARCHITECTURE.md): production topology, 6-store ownership, identity/session security, and off-host recovery.
3. [Product brief](PRODUCT_BRIEF.md): intended users, operating vocabulary, and hosted-first product scope.
4. [Architecture](ARCHITECTURE.md): module/data boundaries, shared business core, and hosted composition.
5. [Current modules](#current-modules): implementation guides and code/test entry points.
6. [Hosted implementation slices](hosting/design/mvp/delivery-plan.md#implementation-slices): Pilot 0 (`H01–H06`) LIVE/GO, `H07` deployed (live smoke & email pending), `STORAGE-001` & `SUB-001`–`SUB-003` implemented locally, and remaining `H08–H12` gated on Pilot 0 evaluation.
7. [Portal plan](active/PORTALS_IMPLEMENTATION_PLAN.md) and [backlog](FEATURE_BACKLOG.md): tenant/owner follow-up, FIN-009 late fees, and PAY-001/002 payment ownership.
8. [Active work](active/README.md): other remaining delivery and proposed changes.

See the [Pilot 0 operating boundaries](hosting/README.md#pilot-0-boundaries) and [operations handbook](hosting/operations/README.md) for what the hosted pilot supports today.

For a specific change, read its owning module, relevant shared platform contract and active feature design. Historical backlog designs are optional rationale, not the starting point.

## Current modules

| Area | Read first | Common deep dive |
| --- | --- | --- |
| Workspace data | [Workspace](modules/workspace.md) | Workspace identity, readiness, offline `workspace_audit`, module-scoped integrity, portable export/backup and hosted R2 reference backups |
| History | [Audit](modules/audit.md) | Fail-closed events, privacy policies and read markers |
| Evidence | [Files](modules/files.md) | Publish/rollback, owning links, local file integrity and hosted Cloudflare R2 CSE (`STORAGE-001`) |
| People | [Parties](modules/parties.md), [Tenants](modules/tenants.md) | Identity, contacts, role guards and participants |
| Portfolio | [Portfolio](modules/portfolio.md) | Ownership, Property/Space revisions, occupancy timelines and unit capacity (`SUB-002`/`003`) |
| Leasing | [Leases](modules/leases.md), [Inspections](modules/inspections.md) | Contract/physical lifecycle, condition evidence and comparison |
| Repairs | [Maintenance](modules/maintenance.md) | Issues, reporter attribution, quotes, assignments, appointments and append-only work journals |
| Providers | [Providers](modules/providers.md) | Categories, services, prior work and reputation |
| Money | [Finance](modules/finance.md), [Owner accounting](modules/owner-accounting.md) | Rent, [late fees](modules/late-fees.md), actual expenses, deposits, reports and owner claims |
| Owner operations | [Owner management](modules/owner-management.md) | Concern context, lifecycle and follow-up |
| Coordination | [Tasks](modules/tasks.md), [Communications](modules/communications.md) | Deadlines, waiting, reminders and manual interaction history |
| Source intake | [Intake](modules/intake.md) | Evidence envelope, provenance, deduplication and sensitive reads |
| Optional AI | [AI governance](modules/ai-governance.md) | Configuration, registries, review and uncertain external effects |
| Operator support | [Operator](modules/operator.md) | Composed reads, information review, search, preferences and recovery |
| Browser interface | [Operator experience](ui/operator-experience.md), [Frontend architecture](ui/frontend-architecture.md) | [Workflows](ui/workflows.md), [validation](ui/validation.md), state and dispatch |

## Shared contracts

- [Project lifecycle](PROJECT_LIFECYCLE.md): the project remains greenfield through AI
  triage phase 2. Reassess earlier before admitting durable customer data.

- [Developer tools and demo guides](development/README.md): script reference, external
  synthetic workspace setup and seeded-demo browser acceptance.
- [Shared hosted contract rules](platform/hosted-contracts.md): canonical intent,
  original outcomes and bounded read envelopes; identity-specific behavior remains
  in [Hosted MVP Live Architecture](hosting/ARCHITECTURE.md).
- [Database schema master](database/overview.md): start with shared ownership and conventions, then use the focused per-store dictionaries in `database/` for business, Admin, inventory, access, and recovery. It also links initialization and validation guidance.

- [Persistence, transactions and validation](platform/persistence.md).
- [Command history](platform/command-history.md): shared `app/platform/command_history/` envelope, runner, `SpecAuditScope`, and chain validation kit.
- [API errors, reads and original-result recovery](platform/api-contracts.md).
- [Transport, secrets and audit disclosure](platform/security-and-audit.md) (hosted gateway boundaries and local development loopback policy).
- [Code quality and validation commands](CODE_QUALITY.md).

## Delivery, decisions and research

[Workspace CSV export](active/DATA-004_DESIGN.md) and its [file and field contract](active/DATA-004_CSV_CONTRACT.md) describe spreadsheet portability. For encrypted backup and restore see [hosted recovery](hosting/design/mvp/recovery.md).

[Feature backlog](FEATURE_BACKLOG.md) owns feature status, outcome and dependencies. [Current UI guides](ui/operator-experience.md), [workflows](ui/workflows.md), [frontend architecture](ui/frontend-architecture.md) and [validation evidence](ui/validation.md) describe completed core browser and Home delivery. [Active designs](active/README.md) contain proposed domain changes, feature-owned spreadsheet/issue-review, connected-assistant and deferred legal/HOA workflows. The [AI architecture](active/ai/README.md) and [delivery gates](active/ai/delivery-plan.md) guide managed workflows and future interoperability. Completion requires its acceptance gate, not merely a guide or design approval.

[Decisions](DECISIONS.md) preserves agreed rationale, including future product decisions. [Roadmap](ROADMAP.md) groups intended delivery. [Research](research/README.md) contains dated external investigations and experiments; findings need verification before implementing a changing provider/runtime capability.

[Hosting](hosting/README.md) contains the **HOSTED-001** status index, [live architecture & decisions](hosting/ARCHITECTURE.md), [operations & deployment handbook](hosting/operations/README.md), [Hosted MVP design](hosting/design/HOSTED_MVP_DESIGN.md), and [qualification evidence](hosting/qualification/README.md).

## Historical material and traceability

[Archive](archive/README.md) retains completed designs, superseded partial-design snapshots and delivery/validation records. [Document inventory](DOCUMENT_INVENTORY.md) maps every relocated source to its current guide, active work and historical record. Partial snapshots are explicitly not completed features.

[pending_code_review_comments](pending_code_review_comments) remains the review queue; this documentation reorganization does not close findings. [Agent notes](agents) are working guidance, not a second source of current architecture.

## Documentation maintenance

When implementing a feature, update its module guide for verified behavior and keep the active design focused on the remaining difference. Update API/model/baseline/validators/generated contracts together where applicable. Record acceptance evidence in the active plan, then update backlog status. When acceptance is complete, archive the active feature design and link its outcome from the backlog to the current module guide.

Keep shared rules in platform guides, domain policy in the owning module and status/dependencies in the backlog. Link exact code/schema/test entry points instead of duplicating every field or full API schema. Preserve necessary rationale/history in the archive, and extract unfinished obligations before archiving a plan. An unverified design-versus-code discrepancy belongs in active work/review; it must not be described as current capability.

Under `application/`, keep READMEs short: directory purpose and links to the owning
guide. Detailed developer instructions belong here; operator task instructions belong
in `manual/`. Update the authoritative guide and its navigation links together.

When an operator-facing route, action, setup command or capability changes, update the corresponding [manual chapter](../manual/README.md) and its [operation index](../manual/operation-index.md). Keep developer internals in these guides and operator task steps in the manual.

Use operator-facing feature names in current prose. For Information review, preserve internal `coverage` identifiers only when referring to code or contracts; follow the [terminology mapping](modules/operator.md#information-review-and-search).
