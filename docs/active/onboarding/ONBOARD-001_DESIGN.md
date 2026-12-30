# ONBOARD-001 · Assisted and self-service portfolio setup

**Accepted MVP design · planned.** [Journey and release gates](README.md) · [Backlog](../../FEATURE_BACKLOG.md) · [SEC-002](../SEC-002_DESIGN.md) · [Subscriptions](../../hosting/design/mvp/workspace-subscriptions.md) · [Portfolio](../../modules/portfolio.md) · [Parties](../../modules/parties.md) · [Recovery](../../hosting/design/mvp/recovery.md) · [Frontend](../../ui/frontend-architecture.md)

The first useful release is a person helping a customer enter real properties. The second lets the Primary paste a list and approve a batch. Both use existing Portfolio and Party operations. Spreadsheet preparation comes after safe execution works.

## 1. Request assistance and grant access

**Request assistance** shares a request identifier, workspace routing reference, stage and timestamps with the service team. Arrange a slot manually. No invitation, seat reservation or data access until the Primary acts. Show requested, scheduled, invitation pending, active and ended states separately. Allow the customer to start preparation first. Platform Admin may see the request stage, invite state, expiration and time awaiting a reply. Use existing operator detail and request status surfaces. No source data or business record links.

A pending invite already reserves an identity under SEC-002 D2. Schedule customers sequentially for a single specialist. Cancel stale reservations. Offer self-service or a different individually verified specialist on conflict without identifying the other workspace. Never use aliases for concurrent access. If routing is down, deny admission and preserve the request.

In **Settings → Team** and setup, preselect the verified specialist and restricted Editor membership. Explain that they can see business information including existing attachments, tenants and financial history, and can make immediate manual changes. Highlight this again on established portfolios and offer a guided call without access. Show expiration, removal, download limits and the difference between manual writes and Primary-approved batches. Record explicit consent.

| Authority | Rules |
|---|---|
| Primary | Invite, extend, approve specific source downloads, authorize imports, complete or discard setup, remove specialist. Require fresh hosted authentication for authorization and sensitive grants. |
| Temporary specialist | Prepare assigned project, correct candidates, submit questions and review, manually create properties, owners and units, record occupancy, prepare tenant and lease drafts and upload expressly authorized evidence. May leave. |
| Administrator | Can remove the specialist via ordinary Team controls. Cannot grant temporary access, extend it, approve imports or view temporary sources by role alone. |
| Other workspace members | Ordinary business permissions remain. No onboarding staging access by ordinary role. |
| Platform Admin | Existing routing and safe operational metadata only. May suspend specialist eligibility. No customer content, impersonation, direct workspace entry or power to grant assistance. Defer a staffing dashboard. |

Use the current Editor capability registry intersected with an explicit onboarding allowlist. Enforce on ordinary routes, commands, alternate transports and commit guards. Permit only reads normally available to an Editor plus scoped preparation reads. Deny all other writes including execution or termination of leases, financial actions, AI approvals, archiving, official-ID entry, membership changes, custody/recovery eligibility and role conversion. Only an approved suite addition may extend an existing office. No direct updates to existing business fields through import. Ordinary manual creates remain immediately effective. Show this before saving. Specialist-created drafts intended for handoff must be project-scoped proposals rather than another user's private form.

### Identity, limits and revocation

- A deployment-managed registry binds individually verified Stedana identities to exact emails and verified issuer/subject, with MFA. A dedicated address such as `onboarding@stedana.com` belongs to one person. Block ordinary invitations, aliases at claim, promotion, transfer nomination/acceptance and recovery paths for reserved identities. Registry activation must check for conflicting existing memberships. Suspension disables access across affected workspaces. Enforce a current eligibility decision on each request and commit, fail closed when unavailable and reconcile session removal. Never authorize by email suffix.
- Extend authoritative `access.sqlite` invitation and membership records with purpose, registry identity, inviter, acceptance, expiry and revocation reason. Keep ordinary memberships unchanged. Invitation lasts seven days. Access lasts seven days from acceptance, with Primary-only seven-day extensions capped at 30 continuous days. Warn 24 hours before expiry. Then require a fresh invitation and member ID. Clock comparisons use server UTC.
- Pilot policy moves from one to two regular members at hosted qualification. Apply through SUB-001–003 catalog, provisioning, assigned policy and workspace snapshot. Check active plus unexpired pending seats transactionally without double-counting the claiming invite. No hidden seats. If full, offer guided self-service. Unit entitlements remain independent.
- At expiry, removal, self-leave, completion, custody change or restore, deny immediately at login, each request and commit. Revoke sessions via SEC-002 generation, stop source delivery, close grants and synchronize seat and routing release with retry. Fence custody and restore before reopening. Invalidate pending onboarding invites on completion, transfer and restore. Never resurrect membership from business data. Reinvitation creates a new member ID and explicit project assignment. Signing out or a browser refresh never extends the grant.
- On specialist loss preserve work for the Primary. Already authorized operations run under Primary authority. A disabled or replaced Primary, expired subscription write rights, maintenance fence, changed workspace epoch or invalid approval stops further commits. Require current Primary review before resuming across an authority change.

## 2. Shared preparation experience

Use one active project per workspace, resumable from Home, Properties and Settings. Route through the authenticated operator app and generated API contracts. The specialist sees a persistent banner with workspace, restricted role, expiry, **Continue preparation** and **End my access**. The customer sees the specialist, last update, expiry, progress, unresolved questions and **Manage access**. Follow the [shared journey](README.md).

1. **Add a list.** Accept pasted addresses, tab-separated rows, CSV or XLSX. Provide a downloadable blank template and synthetic example. Accept address alone to begin. Recommend these columns.

   | Property address | Property type | Unit / Suite | Owner | Property name |
   |---|---|---|---|---|
   | 123 Elm St, San Diego, CA 92101 | House | | Myself | |
   | 789 Pine Rd, San Diego, CA 92109 | Office | A | Example LLC | Pine Plaza |
   | 789 Pine Rd, San Diego, CA 92109 | Office | B | Example LLC | Pine Plaza |

2. **Select and map.** Show sheet names, select one sheet, header and rectangular range per operation. Allow another selection later. Preview excluded rows, totals and hidden material. Keep source coordinates. Deterministically suggest unambiguous headers and allow edits. Show counts and names of used, deferred and excluded columns. Only label fields reusable for later setup if supported and still retained. No silent cross-sheet joins.
3. **Resolve groups.** Ask whether all properties are the operator's, managed for clients or mixed. Apply confirmed location defaults only to missing fields. Propose street plus residential unit as the display name. Confirm grouped types, owner links, time zones and exceptions. Preview every bulk edit, undo before commitment and keep corrections separate from immutable source values.
4. **Review.** Filter All, Needs review, Ready and Skipped with totals and bounded pages. Expand a row for source, editable candidate, conflicts and reasons. Preserve unsaved edits during revision conflict and compare against the latest revision. One structured question can cover many rows. An answer changes the preparation only. Offer existing owner, new owner, operator business or defer. Group questions into a single Home item. No chat system.
5. **Submit for Primary review.** Freeze a revision. Show creations, reused identities, existing offices receiving suites, skipped rows, deferred fields, gaps and projected active units versus plan. Explain that no leases, money or overwrites result. Allow **Approve selected records**, **Request changes** or **Discard preparation** with confirmation, deletion and access-ending options. A change requires a new preview and approval of affected pending work. The Primary can finish without the preparer.
6. **Follow progress.** Show completed and remaining groups, stop after current transaction, review exceptions or leave and return from another device. Stopping preserves completed work. Distinguish intentional exclusions from partial failures. Offer a spreadsheet-safe outcome report to the Primary, links to created records, retry of unfinished work and next steps. No batch undo. Use normal correction or archival with dependencies.

When notification delivery is qualified, notify the relevant participant of acceptance, input requests, readiness, results, approaching expiration and end of access. Use authenticated links without business details. In-app state is authoritative even if mail fails.

### Preparation and source limits

Start with 10 MB per file, 2,000 selected data rows across a project, 100 columns per selection and 30 worksheets per workbook. Bound pasted input too. Limit aggregate staged bytes, expanded content, entries, cell length, memory and time before enabling uploads. Isolate parsing outside write transactions. Stop on malformed, encrypted, macro-enabled, legacy binary or unsupported files. Explain conversion to values-only CSV or XLSX. Never execute macros, formulas or external references. Flag cached formula values as potentially stale and require confirmation or replacement. Request manual restructuring for pivots, nested tables, color semantics and repeated incompatible headers. No PDF ingestion, direct Sheets connection or AI processing.

Warn against identification numbers, bank details and extraneous personal data before upload. Flag likely sensitive columns, mask previews and block inappropriate mappings. Detection is incomplete. Allow replacement or deletion. Original downloads for specialists are denied unless the Primary grants a short-lived, single-source, single-recipient exception. Audit grant, delivery and revocation. Enforce private, uncached streaming with live access checks. Explain that viewed or delivered copies cannot be recalled.

## 3. Record decisions

| Concern | Required behavior |
|---|---|
| Address and type | Confirm supported US address, display name, street, city, country, type and valid property-local zone. Reuse bundled lookup or explicit IANA selection. No external verification. |
| Rental units | One row per rentable unit. Single-family home, condo or townhome creates one whole home. Distinct residential units need truthful supported classifications and identifiers. Defer unsupported buildings to APT-001. |
| Offices | Confirm whole office versus grouped distinct suites with consistent address and ownership. Explicitly review additions to existing active suite-layout offices. Never convert whole offices or change ownership implicitly. |
| Owners | Require explicit effective ownership. Operator business needs no Party. For clients confirm person/organization and name. Contacts optional. Resolve repeated names and existing Parties explicitly. Confirm mixed and multiple owners. Preserve unknown shares and enforce existing percentage rules. |
| Dates | Separate registration, effective ownership and financial tracking. Offer confirmed current local ownership date if earlier history is unknown. Never infer acquisition from contract dates. |
| Matches | Compare normalized addresses, unit identifiers and Party identities across all sources, candidate groups and active/archived records. Same name alone is advisory. Review likely duplicates with the owning confirmation token and reason. No silent merge, update, overwrite or reactivation. |
| Decisions | Create, explicitly reuse for a relationship, correct or skip. Block unresolved required fields. Allow independent groups to proceed. A link alone changes no fields. |
| Occupancy | Unknown remains unknown. Offer optional bulk occupied/vacant/unknown review with confirmed observation date. Never invent move-in or infer availability. Reconcile later through Lease. |
| Capacity | Preview active rental units, including vacant units, and recheck under the existing subscription write guard. Show affected groups and Review selection / View plans. No entitlement bypass. |

## 4. Execution and storage contract

The workspace onboarding module coordinates application protocols. Keep per-member preferences private. The onboarding project is shared only by the Primary and assigned specialist. Use a dedicated hosted API family under `/api/operator/onboarding`. Serve the project summary, bounded rows, source selection, decisions, questions, review, authorization, progress, results, cancellation and deletion. Authorize the Primary or assigned specialist for project work. Scope specialist source access to the assigned project. Reserve original download grants, deletion, discard and final approval for the Primary. Require scoped membership for every object, expected revisions on edits and stable request keys on writes. Return typed field and row reasons, current revision and recovery action. Derive actor and workspace from verified context.

| Authority | Logical contract |
|---|---|
| Private encrypted staging outside FILE and backups | Project, source digest and parser version, sheet/range, mapping revision, immutable cells, corrected candidates, questions, dependencies, exclusions, source expiry and download grants. Keep actor and time for changes until cleanup. |
| Business store | Goals, explicit acknowledgments and deferrals. Batch ID, authorized revision digest, stable group and row keys, Primary, preparer, timestamps, source fingerprint and coordinates, mapping version, workspace epoch, operation receipts, actual record IDs and safe outcome reasons. Keep committed values in owning records. |
| Job runner | Durable progress, claim and cancellation on the batch. Pin exact approved payload in staging. No second ledger of business values. Missing or changed staging blocks uncommitted work. |
| Access authority | Live membership, eligibility, access generation, current Primary and authorization fences. A restored receipt cannot confer permission. |

Project preparation moves from draft through preparing, waiting for input and ready for review. An authorized batch moves through queued, running, paused or stopping, then completed, partial, stopped or failed. Derive totals from durable outcomes. A project may have later revisions and batches. Keep any deferred columns explicitly selected for tenancy preparation under the same source deadline. Completing the portfolio batch alone does not finish the project. Permit only one writing batch per workspace.

- Fresh Primary authentication binds approval to selected operations, source and correction digests, referenced records and revisions, duplicate decisions, actor and workspace epoch. Resolve lost responses by key. Same key and changed payload is a conflict. Preserve the original outcome for successful replays. No background execution under a specialist session.
- Use a bounded application-owned worker with recoverable claims. Validate staged payload before starting each group. Recheck authority, cancellation, stale dependencies, duplicates and unit limits inside the guarded business write. Index candidate matching in batches. Always invoke source-owned duplicate review. No direct domain-table writes.
- One transaction covers a property and selected suites, links, status, newly required Parties, command results, group receipts and audits. Extract transaction-aware owning operations where necessary. Create a shared owner with its first successful property, store candidate-to-Party resolution in that transaction and reuse it thereafter. Roll back all effects on failure. Reject conflicting or incomplete groups without blocking unrelated work.
- Use a stable batch key plus group and operation keys. Reconcile receipts before retry after crash, timeout or uncertain response. Retry transient failures with bounded jitter. Pause ambiguous outcomes until resolved. Changed instructions or duplicate tokens need new review and keys. Never repeat successful writes. Keep original preparer, authorizing Primary and executing service distinguishable.
- Preserve created, linked, intentionally skipped, blocked, failed and outstanding row outcomes. Mask diagnostics. Keep report retrieval separate from DATA-004. Avoid raw values in telemetry, notifications, durable errors and worker logs.

### Retention and restore

Keep uploads, pasted rows, cached previews and unapproved derivatives private across ordinary restarts and deployments. No long-term business backup, permanent evidence promotion, external indexing or AI use. Disclose before submission that disaster recovery may require resubmission. Ask customers to keep their originals.

Expire source material at the earliest applicable deadline of seven days after project completion, 30 inactive days or 60 days since intake without renewed consent. Warn in advance, allow bounded explicit Primary renewal before expiry and audit it. Only meaningful customer or preparation activity resets inactivity. Specialist departure alone never clears work. Expiry applies even while jobs wait.

Preview deletion effects. Immediately deny access, fence dependent pending writes and invalidate approvals. Remove originals and all unapproved derivatives including caches, extracted values and affected corrections. Revalidate remaining independent sources. Retry physical cleanup until verified and surface overdue cleanup. Retain minimal provenance and committed results. Intentionally retained agreements require a separate authorized FILE operation.

On disaster restore fence and drain jobs, revoke temporary access, invalidate all pending authority, discard incompatible staging and reconcile restored receipts. Show the Primary what survived and what requires resubmission. Never replay missing post-snapshot records automatically. Require a new preview and approval.

## 5. Sequential slices and acceptance

| Slice | End-to-end proof | Sessions |
|---|---|---:|
| S1 Access | Qualify hosted SEC-002, identity capacity, two-seat policy and registry. Exercise request, consent, restricted invite, extension, expiry and removal from Team. Prove bypass denials, transfer and restore fences. | 6–10 |
| S2 Manual pilot | Welcome, request status, specialist banner, ordinary audited manual entry, summary and finish. Verify revocation and customer attribution before first customer. | 4–7 |
| S3 Paste | Private staging, address and tabular paste, grouped defaults, editable preview and retention. Preparation only. | 6–10 |
| S4 Relationships | Multi-owner decisions, suites, duplicate and archived matches, capacity and selection preview. No bulk writes yet. | 5–9 |
| S5 Safe execution | Primary confirmation, atomic worker, receipts, stop, partial outcomes, retry, report and restore proof. First paste release. | 7–12 |
| S6 Files | Templates, CSV/XLSX isolation, mapping, coverage, sensitive-data handling, lifecycle and exceptional download authorization. | 7–12 |
| S7 Collaboration | Structured questions, bulk corrections and undo, concurrent edits, submission, request changes and handoff. | 6–10 |
| S8 Readiness | Goal-aware Home, occupancy review, Settings resume, coverage and notification integration. Qualify complete browser journey and performance. | 5–8 |

### Release test matrix

| Area | Required evidence |
|---|---|
| Happy paths | 15 addresses and three grouped confirmations for an owner, mixed portfolio with offices and repeated owners, assisted and solo flows across devices. |
| Invalid or hostile data | Unknown ownership, invalid shares, unsupported apartment, duplicate suite, conflicting owner, encrypted/oversize workbook, formula/cache, hidden rows, sensitive columns, report formula escaping. |
| Security | Cross-workspace IDs, reserved identity alias, stale claim, seat race, direct ordinary write bypass, disabled registry, expiry mid-write, revocation mid-download, transfer and Admin isolation. |
| Retry and rollback | Double click, lost response, crash after commit, failed suite, failed first shared owner, partial resume, last-unit race, cancellation and stale revisions. No orphan or duplicate records. |
| Persistence and recovery | Invalid actor/receipt links, source expiry, incomplete cleanup, deployment restart, restored older snapshot, absent staging and no revived access. Check shared validators. |
| Budget | Measure 100 units on pilot infrastructure. Target paste and resume <2 s each, typical parse and full validation <5 s each, row edit <1 s, straightforward import <60 s. Bound page queries independently of row count, avoid repeated country scans and verify responsive progress. |
