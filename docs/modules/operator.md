# Operator compositions, information review and form recovery

## Responsibility and bootstrap

Operator composes source-owned facts for property/owner directories and overviews, search and information review. It owns preferences, manual information-review provenance and incomplete-form recovery. It cannot turn a presentation fact into a domain transition.

Bootstrap returns a typed ready/busy/unavailable envelope before domain reads, with validated workspace identity/runtime epoch, capabilities, truthful writer permission, and non-PII Tier 2 module degradation notices (`degradedModules`, `module_integrity.py` — isolating `operator_recovery` as read-blocked and `operator_coverage` as read-only with `X-EPM-Module-Degraded`). Unavailable is never an empty portfolio. Supported recovery actions distinguish actual operations from local setup guidance. Ordinary operations enforce runtime readiness inside their application boundary.

## Preferences and navigation

Server `operator_preferences` persists `light`/`dark`, destination order, and hideable destinations, with revision-zero defaults read without writing. In the browser (`theme.ts`, `preferences.tsx`), **Use system appearance** (`"system"`, following `prefers-color-scheme: dark`) is the first-run default stored in browser `localStorage` and auto-saved immediately on change; explicit Light/Dark overrides also auto-save locally, while navigation order/visibility persists through revision-safe **Save preferences** (`operator_preferences`) with atomic audit and original-result recovery. Home/Settings are fixed; hidden destinations remain under More and contextual links.

In hosted workspaces, `GET /api/hosted/settings` and `POST /api/hosted/settings/verify-evidence` additionally project `SUB-001`–`SUB-003` unit-based subscription/capacity status, fair-use storage limits, backup protection, and batched post-restore R2 evidence verification.

## Directories and overviews

One deferred snapshot and one captured instant govern source selection, counts and hydration through neutral batched ports. Directory defaults are 50/max 100; contextual sections default 10/max 50, each with matching total/continuation and typed targets. Membership/filter/order failure fails that collection; independent section failures leave other sections available.

Owners are retained client-owner relationships, with current defaults and explicit former/archived history. Never invent a local-operator owner Party. Money requires explicit dates and describes selected Properties' whole-property activity, including mixed ownership. It never prorates shares or labels that activity as owner entitlement.

The owner Properties section batches ownership previews and former-period counts for the page's properties. The cards show the matching period and the next scheduled change when available. Opening **Ownership history** reads bounded former periods through the owner's relationships section with `relationshipPropertyId`. The property filter is part of the continuation identity.

The owner Leases, Money, Maintenance, and Conversations tabs request `currentPropertyActivity` with current ownership. This keeps record history for matching properties. Conversations require a link to activity on a matching property, including links through leases and tasks. Former property cards open the property with history in scope.

Cursors bind endpoint, workspace/runtime, filters, captured instant and read marker, with 15-minute lifetime. Changed views require a new first page. Server availability is available/unavailable; stale is a browser's retained older result with original timestamp.

## Information review and search

**Information review** is implemented internally as `coverage`. Use Information review for the feature in the frontend, operator manual and current developer prose, with area titles such as **Maintenance information review** and **Occupancy information review**. Reserve `coverage` for references to actual code, API fields, routes and persisted identifiers, including `/coverage/...`, `/api/operator/coverage/...`, `CoverageResult` and `coverage.review`; these identifiers remain unchanged. Historical designs and acceptance records retain their original terminology. Information review describes recorded information sufficiency and review needs, not insurance/service coverage, continuous monitoring, legal-compliance certification or a guarantee that no property problems exist.

Information review uses source facts for occupancy, Lease, rent, deposit and Maintenance. Return applicability, state, causes, evidence revision, manual review provenance and a typed resolution target. Missing required information precedes needs-review/recorded; unavailable sources never count as complete. Non-applicability requires allowed reasons and cannot bypass required data. Information review acknowledgment does not synchronize rent or verify a repair.

Property and owner directory previews count and cap actionable occupancy, lease, rent, and deposit reviews after classification. Owner previews honor the directory's ownership and property-state filters. Each preview item includes its property and rental unit context. Property and Owner Overview retain the wider Information review section, including maintenance and recorded information.

DASH-001's `SQLiteCoverageAttentionReader` selects portfolio-wide information review through source-owned SQL relations. Exact review and applicability counts precede bounded continuation; shared pure information-review rules preserve manual-review provenance and typed resolution targets. `HomeCompositionService` composes Home and complete live Needs action on one deferred transaction and instant, grouping explicit active follow-ups before SQL counts/limits and retaining terminal-parent Task context. Labels and child/reminder previews are bounded batch projections. `/api/operator/home`, `/api/operator/home/attention` and `/api/operator/home/items` are typed worker-executed reads; composite continuations freeze capture and reject changed filters, source markers, runtime identity or expiry. Bootstrap advertises `operator.home` only with the complete current adapter bundle. The [Slice 11 backend proof](../archive/validation/DASH-001_CONTRACT_EXAMPLES_COMPLETED_2026-10-14.md#slice-11-backend-readiness-and-performance-proof) measures fixed query costs and sub-second local HTTP reads with 1/10/50 properties and 1,000 Tasks/expectations. The browser latency gate passed in Slice 18; current frontend behavior and evidence are described below.

Search is bounded literal metadata matching with typed targets, independent source groups, explicit archived inclusion and full matching counts. Raw source evidence, documents, credentials and recovery payloads are excluded. Hidden destinations do not hide eligible results.

## Incomplete forms and attempts

Registered forms hold incomplete input before a domain draft/command exists, with source identity and schema version. Limits are 64 KiB serialized UTF-8, 100 active records and 30 days since acknowledged save. Credentials, raw file bytes and raw Intake evidence are excluded. Unresolved outcomes count toward capacity and cannot expire/discard automatically.

The recovery directory, its total and active capacity count include only `active` and `outcome_unknown` records. Reconciled submissions retain their server-side receipt/audit evidence but leave the actionable queue and no longer consume draft capacity. Drafts may be discarded directly from the directory. An unknown outcome must be checked first: committed work opens its owning result; an uncommitted transactional request can be durably closed before returning to editing or discarding. External-effect workflows remain protected until their owning outcome is confirmed. Existing pagination, retained-data and backup contracts are unchanged.

Save is acknowledged and revision-safe. Preparing an attempt validates complete fields and computes the source-owned semantic fingerprint; it does not dispatch the business command. Reconcile reads the owning immutable original receipt. Unknown outcomes retain the exact key before any new attempt. Domain drafts stay source-owned; attachment recovery retains metadata/hash and requires matching byte reselection.

## Implementation navigation

Directory, overview, search and information-review services are separate from recovery/preferences. Form registries are under `application/*_forms.py`, with receipt adapters in bootstrap. Use the actual registry instead of historical slice counts. HTTP routers expose `/api/operator` reads, review and recovery actions. [Frontend architecture](../ui/frontend-architecture.md) explains client state and dispatch ownership.

## Browser workflow boundary

Browser consumers implement bounded contextual directories/overviews, independent section continuations, metadata search, source-backed information review and appearance/navigation. Information review is an allowlisted recoverable form with source fingerprint and original receipt; acknowledgment never fills required gaps. Shared recovery composes registered source commands without dispatching generic domain retries. Home aggregation is delivered under DASH-001. See the [workflow guide](../ui/workflows.md) and [browser validation](../ui/validation.md) for implementation and evidence entry points.

Home transport uses separate workspace/runtime/property-bound full and live queries, with the full query also bound to horizon and explicit money dates. Bootstrap's injected `serverTimeUtc` selects the default complete month. URL normalization, abort signals and response identity checks prevent obsolete scope results from being applied; missing readiness suppresses reads. Home presents work, appointments, information review and supporting money/inventory sections through shared disclosure and async components. The Home toolbar Refresh action refetches both reads while keeping the current filters, tab and keyboard focus; delayed feedback, cancellable timeouts, independent retry and persistent new-attention announcements keep unavailable/stale results distinct from zero. [Collection routes](../ui/validation.md#dash-001-slice-14-collections-and-return-navigation) retain the preview capture, exact totals, default 50/max-100 bounds and typed source-return/scroll context. Changed or expired cursors on collection routes require Restart. Scope and horizon changes start a fresh page. A link from an early attention capture keeps the selected Home filters and requests a fresh collection if its capture belongs to a different horizon or property. Inline dashboard pagination can instead request a stale capture result, keep the original rows, and offer a refresh. The initial full dashboard read gets a head start, with independent attention available through a bounded fallback. [Expanded source actions](../ui/validation.md#dash-001-slice-15-source-workflows-and-recovery) expose bounded nested Task/reminder links, all-follow-up paging and source-specific review routes. Owning workflows reload current facts and authorize commands; Home return context survives their forms and recovery. Home never issues a generic lifecycle command.

Live attention refreshes on entry, visible focus/return, source-command invalidation, source-declared transitions and each visible minute, coalescing same-key requests. Stale, pending or failed checks suppress the zero-action assurance. New work is announced before replacement; expanded disclosures can retain the previous collection until the operator chooses the staged result. Source forms and original-result recovery remain in their owning workflows. Each other section retains its own capture time.

Finance contributes deposit-account work to Needs action and Upcoming on the same Home read snapshot. The account is the stable row identity, and the settlement is the navigation target when one is available. Property-local dates determine due-today and overdue placement. The existing grouped Task source keeps linked follow-ups with their active parent, and standalone undated Tasks sort into the Needs review group.

DASH-001 acceptance is recorded in the [completed design](../archive/designs/DASH-001_DESIGN_COMPLETED_2026-10-14.md) and [browser matrix](../ui/validation.md#dash-001-slice-18-integrated-experience-and-latency-gate). Measured live reads passed the local latency gate, so conditional snapshot Slices 19–20 were skipped. No Dashboard cache or scheduled worker is installed. Optional cron remains a post-MVP performance-gated proposal in the historical design; legal/HOA, showings, assistant health and estimated-value extensions retain their own backlog scope.

Search groups retain independent continuations and full counts. Restarting a stale group fetches a fresh first page with the same query/archive filter rather than reusing its original preview. Archived search results are opt-in, visibly labeled, and open retained contextual records. Hidden destinations remain reachable from eligible search/context links. Information review distinguishes missing information, recorded facts, review causes and source-owned non-applicability; a review receipt is not a repair, financial verification or completed source command.

[Home metric/inventory drill-downs](../archive/validation/DASH-001_CONTRACT_EXAMPLES_COMPLETED_2026-10-14.md#slice-16-money-inventory-and-review-drill-downs) retain the counted source scope: money opens Finance contributions with period, archive policy and captured revision; `/home/inventory` pages the active vacant and unknown Spaces through Portfolio's caller-transaction reader. The scheduled view returns the next valid future vacancy per active rental without expanding today's vacancy count. Each row includes effective leasing status at the same capture and links to the exact rental. The `opening` view independently lists active rentals with future effective leasing openings, ordered by property-local opening date and rental ID. Its continuation retains the captured source and selected property. Inventory tokens freeze the preview instant and reject changed sources/runtime. Information review resolution uses current owning context; agenda times show source-local time and zone alongside UTC. No new Home write or durable data is introduced.

### Home work-queue coverage and remaining candidates

The `Needs action`, `Waiting`, and `Upcoming` queues (`SOURCE_REGISTRY` in `home_registry.py`) currently project **9 source kinds**: `task`, `rent`, `late_fee`, `deposit`, `issue`, `report` (owner-reported rent awaiting verification), `concern`, `lease`, and `inspection` (pre-move-in, post-move-out, and comparison work).

[Planned owner accounting](../active/owner-accounting/README.md) adds grouped owner exceptions, fees, payment attention and statement readiness through source-owned reads. The existing report queue never authorizes a payout.

Remaining data that can be added to the queues falls into two groups:

1. **Existing domain data not yet projected to the queues**
   - **Vendor quotes & payable expenses (`vendors`, `finance`):** Pending vendor quotes awaiting operator approval and unpaid vendor bills/expenses with due dates.
   - **Unresolved form/operation recovery (`operator`):** `outcome_unknown` recovery records awaiting reconciliation (currently only in the recovery directory).
   - **Intake & AI review (`intake`, `ai_governance`):** Unprocessed intake sources, uncertain entity matches, and AI drafts awaiting review (scoped under `DASH-003` / `INGEST-002` / `AI-DRAFT-001`).

2. **Planned / deferred backlog sources**
   - **Legal & HOA (`LEGAL-001`, `HOA-001`):** Legal notices, court/filing deadlines, and HOA violations or dues.
   - **Rent notices & notifications (`NOTIFY-001`, `RENT_NOTICES_DESIGN.md`):** Notices awaiting operator approval or failed notice deliveries.
   - **Tenant online payments (`PAY-001`):** Failed, returned, or disputed online rent/fee payments.
   - **Showings & leads (`LEAD-002`):** Scheduled property showings and prospective-tenant follow-ups.
   - **Connected assistant health (`ASST-001`, `ASST-INTAKE-001`, `DASH-003`):** Silent scheduled assistants or failed external pollers when enabled.

## Implementation map

- [Domain values and invariants](../../application/apps/server/app/modules/operator/domain).
- [Use cases and application ports](../../application/apps/server/app/modules/operator/application).
- [HTTP contracts](../../application/apps/server/app/modules/operator/api).
- [Persistence and source adapters](../../application/apps/server/app/modules/operator/infrastructure).

Persistence identities below are read from the current models. Column definitions, checks and indexes live in the linked models and the [current baseline](../../application/database/sqlite-migrations/versions/0001_initial_schema.py); update them together.

| Tables | Model definitions |
| --- | --- |
| `operator_preferences`, `operator_recovery_records`, `operator_operations`, `operator_coverage_reviews` | [sqlalchemy_models.py](../../application/apps/server/app/modules/operator/infrastructure/sqlalchemy_models.py) |

## Validation

OPS-001 acceptance completed October 13, 2026: **519 focused backend tests, 20 packaged browser cases and 12 shared component/recovery cases passed**. The [completed acceptance matrix](../archive/designs/OPS-001_DESIGN_COMPLETED_2026-10-13.md) records composition, search, information review, preferences and recovery, audit/retained-data, encrypted portability and quality-check limits. DASH-001 Home acceptance completed October 14, 2026; its evidence is linked above. The following executable specifications remain regression entry points.

- [test_ai_recovery.py](../../application/apps/server/app/modules/operator/tests/test_ai_recovery.py).
- [test_command_recovery.py](../../application/apps/server/app/modules/operator/tests/test_command_recovery.py).
- [test_concern_recovery.py](../../application/apps/server/app/modules/operator/tests/test_concern_recovery.py).
- [test_context_sources.py](../../application/apps/server/app/modules/operator/tests/test_context_sources.py).
- [test_coverage.py](../../application/apps/server/app/modules/operator/tests/test_coverage.py).
- [test_coverage_integration.py](../../application/apps/server/app/modules/operator/tests/test_coverage_integration.py).
- [test_coverage_attention.py](../../application/apps/server/app/modules/operator/tests/test_coverage_attention.py).
- [test_home_composition.py](../../application/apps/server/app/modules/operator/tests/test_home_composition.py).
- [test_home_api.py](../../application/apps/server/app/modules/operator/tests/test_home_api.py).
- [test_home_performance.py](../../application/apps/server/app/modules/operator/tests/test_home_performance.py).
- [test_directories.py](../../application/apps/server/app/modules/operator/tests/test_directories.py).
- [test_endpoint_contracts.py](../../application/apps/server/app/modules/operator/tests/test_endpoint_contracts.py).
- [test_file_recovery.py](../../application/apps/server/app/modules/operator/tests/test_file_recovery.py).
- [test_finance_command_forms.py](../../application/apps/server/app/modules/operator/tests/test_finance_command_forms.py).
- [test_financial_batches.py](../../application/apps/server/app/modules/operator/tests/test_financial_batches.py).
- [test_identity_recovery.py](../../application/apps/server/app/modules/operator/tests/test_identity_recovery.py).
- [test_inspection_recovery.py](../../application/apps/server/app/modules/operator/tests/test_inspection_recovery.py).
- [test_intake_recovery.py](../../application/apps/server/app/modules/operator/tests/test_intake_recovery.py).
- [test_inventory_recovery.py](../../application/apps/server/app/modules/operator/tests/test_inventory_recovery.py).
- [test_operator.py](../../application/apps/server/app/modules/operator/tests/test_operator.py).
- [test_overviews.py](../../application/apps/server/app/modules/operator/tests/test_overviews.py).
- [test_provider_recovery.py](../../application/apps/server/app/modules/operator/tests/test_provider_recovery.py).
- [test_recovery_composition.py](../../application/apps/server/app/modules/operator/tests/test_recovery_composition.py).
- [test_search.py](../../application/apps/server/app/modules/operator/tests/test_search.py).
- [test_synchronization_recovery.py](../../application/apps/server/app/modules/operator/tests/test_synchronization_recovery.py).

Use the [shared validation matrix](../platform/persistence.md#validation-matrix) when changing this boundary. Core browser acceptance is recorded in [browser validation](../ui/validation.md); later capability acceptance remains in [active work](../active/README.md).

## Closing unsuccessful submissions

`POST /api/operator/recovery/{id}/return` checks the owning immutable receipt on the writer transaction. It refuses completed requests and external-effect workflows. Otherwise it records a portable, immutable `command_attempt_fences` entry and an audited `recovery_returned` transition, clears the old attempt from the active form, and preserves its business input. Retrying that transition uses the same operation key. The old request/key remains blocked in its owning receipt-table namespace, including changed-payload retries and delayed requests.

Runtime-owned `epm_closed_*` SQLite triggers enforce this check inside receipt INSERT statements, so earlier business writes roll back atomically without additional SELECT round trips. Owning modules continue validating their own immutability triggers; product validation independently checks the exact runtime guard inventory and closure history in both directions. Closure records, guards and correlated history are included in schema validation and encrypted backup/restore. Schema changes follow the current greenfield scope in the [project lifecycle guide](../PROJECT_LIFECYCLE.md).

Preparation invokes registered source preflight checks before persisting an uncertain attempt. Property create/address changes resolve the address time zone at this gate, accepting an explicit validated IANA override. Final domain validation remains authoritative. The shared browser controller returns definitive transactional rejections to editing through the durable closure operation, while network/server failures retain the original immutable attempt for checking or same-key replay.
