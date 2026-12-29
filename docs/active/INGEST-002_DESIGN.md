# INGEST-002 — Source-backed Issue Draft Review

## Status and authority

This is the confirmed backend/API and operator workflow design for `INGEST-002`. It is based on [FEATURE_BACKLOG.md](../FEATURE_BACKLOG.md), [ARCHITECTURE.md](../ARCHITECTURE.md), the [current Intake guide](../modules/intake.md) and [retained-source design](../archive/designs/INGEST-001_DESIGN.md), the [current AI Governance foundation](../modules/ai-governance.md) and [historical extension contract](../archive/designs/AI-GOV-001_DESIGN.md), the [Maintenance guide](../modules/maintenance.md), plus the current implementation.

The [readiness checklist](#integration-readiness) distinguishes implemented dependencies from the extensions owned here. The resolved decisions below govern this design.

Scope agreement, October 13, 2026: AI-GOV-001 completes the existing single-effect foundation and Settings/generic-review workflow. This feature retains the unfinished extensions: registered allowed approval modes and selected-mode history, link-only consequences, domain-owned dismissal, and synthetic proofs that each terminal consequence commits its official result, Intake attention and both audit chains atomically. These remain required before this feature is enabled; neither UI-001 nor AI-GOV-001 completion supplies them.

## Outcome

`INGEST-002` lets the operator compare an issue proposal with the exact retained source revision on which it was based, edit the proposed issue facts, resolve authoritative property, space, and reporter context, and then choose one explicit terminal consequence:

- create one official Maintenance issue;
- link the retained source and reviewed proposal to an existing issue without changing that issue;
- apply an explicitly selected, bounded update to an existing active issue and link the source;
- dismiss this item as reviewed with no issue, preserving undecided siblings, or
- discard this proposal for rework, keeping its item open.

The selected consequence, AI review decision, Intake attention transition, issue-review outcome, Maintenance write where applicable, and all audit events commit atomically. No proposal becomes an official issue or changes one merely because a model or assistant supplied it.

## Scope and boundaries

INGEST-002 provides:

- the production issue-proposal payload contract registered with AI Governance;
- a source-backed review queue and detail composition;
- exact source-revision, provenance, supported message content, attachment, governed-input, proposal, operator-edit, and optional match-candidate comparison;
- explicit operator resolution of all facts required by MAINT-001 and MAINT-004;
- create, link-only, bounded update, no-issue dismissal, and rework dispositions;
- optimistic review concurrency and command idempotency;
- one immutable outcome per terminal draft linking problem item, source, decision and applicable results;
- atomic coordination across Maintenance, AI Governance, Intake, optional Communications and Audit;
- bounded issue lookup for manual target selection when optional matching is unavailable;
- retained-data, exact-schema, backup/restore, and audit validation; and
- the shared review contract for managed ISSUE-AI-001/002, DASH-003 and future qualified external producers.

INGEST-002 does not provide:

- mailbox, SMS, chat, file-bridge, or MCP transport;
- message discovery, credentials, polling, or assistant grants;
- model inference, transcription, entity matching, duplicate scoring, diagnosis, or provider recommendations;
- direct email/SMS sending or automatic COM-001 communication creation;
- general issue editing, reporter correction, work-journal updates, assignments, appointments, or financial changes;
- a replacement for direct operator entry through MAINT-001.

An operator may still record an issue directly through Maintenance when no retained source or generated proposal is involved. INGEST-002 governs source-backed proposals admitted through AI Governance. Manual issue entry remains usable when AI and assistant connections are absent, paused, or unavailable.

## Dependency and ownership alignment

| Capability | Responsibility in this workflow |
| --- | --- |
| INGEST-001 / Intake | Owns retained source identity, exact evidence revisions, attachment associations, technical state, and attention state. It exposes consumer-neutral exact-revision and current-source reads plus transaction-aware attention operations. |
| AI-GOV-001 and AI-RUN-001 / AI Governance | Supplies the run and versioned result manifest, governed input, proposal payload, operator edits, generic review decision, model/assistant provenance, confidence, and draft version. |
| MAINT-001 / Maintenance | Owns official issue creation, mutable issue facts, issue lifecycle, and issue audit history. |
| MAINT-004 / Maintenance | Owns authoritative reporter attribution and its relationship validation. Extracted reporter text is only a proposal. |
| AUDIT-001 | Records correlated review, outcome, Intake, AI, and Maintenance events according to each owner's policy. Audit is not the source-to-result link or idempotency store. |
| FILE-001 | Owns source file metadata, hashes, availability, and bytes. INGEST-002 reads source attachment projections; it does not copy file metadata or create issue file links automatically. |
| COM-001 | Owns optional separately confirmed communication content, participants, links and original receipt in the shared transaction. |
| ISSUE-AI-001/002 | Supply managed proposals and local match candidates. MAIL-001 later promotes staged content before business effects. |
| ASST-001 / ASST-INTAKE-001 | [External grants](ai/external-agents.md) can later bind proposals to existing evidence using operator-issued handles. Discovery and atomic admission of new external sources require separate ASST-INTAKE-001 qualification. Keep submission and final decision receipts distinct and record the latter within the decision transaction. |
| INGEST-002 UI | Includes the comparison and decision workflow in this feature’s delivery. |
| DASH-003 | Later composes unprocessed sources, live reviews, stale proposals, and ingestion failures through bounded read contracts. |

This follows the modular-monolith rules in `ARCHITECTURE.md`: source modules expose neutral application protocols, the consuming domain owns policy, coordinated writes use one caller-owned immediate transaction, and no module imports another module's SQLAlchemy models or concrete repository.

## Review subject and proposal contract

### Review subject

One issue review is identified by an AI Governance draft whose registered action is the issue-intake action and whose source is one `intake_source` revision. The source revision and fingerprint in the run are immutable. Review detail also loads the current source projection so the operator can see whether that evidence is still current.

The proposal is not the official issue. It may contain unknown, incomplete, or incorrect facts. A base review must remain possible without assistant-supplied matches.

### Proposed issue payload

The production payload uses a versioned, closed schema. Unknown fields fail validation. The initial schema contains:

| Field | Rule |
| --- | --- |
| `summary` | Required proposed text, 1–240 characters. |
| `description` | Required proposed text, 1–8,000 characters. |
| `category`, `categoryDetail` | Nullable Maintenance category proposal using the MAINT-001 vocabulary and pairing rules. The operator must resolve a valid category before create or selected update. |
| `priority` | Nullable `low`, `normal`, `high`, or `urgent` proposal. The operator must resolve it before create or selected update. |
| `reportedAtUtc` | Nullable aware timestamp proposal. The operator must confirm the event time before create. |
| `requestedAction` | Nullable bounded source-derived context. It remains review context and is not a MAINT-001 issue field. |
| `reporterText` | Nullable bounded workspace-only reporter hint. External inference receives only a cleared placeholder. It is never a Party ID or authoritative identity. |
| `reporterRole` | Nullable proposed `owner`, `tenant`, `manager`, or `staff`. The operator must select a valid MAINT-004 subject and role before create. |
| `propertyText`, `spaceText` | Nullable bounded workspace-only descriptors resolved from safe references. They are not stable Portfolio IDs. |

Optional assistant-supplied candidates remain a separate projection with candidate identity, reason, provenance, and confidence. They do not become fields in the retained source and do not silently replace operator selections.

### Resolved review input

Approval carries a complete, explicit review request rather than trusting proposal fields implicitly:

- stable review item, expected set revision, current draft ID and expected draft version, plus explicit optional Communication selection and reviewed fields when applicable;
- expected evidence revision ID and fingerprint shown to the operator, independent of the mutable attention counter,
- decision mode;
- operator note or required reason;
- client-generated idempotency key;
- for create: complete MAINT-001 issue input, including property, optional space, valid category/priority, reported time, and complete MAINT-004 reporter attribution;
- for link: existing issue ID and expected target revision;
- for update: existing issue ID, expected target revision, and an explicit set of selected mutable fields with complete replacement values.

The server reconstructs and validates the request fingerprint. It never accepts a client-supplied result ID, source provenance, model identity, reporter display snapshot, or audit actor.

Use Maintenance's integer issue aggregate revision for link and update. Pass expected revision zero for creation. Never substitute a timestamp or the Intake row counter.

## Decision modes

### Create issue

Create uses normal Maintenance policy inside the approval transaction. It validates active property/space context, reporter eligibility on the property-local reported date, issue taxonomy, and all MAINT-001 invariants. The result is one new `maintenance_issue` with its usual create idempotency and audit evidence.

The source evidence remains owned by Intake. The review outcome provides the durable source-to-issue provenance. Source attachments are visible through that link and are not automatically copied into Maintenance file links. A later explicit Maintenance evidence action may create an allowed FILE-001 link when the operator needs an attachment to participate directly in the issue workflow.

### Link without changing the issue

Link validates that the selected issue exists and that the operator reviewed its current revision. It records the issue as the result of the review but does not patch the issue, change its reporter, add a communication, alter lifecycle, or add a work-journal entry.

Link is the safe default when the source reports an already-recorded issue and no official issue field needs correction. Optional duplicate suggestions may preselect a candidate visually, but only the operator's explicit request establishes the link.

### Update an existing issue

Update is limited to active `open` or `in_progress` issues and to the MAINT-001 mutable detail fields:

- `summary`;
- `description`;
- `category` plus `categoryDetail`; and
- `priority`.

The request names the fields being applied. Unselected proposal fields do not overwrite current values. Property, space, reported time, reporter attribution, status, appointments, assignments, costs, work journal, tasks, communications, and evidence links are outside this update.

Reporter correction remains the dedicated confirmed MAINT-004 command. A proposal that appears to identify a different reporter may be linked to the issue for provenance, but changing the official reporter requires that separate workflow. Terminal issue updates are rejected; their source may still be linked without mutation.

Update requires the target revision the operator compared. A changed target returns `409 issue_intake_target_stale` and leaves the draft live. The operator must review the latest issue before retrying.

### Dismiss as no issue

Require a bounded reason, terminally dismiss only this item and record a no-issue outcome. Recompute parent attention atomically. Preserve admitted evidence and all siblings.

### Discard for rework

Require a bounded reason. Retire this draft and return the same item to pending rework. Recompute parent attention. This never asserts that the evidence contains no issue.

The product must not use one ambiguous **Dismiss** action for both meanings.

## Persistence model

INGEST-002 adds one domain-specific table. It does not copy source evidence, AI payloads, or Maintenance issue fields.

### `intake_issue_review_outcomes`

| Field | Rule |
| --- | --- |
| `id` | Stable UUID primary key. |
| `review_item_id`, `set_revision` | Stable reviewed problem and confirmed set revision. |
| `draft_id` | Unique draft with at most one terminal outcome. |
| `source_id` | Required Intake source reference copied from the run relationship for indexed provenance lookup. |
| `source_revision_id`, `source_fingerprint` | Exact evidence revision and SHA-256 reviewed. They must match the run. |
| `draft_version`, `draft_payload_fingerprint` | Exact edited proposal version and canonical payload fingerprint reviewed. |
| `decision_mode` | `create`, `link`, `update`, `dismiss_no_issue`, or `discard_for_rework`. |
| `result_issue_id` | Required for create/link/update; null for dismissal/rework. |
| `target_revision_before` | Required for link/update; null for create and no-result decisions. |
| `result_revision_after` | Required for create/update; for link it equals the reviewed target revision. |
| `applied_fields` | Canonical closed JSON list for update; empty for every other mode. |
| `reason` | Required for dismissal/rework; optional bounded operator note for approval modes. |
| `idempotency_key`, `request_fingerprint` | Required unique command identity and canonical semantic-request fingerprint. Same-key/same-request returns the stored response; changed reuse returns `409 issue_intake_idempotency_conflict`. |
| `response_snapshot` | Bounded canonical response sufficient to replay the original terminal result after later issue changes. |
| `correlation_id` | Required correlation shared with AI, Intake, Maintenance, and Audit writes. |
| `decided_at` | UTC timestamp. |

Index source, item and resulting issue histories with decision time. Enforce unique live draft and unique approved consequence (create, link or update) per stable review item, plus a unique outcome per draft. Validate item/source lineage, evidence, draft, run, command, applied fields, result revisions, decisions and audit together.

The table is justified even though AI Governance has generic review decisions: it records the issue-specific effect, provides a durable source-to-issue provenance link, supports byte-equivalent retry, and lets Intake and Maintenance expose bounded history without treating Audit as operational storage.

## Lifecycle and concurrency

### Queue and review lifecycle

1. For each problem, bind one validated AI Governance draft to the corresponding item. Use the [result manifest](ai/runtime-and-execution.md#result-retention-and-promotion) for zero or many items from a single extraction. Only admitted items enter this queue. Preserve the one original run and its immutable item references, using a separate decision per draft. Validate external submissions independently. INGEST-002 creates no second copy of its payload.
2. Compose one card per open problem with a shared source header and counts. Avoid a duplicate source card. Show remaining work after each decision.
3. Opening a detail is read-only apart from mandatory disclosure audit. Explicit begin uses the aggregate attention operation. Reopening or repeating begin never locks out another device.
4. Editing replaces the complete proposal payload through AI Governance's versioned edit operation. Source, governed input, and provenance do not change.
5. A terminal command reloads the draft, run, source, exact evidence revision, optional target issue, and any prior outcome in one immediate transaction. It rejects stale or invalid state before writes.
6. The selected domain consequence, issue-review outcome, generic AI decision, optional selected Communication effect, aggregate Intake attention transition and audit set commit together.

### Staleness rules

Approval, link, update, and no-issue dismissal require:

- a `proposed` or `edited` issue-intake draft at the expected version;
- a `ready`, non-superseded Intake source;
- matching evidence fingerprint and run evidence ID equal to `current_revision_id`, independent of attention-only row changes,
- current item membership and set revision, no prior approved consequence for the item and no prior terminal outcome for the draft; and
- for link/update, the current issue revision to equal the reviewed target revision.

A source correction, source supersession, evidence-integrity failure, draft edit in another tab, or target issue change returns a typed conflict and writes no terminal decision. There is no silent rebase. Previously displayed evidence may remain visible with a stale label so the operator can understand the conflict, but a new or superseding proposal must bind to the current source revision before approval.

### Multiple proposals for one source

Persist a source-owned review set with monotonic set version and stable item IDs, source spans, disposition, predecessor links and draft versions. The ordinary single problem uses one item. Reruns explicitly supersede a live draft for the same item. Never regenerate identities on replay. Split/combine only pending items with operator confirmation, retained lineage and atomic replacement. Never reuse a decided span to recreate an approved effect. Reject stale sets and concurrent splits. Preserve terminal outcomes across source correction and require fresh evidence for pending work.

### Attention ownership

Before a review set exists, keep ordinary manual Intake operations unchanged. Under the same writer boundary, creating the set requires current ready, nonterminal evidence. If a manual resolution wins first, reject admission and surface reconciliation. Once the set exists, only its coordinator can change aggregate attention. After authorized original-receipt lookup, reject new generic begin, resolve, dismiss or reopen commands with 409 and a review link. Guard the application operation as well as the route. Corrections and integrity updates remain Intake-owned.

On set admission, begin, regroup, decision or rework, read all current item states in the transaction. Any live draft means `in_review`. Pending rework alone means `unprocessed`. When all items are terminal, resolve if any was approved and dismiss only if all were dismissed. Never reopen a resolved source. Use the [missed-request correction](ai/maintenance-intake.md#recover-a-missed-request) for new problems. A warning is independently outstanding until individually disposed.

If attention changes, pass current `source_revision`, evidence ID and prior status to the reasoned Intake transition. If unchanged, skip the transition and its audit, retain the command receipt and any actual item decision audit. Advance set version for membership changes only. Validate the rollup in both audits. Test a second tab resolving a two-item source, set admission changing only the row counter, repeated begin with no transition, first approval leaving attention unchanged, then a lost second response recovered by key after terminal rollup. Also test manual-only resolution, split versus approval, stale evidence and rollback.

### Staging and optional communication

[MAIL-001](ai/maintenance-intake.md) holds unadmitted previews outside the retained-source queue. Show exact content, source digest, proposed item set and promotion consequence together. Prepare authorized File leases outside the transaction. Recheck staged fingerprint, scope, expiry and source key, admit the reviewed source exactly once and bind the whole review set before applying any selected command. If promotion and decision require separate transactions, retain an explicit pending receipt and resume on the same key. Never claim business success on admission alone. Verify retained evidence before approval. No terminal effect on expired or missing content.

Offer **Record this email in Communications** separately, off by default, with an explicit remembered preference. Show participants and both effects. Include selection, source, item/set version and Communication payload in the canonical request. Enable only when a transaction-aware COM-001 operation can commit with the primary effect and receipt. Reuse one Communication per admitted message across siblings, validate additional links and record its ID. No implicit sending. Abort both effects on failure. Test duplicate sibling requests, conflicting participant data, rollback and lost acknowledgement.

## Atomic transaction design

### Create, link, and update

The registered issue approval handler is Maintenance-owned because Maintenance owns the official consequence. It opens the normal Maintenance immediate transaction and receives transaction-aware operations composed at bootstrap:

- AI Governance review operations to load the exact draft/run and complete the generic approval;
- Intake exact-revision/current-source readers and reasoned attention operations;
- INGEST-002 outcome operations; and
- existing Maintenance context readers and Audit recorder.

The handler validates the complete request, performs the create/link/update consequence, inserts the immutable outcome, completes the AI approval with `result_entity_type = maintenance_issue`, recomputes aggregate Intake attention, and writes correlated audits before commit. Link-only still inserts a review outcome and approval decision even though the issue row does not change.

No network call, model call, keyring access, file-byte read, or assistant transport occurs inside this transaction.

### Dismissal and rework

A registered issue-review service records the item outcome, AI dismissal and aggregate Intake attention with all audits in one immediate transaction. Discard keeps the problem pending.

Reject generic AI edit, approve and dismiss commands for this action. Direct callers to the issue-review endpoints, which invoke registered operations under the shared transaction.

### Lost responses and retries

Every terminal request requires an idempotency key. The outcome row is checked before lifecycle guards:

- same key and request fingerprint returns the original response snapshot;
- changed content with the same key returns `409 issue_intake_idempotency_conflict`;
- a different key after the draft is terminal returns its recorded terminal outcome rather than creating another result.

Generic AI commands already support keyed replay. Their receipts cannot establish the selected issue consequence, optional Communication or sibling state. Recover the composed receipt under current access before rechecking mutable state.

## Read and API contracts

All models reject unknown fields. Pages use stable ordering, opaque cursors, and a maximum page size. The required endpoints are:

| Method | Path | Intent |
| --- | --- | --- |
| `GET` | `/api/intake/issue-reviews` | Return a bounded queue filtered by live/terminal/stale state, proposal origin, source channel, or decision mode. |
| `GET` | `/api/intake/issue-reviews/operations/by-key/{key}` | Recover the scoped original composed outcome, with no raw evidence or repeat effects. |
| `GET` | `/api/intake/issue-reviews/{draftId}` | Return the exact source comparison, current-source state, governed input, proposal/edit history, confidence/provenance, optional candidates, current outcome, and available actions. |
| `POST` | `/api/intake/issue-reviews/{draftId}/begin` | Begin item review and reconcile attention. Return success without a transition if already in review. |
| `PATCH` | `/api/intake/issue-reviews/{draftId}` | Validate and record a complete proposal edit through AI Governance using expected draft version. |
| `POST` | `/api/intake/issue-reviews/{draftId}/approve` | Confirm the selected item, expected set revision, create/link/update, optional explicit Communication effect and idempotency key. |
| `POST` | `/api/intake/issue-reviews/{draftId}/regroup` | Previewed split/combine of pending items under the same source. Check expected set revision, source spans, affected draft revisions and key. Return successor IDs and provenance. |
| `POST` | `/api/intake/issue-reviews/{draftId}/dismiss` | Commit `dismiss_no_issue` or `discard_for_rework` with reason and idempotency key. |
| `GET` | `/api/maintenance-issues/{issueId}/intake-sources` | Return bounded approved source/review provenance through an Intake-owned neutral reader. |

The review detail separates:

1. stable item ID, current set revision, sibling counts, exact retained source evidence and provenance;
2. exact governed input supplied to the model or admitted from an assistant;
3. original proposal and confidence;
4. operator edits;
5. authoritative selected property, space, reporter, and target issue; and
6. the final official consequence, when present.

The API never labels assistant-reported model identity as verified, never renders source HTML, and never turns missing evidence or target data into an empty successful state.

Typed conflicts include:

- `issue_intake_draft_stale`;
- `issue_intake_item_set_stale`;
- `issue_intake_source_stale`;
- `issue_intake_source_unavailable`;
- `issue_intake_target_stale`;
- `issue_intake_target_terminal`;
- `issue_intake_live_sibling` (competing draft for the same item only);
- `issue_intake_terminal`;
- `issue_intake_idempotency_conflict`; and
- the existing Maintenance validation, reporter-eligibility, and context errors.

## Included review interface

The Home summary expands in place for straightforward decisions. Use the same review component and server readiness checks in the dedicated comparison route for detailed or ambiguous cases. Both must:

- show source evidence beside the editable proposal, with attachments and supported message content clearly identified;
- show provider/model or assistant-connection provenance accurately;
- distinguish source text, governed input, generated proposal, operator edits, and official current issue values;
- allow manual property, space, reporter, and existing-issue lookup even when optional matching is unavailable;
- present optional candidates as suggestions with reasons, never preapproved identities;
- require the operator to select Create, Link only, or Update selected fields before approval;
- preview the exact existing-issue fields that an update would replace;
- distinguish Dismiss as no issue from Discard and rework;
- preserve edits and explain stale evidence/target conflicts without discarding input; and
- show the committed issue link and retained source history after success.

INGEST-002 delivers the comparison, regrouping, optional Communication preview, remaining-sibling count and terminal workflows. DASH-003 exposes the Home entry and grouped attention. The full non-editable summary toggles details. Keep controls inside the panel. Test simple inline and detailed reviews with concurrent tabs and mobile layouts.

## Audit, privacy, retention, and portability

- General activity may show bounded state and decision labels but redacts source body, governed input, draft narrative, reporter text, operator reason, and issue description.
- Contextual review history may show the source, edited proposal, selected mode, before/after issue facts, reason, provenance, and confidence according to the owning policies.
- The same correlation ID joins the issue-review outcome, AI decision, Intake transition, Maintenance mutation where present, and audit records.
- No credential, delegation secret, raw provider payload, arbitrary mail header, filesystem path, or unredacted account identity enters the outcome table or audit snapshots.
- Admitted sources, drafts, outcomes, decisions, links and audit follow [retention policy](ai/security-and-privacy.md#retention-defaults-for-qualification). Dismissal does not delete admitted evidence. Exclude temporary material from snapshots.
- Exact schema and retained-data validation verify canonical JSON/fingerprints, legal state combinations, one terminal outcome per draft, matching run/source/revision facts, result existence, applied-field legality, request replay identity, and correlated domain/AI/Intake audit evidence.
- Encrypted backup/restore and future SaaS migration preserve stable IDs and history. External credentials and model runtime state remain excluded.

## Query and performance bounds

- Queue pages use one bounded AI draft/outcome query and set-based source-summary reads; they do not load full evidence bodies.
- Detail loads one draft/run, one exact source revision, one current source projection, a bounded attachment projection, optional bounded candidates, and at most one selected issue detail.
- Issue provenance uses one batch reader keyed by issue IDs; Maintenance does not query Intake or AI tables per list row.
- Existing-issue selection uses Maintenance's indexed bounded list/search contract. Assistant-supplied candidates are optional ranking aids, not a query requirement.
- No provider call, file-byte read, or external connection occurs inside write transactions.

## Integration readiness

INGEST-001 is complete. The following interfaces are present in the reviewed baseline. Verify their composition with fixtures during INGEST-002.

| Existing dependency | Integration proof still required |
|---|---|
| Intake current, batch and exact revision projections in `SQLiteIntakeSourceReader` | Queue reads stay bounded. Compare historical evidence to current identity without exposing bodies |
| `IntakeService.evidence_detail` and `get` | Deny disclosure on failed audit commit. No raw evidence through the shared transaction reader |
| `SQLiteIntakeAttentionOperations` with operation, replay and audit | Roll back the aggregate transition and its records with the decision. Skip unchanged transitions |
| Files link reader and bootstrap integrity consequences | Verify missing and restored bytes propagate technical status and block stale approvals |
| Generic AI edit, approve and dismiss keys and command recovery | Demonstrate generic replay, then reject bypass of issue-specific effect selection and dismissal |
| Maintenance `create_issue` and `patch_issue` accept transaction, expected revision and idempotency key | Pass the shared transaction and reviewed revision. Prove stale target denial and no orphan Maintenance receipt after injected failure |

## Implementation sequence

1. Extend single-effect Governance with selected create/link/update modes, domain dismissal, immutable result-to-items manifest and independent decisions. Register production handlers only after qualification.
2. Compose existing readers, integrity state and guarded attention operations. Add set ownership and audited disclosure checks without cross-module persistence access.
3. Define versioned proposal validation, redaction, source binding, action registration, one live draft per item, reviewed split/combine and aggregate attention.
4. Add `intake_issue_review_outcomes`, constraints, indexes, audit policy, exact-schema/data validation, archive validation, and backup/restore coverage.
5. Add transaction-aware outcome operations and the composed review read model without cross-module ORM imports or per-row queries.
6. Compose existing transaction-aware Maintenance commands behind the issue-review handler. Add the optional Communications operation and prove all effects share one commit.
7. Add domain-specific begin/edit/regroup/approve/dismiss endpoints and atomic opt-in Communication recording, typed errors, idempotent response replay, and safe target lookup.
8. Test create, link, selected update, no-issue dismissal, rework, stale source, integrity failure, stale target, two-tab edits, sibling drafts, lost responses, rollback at each write boundary, audit correlation, exact-schema tampering, and backup/restore.
9. Deliver the React workflow using the UI-001 shell and run the affected API, integration, recovery and browser tests.

## Validation test matrix

| Area | Required coverage |
| --- | --- |
| Happy paths | Edit and approve a valid proposal through create, link-only, and selected-field update; dismiss as no issue; discard for rework; reopen a saved review; read source provenance from the resulting issue. |
| Invalid combinations | Reject unknown payload fields, incomplete category pairing, unresolved/invalid reporter attribution, incompatible property/space, forbidden update fields, update of a terminal issue, result fields on dismissal, applied fields on link, and a second approved issue consequence for the same problem item. |
| Idempotency and retry | Replay each terminal mode with the same key/request after later issue changes; reject changed-payload key reuse; reconcile a lost response without a duplicate issue, decision, outcome, attention transition, or audit event. |
| Concurrency and staleness | Reject changed source revision/fingerprint, failed evidence integrity, changed draft version, changed target revision, competing live drafts for one item, source supersession, and simultaneous terminal decisions from two tabs. |
| Transaction rollback | Inject failure after each Maintenance, outcome, AI decision, Intake transition, and audit write; verify the whole consequence rolls back and a safe retry remains possible. |
| Persistence and schema validation | Tamper with decision/result pairings, fingerprints, canonical payloads, applied-field lists, response snapshots, references, unique approved outcomes, idempotency records, and correlated audit evidence; workspace validation must fail closed. |
| Backup and restore | Preserve stable source/draft/outcome/issue IDs, exact revisions, response replay, decision history, provenance, and audit correlation; exclude credentials and runtime-only state. |
| Query budget and N+1 | Hold queue-page queries constant as page size and attachment/candidate counts grow; batch issue provenance for list/detail consumers; bound evidence detail and candidate reads. |
| Privacy and boundary checks | Prove that general activity redacts evidence/proposal/reasons, source HTML is never rendered, file paths and credentials never enter responses, and no module imports another module's persistence to compose the workflow. |

## Backend acceptance criteria

INGEST-002 backend/API scope is complete when:

1. Every review shows the exact retained source revision, provenance, attachment state, governed input, proposal, and operator edits as distinct facts.
2. Optional extraction and matching can be absent without blocking manual issue entry or manual target/context selection.
3. No source, proposal, match, or confidence value becomes an official Maintenance fact without an explicit operator terminal command.
4. Create produces one valid attributed Maintenance issue; link changes no issue facts; update changes only explicitly selected allowed fields.
5. Reporter text never substitutes for a valid MAINT-004 subject and role.
6. Stale source evidence, failed evidence integrity, changed draft version, changed target issue, terminal target, or conflicting live proposal cannot commit.
7. The selected consequence, issue-review outcome, AI decision, Intake attention state, and audit set either all commit or all roll back.
8. Lost-response retries return the original result and cannot create a second issue or apply an update twice.
9. Dismiss and discard have distinct durable item outcomes. Both preserve evidence and recompute parent attention across all siblings.
10. Source attachments remain FILE-001 records and are not copied or auto-linked into Maintenance.
11. Review queues and issue provenance use bounded, set-based reads with fixed query budgets.
12. Exact-schema/data validation and encrypted backup/restore preserve complete review and source-to-issue history with stable IDs.

The comparison and decision UI is part of INGEST-002. Managed activation needs a qualified ISSUE-AI-001 producer. Later external admission reuses the same review semantics.

## Resolved contradictions and decisions

### 1. The implemented AI-GOV-001 baseline allows one static approval effect

One issue proposal cannot currently be registered honestly as create, update, and link-capable. Treating every result as `update` would make AI provenance and retained validation misleading; letting the assistant choose the effect would violate operator control.

**Decision:** extend the AI action definition to declare a closed set of operator-selectable approval modes and record the selected mode in the generic decision and the registered domain outcome. Add `link` as a distinct mode. INGEST-002's outcome row records the exact mode, and AI retained-data validation delegates domain-effect validation to the owning domain.

### 2. “Submitted draft” has no producer in INGEST-002's hard dependency set

INGEST-002 supplies the contract before a qualified producer exists. ISSUE-AI-001/002 provide managed production proposals for retained manual sources. External discovery is optional.

**Decision.** Use deterministic fixtures for independent acceptance. Show truthful unavailable or empty state until qualification. Direct Maintenance entry remains available and is never recorded as a model run.

### 3. Link and update semantics are undefined

The backlog does not say whether link mutates an issue, which fields update may change, or whether reporter/property/lifecycle may be replaced.

**Decision:** link is provenance-only; update applies only selected mutable issue detail fields to an active issue; reporter correction and all other lifecycles remain separate commands.

### 4. No module currently owns durable source-to-issue review provenance

AI decisions point to a result but do not record the domain-specific effect, retry response, applied fields, or an Intake-facing issue link. Audit cannot serve as operational linkage.

**Decision:** add `intake_issue_review_outcomes` under INGEST-002. Intake owns the source/review provenance; Maintenance remains the issue authority; AI Governance remains the draft authority.

### 5. Atomic approval spans several owners

**Decision.** Reuse transaction-aware Maintenance and Intake operations. The missing piece is the composed handler that includes AI, optional Communication, outcomes, attention and audit in one immediate transaction. No sequential public API calls or compensating writes.

### 6. Domain replay alone cannot recover a review

**Decision.** Pass the expected target revision and a stable child key to Maintenance. Recover the entire original review response from its own terminal key and immutable outcome, including link-only results and sibling counts at decision time.

### 7. Generic AI dismissal conflicts with Intake attention state

The existing generic dismiss endpoint terminally dismisses a draft but cannot decide whether its source means no issue or should return for rework. It may leave a source incorrectly `in_review`.

**Decision:** require the two explicit domain dismissal modes and route issue-intake dismissals through INGEST-002's atomic handler. Prevent the generic route from bypassing registered domain consequences.

### 8. Multiple live proposals conflict with Intake's single attention state

AI Governance permits several drafts while Intake maintains aggregate source attention. Item-level uniqueness prevents repeated effects without losing a second distinct problem.

**Decision.** Enforce the [per-problem rules](#multiple-proposals-for-one-source). Deduplicate transport independently of issue consequences.


### 9. Reporter extraction cannot satisfy MAINT-004 identity requirements

Reporter text and role from a source do not prove a Party, local-operator subject, property relationship, or historical eligibility.

**Decision:** require explicit operator selection of the MAINT-004 reporter subject and role for create. Optional matching may suggest a subject, but anonymous or unresolved proposals cannot commit. Link/update never change the existing reporter implicitly.

### 10. Attachment treatment is unspecified

Comparing evidence does not say whether source attachments become issue evidence. Automatically creating a second file link can imply operator endorsement and complicate later archival.

**Decision:** retain attachments under the Intake source and expose them through source-to-issue provenance. Create a Maintenance file link only through a separate explicit evidence action.

## Included operator interface delivery

This UI is part of this functional backlog and its completion criteria. Reuse the delivered UI-001 shell, generated contracts, source-owned commands, Light/Dark themes, keyboard/focus behavior and recovery patterns. Validate real temporary-workspace reads/writes, stale revisions, lost responses, restart/restore and bounded queries; backend-only delivery is incomplete.

- Implement and verify the INGEST-002 decision modes: create an issue, link
  without mutation, update only explicitly selected mutable fields, dismiss as
  no issue, and discard for rework. Follow the dedicated design's reporter,
  target eligibility, reason and revision requirements.
- Complete the feature-specific AI-GOV-001 approval modes and owning handlers,
  Intake attention transitions and durable source-to-issue outcome. Validate
  exact source/evidence and draft freshness, plus target issue revision where
  applicable, on the caller-owned transaction. Maintenance effects, Intake
  attention, AI review, outcome and correlated audits commit or roll back together.
- Before registering issue-review OPS forms, deliver typed request/result/conflict
  contracts, canonical fingerprints and immutable original-result ID/key recovery.
  Reconciliation must return the original correlated outcome without re-running
  approval, disclosing evidence through a metadata-only reader, or reconstructing
  a receipt from current state. Preserve unresolved attempts until reconciled.
- Reuse the delivered generic AI review and local-operator Intake contracts from
  UI-001 Slices 29, 32 and 38. Those registrations do not establish readiness for
  issue-specific approval or consumer-owned dismissal. Approve the exact new
  OPS form batch before registration; no new mutation ledger or browser-owned
  domain policy is introduced.
- Enable retained-evidence comparison, operator edits, explicit decision controls
  and correlated outcome presentation only after backend readiness and INGEST-002
  route/action registration pass. Broader ingestion/voice/assistant attention
  aggregation remains DASH-003.

Validate all five decisions against real temporary workspaces, invalid/stale
combinations, same-key replay and changed-payload conflicts, lost-response
reconciliation, cross-module rollback, retained-schema integrity, encrypted
backup/restore and bounded evidence/outcome reads. Evidence disclosure retains
Intake's fail-closed read audit. Include keyboard/focus and UI-001 regression
checks before enabling the workflow; backend receipts alone do not deliver its UI.

Own `/ai/review/:draftId` issue-proposal presentation, retained evidence comparison, proposed versus edited fields, all five explicit decisions, original-result reconciliation and correlated Intake/Maintenance outcomes. Preserve edits on stale evidence/target conflicts and extend OPS recovery registration here. No assistant is required for synthetic end-to-end testing; managed activation requires ISSUE-AI-001 and independent external admission requires ASST-INTAKE-001. No raw evidence enters metadata-only recovery reads.
