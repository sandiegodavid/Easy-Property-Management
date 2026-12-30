# DATA-004 — Workspace CSV export

[Portfolio onboarding](onboarding/README.md) has separate temporary sources and an outcome report. The [CSV contract](DATA-004_CSV_CONTRACT.md) limits coverage to committed in-scope business records.

**Implementation approved through B4 • manual client qualification pending before rollout • format 1.0** — [Evidence and remaining checks](DATA-004_CHECKPOINT.md#b4--release-b-qualification)

[Backlog 34](../FEATURE_BACKLOG.md#mvp--core-operator-workflows) · [CSV contract](DATA-004_CSV_CONTRACT.md) · [Checkpoint](DATA-004_CHECKPOINT.md) · [Architecture](../ARCHITECTURE.md) · [Roles](SEC-002_DESIGN.md) · [Hosted recovery](../hosting/design/mvp/recovery.md) · [Subscription lifecycle](../hosting/design/mvp/workspace-subscriptions.md)

A Primary can take a spreadsheet-readable copy of selected business records away from Stedana, understand how they relate and tell exactly what succeeded. Typical uses are checking a portfolio, preparing a handoff to an accountant and moving data to another system. One request produces one ZIP from one consistent snapshot. Every delivered CSV is complete for its declared selection. If Money fails, the Primary can still download the other successful selections.

[Scope](#1-product-contract) · [Operator journey](#2-operator-journey) · [Authority](#3-authority-and-lifecycle) · [Service](#4-service-and-snapshot) · [API](#5-api-and-state) · [Resource limits](#6-capacity-and-cleanup) · [Audit](#7-audit-and-support) · [Delivery](#8-delivery-order) · [Verification](#9-release-evidence)

## 1. Product contract

| Decision | Consequence |
| --- | --- |
| Current recorded state only | Include retained archived records, completed work, valid transactions from prior periods and recorded future commitments. Exclude replaced values, change history and audit trails. A current snapshot is broader than an active-only directory. |
| One package with related tables | Select everything available, a category or individual types. Use stable business keys and readable labels. Money always has one consolidated file. No property, owner, date, row or column filters in v1. |
| Two independently qualified milestones | A delivers Portfolio, People, Leases and Money end to end. B adds Maintenance, Inspections, Tasks, Communications, owner concerns, information reviews and document metadata. A must visibly say “Core records” and list outstanding coverage. Close DATA-004 only after B. |
| Included on every hosted plan | Pilot 0, trial and paid workspaces use the same export. No upgrade, unit-count or evidence allowance gate. Access still depends on current custody and runtime safety. Local is for development, tests and demonstrations. |
| Recovery remains separate | The encrypted portable workspace package and verified recovery points preserve recoverability. CSV omits evidence bytes, history and system state. It cannot satisfy a recovery, deletion or subscription exit proof requiring a full export. |
| Human-initiated portability | No scheduled delivery, external links, email attachments, Google Sheets integration, AI selection, bulk file download, import wizard, accountant login, report builder or bank/tax/accounting import guarantee. |

The [CSV contract](DATA-004_CSV_CONTRACT.md) governs row inclusion, joins, privacy, column order, financial reconciliation and package copy. Each source module owns its business meaning. Every new operator-owned business record needs an explicit inclusion or exclusion decision, lifecycle and privacy review, relationship rules and compatibility fixtures before release. New database columns never appear automatically.

## 2. Operator journey

**Settings → Data & Backup → Export CSV** opens `/settings/data/export`. Keep “Export CSV” beside the encrypted backup option with a short distinction between spreadsheet analysis and restoring the workspace. Keep Unfinished forms and recovery workflows separate. No Home task, unsolicited download or notification email.

1. **Choose records.** Default to all available categories with four sensitive options off. Use independent disclosure controls and tri-state selection boxes. Show one line per type, plain-language descriptions, included relationships and optional background counts. A failed estimate says “Count unavailable” and leaves the choice usable. Disable Prepare when nothing is selected. Let the Primary reuse their own selection from the last 30 days after checking current availability. Always clear sensitive options on reuse.
2. **Review.** Group chosen records, automatically required rows and omissions separately. Explain scope, the snapshot disclaimer, financial limits, the unencrypted download and the risk of sharing contact details. Counts are estimates until generation. Show only applicable sensitive options and require a separate acknowledgement if any are on. Changing scope or options invalidates verification. Preserve in-page choices on errors and across a verification redirect using a short-lived session-bound selection reference. Never persist a general unfinished form.
3. **Verify and prepare.** Verify the Primary for this exact request. Admit the job asynchronously. Show Queued, Preparing records, Checking files and Ready, with the current category and counts as available. Avoid invented percentages. Cancel while pending, show Canceling until confirmed. Closing a tab or leaving Settings is safe. On return discover the current job and resolve an uncertain submission by request key before allowing a retry. Provide a quiet, accessible shell status link for the initiating Primary.
4. **Inspect and download.** Show snapshot time with zone, final counts, included options, warnings, successful/failed/skipped files, package size, exact expiry, deletion and any reconciled Money summary. Require an explicit click. Show “Download started” and explain where the browser saves files. Never infer a successful disk save from an HTTP response. Allow another authorized download until expiry.
5. **Recover.** A partial result has a persistent warning and **Download partial export**, **Retry failed categories** and **Export everything again**. A retry selects the failed and blocked types with required dependencies, resets optional disclosures and creates a newly verified snapshot. Never merge runs. For comparable figures across all categories, regenerate the whole selection. A failed, expired, interrupted or deleted export offers a new request. Confirm deletion of just the server copy.
6. **Recent exports.** Show the last ten operations initiated by this member, newest first, including status, dates, selection summary, counts, availability and safe support reference. No old download through history after expiry. Keep totals and other content out of history. A new Primary cannot inherit someone else's archive.

**Partial example**

“Your export is incomplete. Properties and Leases are ready. Financial activity could not be verified and is missing. No financial totals are available. Retry Money for a new snapshot or export all selected records again.”

Use the same warning in the ZIP. Treat zero records as success with headers. If only Money was requested and fails, there is no download. If an automatic dependency alone succeeds, there is still no download.

**Interaction acceptance.** Support keyboard selection and expansion, visible focus, accessible names and mixed states, live announcements for meaningful transitions, error focus and return focus after dialogs. Use text alongside color and icons. Check light and dark modes, 320 px width, long translated labels, zoom, reduced motion and touch targets. Keep primary actions reachable when the table collapses to a list. Browser back, refresh, offline recovery and multiple tabs must preserve server truth.

## 3. Authority and lifecycle

| Actor or state | Effective access |
| --- | --- |
| Current hosted Primary | New `workspace.export.csv` capability. Check authority for every API call and again at worker start, publication and transfer. Distinct from `workspace.export.full`. |
| Workspace Administrator | Explain in Settings that only the Primary can export. No estimates, history, files or operation detail. |
| Editor, Reader, tenant, client-owner, assistant | Hide controls and deny server access. Neither ordinary record reads nor a propose grant imply export. |
| Platform Admin | Restricted operational controls only, scoped to an incident and audited. No impersonation, generation or download. |
| Standalone dev/test/demo | Reuse the same registry, worker, limits, local audit and UI through the explicitly standalone owner runtime with local confirmation. Never mount a fallback on a hosted destination or accept a caller-selected mode. |
| Commercial expiry | Days 1–30 allow self-service read/export under the hosted policy. Days 31–90 require SUB-006's verified, time-limited export-only reactivation for the Primary. Cap download access at the reactivation deadline even when the artifact has time left. After day 90 follow retention and holds. CSV never reopens access or triggers workspace deletion. |
| Validated read-only mode | Permit when business reads and protected operational writes are safe. Deny the whole request on Tier 1 failure, uncertain authority, unavailable audit, destructive maintenance, restore, erasure or a suspended runtime. Under [Tier 2](../platform/persistence.md), withhold datasets requiring a `read_blocked` module, then skip their required dependents. Do not open blocked readers even for previews or optional labels. For example, blocked Finance must never suppress independent Properties. Warn on validated read-only sources. |

**Hosted verification.** Require fresh step-up for each new generation, even with a recent login. Bind a one-use challenge to workspace generation, Primary member, session, security revision, purpose, request key, normalized selection, sensitive acknowledgements and format. Five-minute maximum validity. Use qualified Google reauthentication and applicable MFA policy. A stale login or email link alone is insufficient. Gate email-only support on an independent qualified verification method. No fallback to a weaker factor.

Consume the challenge and persist a bounded admission receipt atomically in `access.sqlite`. The export service records admission idempotently in its own store. On lost responses authenticate and look up the existing operation first. If only a receipt exists, resume the identical admission while still valid after rechecking authority. Require fresh verification for an expired unadmitted receipt. A reused key with changed inputs is a conflict. Never promise a cross-database transaction.

Download checks the initiating member, session and artifact every time. A narrow grant from successful verification may cover that same operation and session for at most five minutes from verification. Otherwise step up again for download, including on a different device. Never reuse the generation challenge. Ordinary sign-out or session expiry terminates that session's access and transfers. A validly admitted job can finish for the still-authorized Primary. Sign-out everywhere, authority loss, Primary transfer, workspace replacement, access lock or restore revoke grants, stop jobs and streams and invalidate affected artifacts. Fence publication and new readers first, then drain and remove files before replacement. Reject stale callbacks from older generations. A normal edit to a property does not invalidate a snapshot.

## 4. Service and snapshot

Add an `exports` module under `application/apps/server/app/modules/`. The domain owns selections, dependency rules and results. Application services orchestrate source-owned readers, the snapshot, validation and publication. Infrastructure owns the SQLite stores, private spool, admission and ZIP writer. The API adapts the trusted destination identity and standalone owner context. Follow [module boundaries](../ARCHITECTURE.md) and keep serializers independent of HTTP and UI.

```mermaid
flowchart LR
  UI[Settings] --> Auth[Destination authorization and step-up]
  Auth --> Control[Export admission and audit]
  Control --> Worker[Supervised workspace worker]
  Worker --> Read[One pinned business read transaction]
  Read --> Modules[Module-owned projections]
  Modules --> Stage[Private encrypted staging]
  Stage --> Verify[Validate files and reconcile Money]
  Verify --> Publish[Seal ZIP and publish result]
  Publish --> Control
  UI --> Download[Authorized download]
  Download --> Control
  Download --> Publish
```

**Registry.** A release-owned descriptor per dataset defines stable key, category, milestone, label, row key/order, format, fields and sensitivity, selection prerequisites, expected references, module reader and validators. Reject cycles, missing readers, duplicate filenames, undeclared columns and ambiguous dependencies at build time. The preview and worker use the same expansion rules. Freeze the normalized plan and contract version for admission. Never substitute a new plan after deployment.

**Selection example.** Choosing Leases and Money adds the referenced Spaces and Properties for those leases. It does not select every Party, private note or contact. If Finance cannot be read, keep the Leases file and the related Space and Property rows. If only Money was chosen, show the failure with no package. A blocked dataset may be retried after its source becomes readable.

**Run once per request.**

1. Reserve host capacity, acquire the workspace generation lease and record the start. Use one supervised worker off the event loop per workspace. Durable state permits restart detection without an external broker or an in-request ZIP build.
2. Open one query-only deferred transaction against the live business database. Follow the `SQLiteHomeUnitOfWork` and `sqlite_deadline` patterns. Pin with the first read, capture one UTC as-of instant and derive local calendar days from recorded zones. Bind workspace identity and generation. Use portable member profiles from this snapshot. Never join live identity tables or open independent connections to enrich rows.
3. Run module application readers on that same connection. Use indexed stable keyset order with a unique tie-breaker. Start with 500 ordinary rows, 1,000 links or 100 narrative rows per batch, bounded to 2 MiB decoded per batch. Stream relationships, validation indexes and totals. No per-row calls, HTTP aggregation, dashboard caches, full in-memory tables or live evidence probes. Bound high fan-out joins separately. Qualify query plans on representative large data.
4. Stage rows privately. Check source cardinality, keys, references, type conversions and independent Finance totals inside the transaction. Release the read before compression. No business writes, read upgrades, persisted counters, repairs or audit writes to the source transaction.
5. Discard failed datasets completely and resolve dependent results. Discard dependency rows that no successful selection needs. Verify the final file inventory, headers, counts, spreadsheet safety, sizes and readable ZIP integrity. Recheck authority, expiry budget, workspace generation and cancellation. Seal privately, then publish the artifact pointer, result and mandatory audit together in the operational store. Only published artifacts can be served. Sweep orphan files if publication rolls back.

| Condition | Outcome |
| --- | --- |
| Selected dataset valid with zero rows | Header-only file, count 0. |
| Optional display enrichment unavailable | Preserve the stable reference if safe, leave the label blank and report a warning. A required fact cannot use this exception. |
| Isolated reader, consistency, required reference or conversion error | Remove the entire affected file, skip selections requiring it, name the reason and keep independent successful selections. For Money remove all financial rows and totals. |
| Lost snapshot, interrupted transaction, global deadline, failed authorization, unsafe isolation, failed audit, disk exhaustion or package validation failure | Withhold the entire archive. Clean up, record the terminal state and give actionable guidance. Never continue on a new snapshot. |
| No successful explicitly selected dataset | Failed. No ZIP of helper tables or diagnostics alone. |
| Both successful and missing requested data | Partial. Explain every omission, including dependency failures. User-excluded fields and unrequested types alone never imply partial. |

Only retry transient busy or staging-open errors before pinning, at most twice with bounded jitter inside the same deadline. Safe status reads may retry with jitter. No automatic rerun after pinning or silent replacement of a user's snapshot.

## 5. API and state

Mount hosted routes at `/api/hosted/exports` under the destination runtime. Use existing origin, CSRF, identity, request-size, structured error and no-store controls. Use generated web contracts. Resolve workspace, member, permission, budget and paths exclusively on the server. Opaque IDs are identifiers only. Do not accept SQL, arbitrary fields, file paths, destination URLs or client-supplied authority.

| Method and suffix | Contract |
| --- | --- |
| GET `/catalog` | Available version, categories, selectable types, prerequisites, applicable disclosures and limits. |
| POST `/preview` | Normalize version, dataset keys and options. Return additions, exclusions, estimates with timestamp or unavailable, warnings and verification binding. No archive or business mutation. |
| POST collection | Random request key scoped to workspace generation and member, bound selection and acknowledgements, fresh proof or matching admission receipt. Return 202 with operation ID and status link on admission. Matching retries return the same operation and current state without a new slot or challenge. |
| GET `/by-key/{key}` | Recover an uncertain admission within the same workspace and initiating identity. Use a random opaque request key. Suppress raw keys in access logs. |
| GET collection and GET `/{id}` | Recent ten and individual status. Include stage, safe reason codes, dataset results, as-of time and availability. Expose protected totals only on an available result to its authorized requester. |
| POST `/{id}/cancel` | Idempotent pending cancellation. Serialize with publication. If already published, return the actual result and offer deletion. |
| POST `/{id}/download` | Fresh download authorization. Stream a bounded attachment over TLS with fixed generated filename, ZIP media type, no sniffing and no caching. No public object URL, prefetch, automatic resume or reusable link. |
| DELETE `/{id}/artifact` | Immediately deny new downloads, stop active delivery on explicit invalidation and remove the server copy. Retrying deletion is safe. Keep sanitized history. |

Use 401 for expired sessions, 403 for denied capability or verification required, 404 for unknown or foreign operations, 409 for changed requests, stale previews, active operation or occupied archive slots, 410 for unavailable past artifacts, 413 for oversized request bodies, 422 for invalid selections, 429 with retry guidance for throttling and 503 for unavailable infrastructure. An admitted job hitting an output limit reports a terminal result through status. Never convert a mid-stream failure into an apparently valid second response.

**Proposed operational storage.** Keep a protected `exports.sqlite` outside the business backup and evidence stores. The following are logical contracts for implementation. No executable schema is introduced here. Preserve the key fingerprint through the 12-month operation retention window. On late replay return the retained outcome even after content expiry. An expired proof cannot create a replacement job. Never reconstruct an archive from old inputs.

| Record | Required invariants |
| --- | --- |
| `export_operations` | Opaque operation ID, workspace and generation, initiating member, authority revision, unique scoped request-key fingerprint, selection digest, accepted version, lifecycle, stage, timestamps, heartbeat, reservation, safe reason, result counts, byte size, artifact handle and expiry. One active generation per workspace. |
| `export_datasets` | Unique operation and key, direct/required scope, disclosure flags, state, nullable row count, safe warnings and dependency reason. No cells or totals. |
| `export_events` | Append-only attributed transitions and security outcomes, stable correlation, sequence, timestamps, sanitized reason and resource measurements. Preserve after file deletion. |
| Transient protected result | Encrypted artifact and short-lived display summary under the same authorization, deletion and expiry controls. Never store financial totals in retained operation metadata. |

Job states are `queued → generating → validating → complete | partial`. Pending states can enter `canceling → canceled`, `failed` or `interrupted`. An atomic terminal transition wins the race. Artifact lifecycle is independent, `none → available → expired | deleted | invalidated | unavailable`. A missing file never becomes a new job or a successful download. On startup reconcile leases and files, interrupt abandoned work, invalidate mismatched generations and revalidate any surviving result before serving. Preserve history if the spool is lost. Recovery never resurrects an archive, admission receipt or live grant.

## 6. Capacity and cleanup

These are initial release limits and qualification targets. Measure before raising them.

| Boundary | Policy |
| --- | --- |
| Workspace | One pending or running generation, two available archives, two simultaneous downloads. Offer deletion or waiting when full. Never silently evict an unexpired result. |
| Rate | Five completed generations per rolling hour and 20 per rolling day per workspace, including partial results. Account for the in-flight slot. Replays and server failures do not consume success quota. Separately throttle attempts, verification, preview and transfer abuse. |
| Package | 512 MiB uncompressed total, 128 MiB ZIP, 1,000,000 rows including header per CSV. Enforce actual bytes while writing. Reject a file exceeding its row bound explicitly. Fail overall on package limits. Suggest smaller selections. No truncation or invisible splitting. |
| Host | Initially two concurrent generations across the host, configurable after measurement. Use a private 2 GiB export spool budget shared across workspaces, separate from reserved upload and recovery scratch. Reserve peak staging, validation, final and encryption overhead before work. Include old files and pending cleanup. |
| Control | Count export control data, indexes, WAL and receipts against the shared 64 MiB protected control budget. Qualify retention and headroom before rollout. If insufficient, stop admission and requalify capacity. Never discard required audit to free space. |
| Responsiveness | Target p95 admission within 500 ms excluding verification and status within 300 ms. Target p95 generation within 5, 15 and 30 seconds at 10, 50 and 100 units respectively with defined representative record volumes. Incremental worker memory target 64 MiB. |
| Runtime | 120 s generation deadline including a 60 s maximum pinned read. Observe at 5, 15 and 30 s. Monitor WAL growth, free disk and ordinary command latency. Interrupt before protected headroom is exhausted. |
| Lifetime | 15 minutes from publication, absolute and never extended by reads. An already admitted transfer may finish within five minutes from stream start across natural expiry. Revocation or deliberate deletion overrides this grace. |

Use host-coordinated crash-released locks for active slots and a durable, reconciled reservation per operation for retained bytes. Process exit alone cannot free disk. Reduce peak reservation to actual retained size after staging cleanup. Release the remainder only after the last reader and verified removal. Isolate per-workspace private encrypted staging, including temporary indexes, using opaque names and no shared public mounts. Keep export artifacts out of R2, backup sets, usage billing, browser persistent stores and logs.

Check expiry on every access. Sweep at startup and roughly once a minute with jitter. Host maintenance must also reclaim orphaned files from suspended or removed runtimes. Retry failed cleanup with bounded backoff and jitter, retain reservations, expose an alert and block unsafe admission. A cleanup delay never grants access.

## 7. Audit and support

Record verification successes, failures and denials, admission, start, completion or partial outcome, interruption, cancellation, download authorization, stream completion or abort, deletion, expiry, invalidation and administrative intervention. Require a durable attributed event before admission, publication and download. If recording fails, refuse the action and surface an operational alert. Reconcile interrupted stream events as unknown delivery. Bytes sent never prove a file was saved. Keep audit available while ordinary business writes are disabled.

Keep detailed results metadata, reusable selection and sanitized diagnostics for 30 days. Compact to minimal operation identity, key fingerprint, actor, times, outcome and security evidence for 12 months, subject to holds and approved erasure policy. Never retain raw proofs, grants, messages, contact fields, filenames, monetary totals, ZIP contents or provider locators in telemetry. Limit reusable options to non-sensitive selections. Expiry and deletion remove content independently of audit retention.

Admin sees scoped operation status, timings, capacity, cleanup backlog, denial spikes and safe codes. Require a reason and audit for cancel, invalidate, cleanup retry or temporary export suspension. Show unusual activity and repeated failures in-app to the authorized Primary and operational staff with appropriate redaction. Defer outbound alerts. Diagnose by operation reference without opening the archive.

**Operational handoff.** At release document how to stop new admissions, find an operation by support reference, inspect the reason and reservation, revoke delivery, drain the worker, retry cleanup and confirm released capacity. Verify independent recovery is still available before closing an incident. Never ask the operator to attach the ZIP to a support request.

## 8. Delivery order

One backlog item with two release gates. Each slice includes its own fixtures, failure behavior, UI where applicable, documentation and checkpoint. Track slice status and review verdicts in the [DATA-004 checkpoint](DATA-004_CHECKPOINT.md). Estimates assume a focused three-hour session for one engineer, existing hosted auth, storage and Finance services, and access to spreadsheet clients. No live rollout, identity-provider qualification delays or unrelated platform remediation is included.

| Slice | Deliverable and acceptance | Sessions |
| --- | --- | --- |
| A1 | Registry, selection graph, frozen v1 contract, exclusions, privacy fixtures and module ownership. | 3–5 |
| A2 | Operational store, state transitions, audit, retention, lifecycle fences and startup reconciliation. Document schema ownership when implemented. | 4–6 |
| A3 | Role, verification and admission receipt integration, standalone isolation, status and download authorization. Prove cross-store retries. | 4–6 |
| A4 | Worker, snapshot and deadline ports, host reservations, cancellation, shutdown and query budgets. | 4–6 |
| A5 | Streaming serializer, field policies, malicious cell fixtures and independent parser round trips. | 3–5 |
| A6 | Encrypted staging, validation, README and inventory, atomic publication, authorized delivery and cleanup. | 5–8 |
| A7 | Portfolio, ownership, occupancy and availability projections. Verify timeline boundaries and archived stock. | 2–3 |
| A8 | Parties, contacts, owners, tenants, providers and referenced members. Prove minimal dependencies and privacy switches. | 3–5 |
| A9 | Leases, participants, terms, charges, renewal and termination. Verify current and scheduled obligations. | 3–5 |
| A10 | Consolidated Money, independent totals, financial failure isolation and cross-module fixtures. | 5–8 |
| A11 | Settings selection, preview, acknowledgements, fresh verification, permission states and generated API integration. | 3–5 |
| A12 | Progress, cancel, navigation, retry, results, recent exports, download, expiry and deletion. | 3–5 |
| A13 | Admin incident controls, capacity alerts, revocation, backup exclusions, expiry policy and support instructions. | 3–5 |
| A14 | **Release A** after core validation matrix, spreadsheet, performance, manual and browser evidence. Show limited coverage. | 3–5 |
| B1 | Maintenance, costs, quotes, assignments, appointments, journal and expense links with Settings coverage. | 2–4 |
| B2 | Inspections, tasks, reminders, communications, concerns and information reviews with selection and privacy UI. | 4–6 |
| B3 | Logical document metadata and safe links, cross-module attribution and reference closure. Prove no evidence reads. | 2–3 |
| B4 | **Release B** after full mixed-scope qualification, regression of A, operator manual, support and coverage updates. | 1–2 |

A totals **48–77 sessions**. B adds **9–15**. Budget **57–92 sessions, 171–276 focused hours** overall. Re-estimate after A4 and A10. A production-grade bulk disclosure feature is substantially more work than serializing directory pages.

**Dependencies.** Use AUDIT-001 attribution, LOCAL-002 recovery separation, UI-001 Settings, the applicable HOSTED-001 identity/runtime controls, STORAGE-001 spool and file boundaries, SUB-001 through SUB-003 policy context and SEC-002 role enforcement. Require qualified verification before enabling each hosted sign-in method. SUB-006 owns eventual restricted reactivation. The initial active-workspace feature need not wait for SUB-006 or SUB-011.

| Gate | Required source readiness |
| --- | --- |
| A, directories and leases | PORT-001–003, TEN-001, VEND-001–002, VEND-CAT-001, LEASE-001 and the SEC-002 portable member profile. |
| A, Money | FIN-001–003, FIN-006–009, FIN-011, FIN-013 and OWNER-003. Require same-snapshot Finance controls, including adjustment, settlement, reversal and transfer behavior. |
| B, operational records | MAINT-001–004, INSP-001, TASK-001–002, COM-001, OWNER-004, OPS-001 and FILE-001. |

Validate projections against the [business dictionary](../database/operator-business.md). No dependency on import, a new report surface, AI, billing automation or a customer offline reader.

**Later.** DATA-005 owns detailed financial schedules, components, allocations, policy calculations, settlement workings and correction lineage with its own review and UI. Keep the default Money file stable. Evaluate accounting-specific integrations separately. A later offline reader may reuse these projections against a verified read-only source.

## 9. Release evidence

| Area | Required proof at each applicable gate |
| --- | --- |
| Happy paths | Empty, one type, all available, custom, related rows only, same Party in several roles, archived and scheduled records. Reconcile source counts, deterministic ordering and headers with independent readers. |
| Invalid combinations | Unknown, duplicate, unavailable and empty selections, inapplicable disclosures, changed preview, stale format, forged paths or workspace and invalid references. No unauthorized expansion. |
| Privacy | Inspect raw ZIP entries, parsed cells, error responses, logs, result history and browser storage for seeded restricted values. Exercise all sensitive combinations, draft/body intersection, blocked joins and safe filenames. |
| Money | Use the [financial controls](DATA-004_CSV_CONTRACT.md#5-financial-controls). Prove zero versus unavailable, partial with nonfinancial records, Money-only failure and fresh retry. |
| Retry and rollback | Lost response before and after receipt, after admission and at publish. Duplicate tabs, changed key payload, expired step-up, cancellation races, failed audit and failed final commit. One admitted job and no uncommitted downloads. |
| Persistence | Validate store constraints, terminal immutability, retention, holds, expiry, counter reset boundaries, compatibility, orphan reconciliation, missing artifact and cleanup retry. No export-specific business schema writes. |
| Identity and recovery | All roles, forged cross-workspace requests, new session, revocation during generation and stream, Primary transfer, restore, suspension, read-only, blocked reads, expiry windows and standalone isolation. Restore no export files, grants or live operations. |
| Concurrency and performance | Edit a lease and receive payment mid-export. Assert one snapshot including labels and totals. Measure 10/50/100-unit fixtures, large contacts and journals, query counts by batch, WAL pressure, writer latency, busy timeouts, two generators, full spool and each size boundary. |
| Package and clients | Independent ZIP and CSV parsing, Unicode, embedded newlines, quotes, formula triggers, long cells, exact money, leading zeros, DST, exclusive ends, partial inventory and corrupt output. Qualify Excel Windows/Mac and Google Sheets with synthetic data. |
| End to end | Desktop and mobile, keyboard and screen reader, both themes, counts unavailable, sensitive reset, navigation, cancellation, partial result, interrupted download, expiry, support actions and cleanup. Rehearse runbook and update the operator manual at release. |

Release only with recorded gate evidence, no hidden omissions and no unresolved isolation, audit, financial reconciliation or recoverability defect. Disable admission independently of cleanup and existing recovery services on rollback.

