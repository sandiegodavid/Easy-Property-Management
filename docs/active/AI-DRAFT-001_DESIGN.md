# AI-DRAFT-001 — Draft a maintenance follow-up

## Status and boundary

Accepted first hosted action under the [AI architecture](ai/README.md). Implementation pending. AI-PRIV-001, AI-RUN-001 and AI-OPS-001 supply privacy gates, qualified dispatch, per-attempt accounting and Admin controls. This slice owns its real action qualification and end-to-end experience.

## Operator outcome

On an existing issue, **Draft follow-up** previews the bounded facts to be supplied and the qualified hosted destination. The operator starts a request, receives a draft or typed error, edits it in issue context, and sends it through their own channel. Recording a sent interaction is a separate COM-001 action. Generating or accepting a draft never changes the issue, sends a message, creates a Task, or establishes that a tenant or Provider replied.

Use one qualified paid hosted model. Resolve identities inside Stedana, redact all PII and show the intended destination and minimized facts. Block uncertain egress. On unavailable or unqualified execution retain manual drafting. No fallback.

## Contract and lifecycle

- Register a closed `maintenance_follow_up_draft` action with a versioned bounded input and output schema. Inputs identify the issue and captured issue revision, intended recipient role and purpose, selected relevant issue/journal/appointment/Task/Communication facts, and any operator-supplied instruction. The owning sources provide these facts; no raw database or unscoped history is exposed. Exclude credentials, unrelated tenants, and full file bytes unless a later action explicitly permits them.
- Keep governed input, model output, operator edits and any later recorded communication distinct. Record actual provider/model/runtime provenance, disclosure decision, correlation ID, source revisions, limits and audit. Draft text is advisory; uncertain timing or missing facts become visible placeholders or a typed error, never invented commitments.
- An operator request has a stable key and captured revision. Exact retries return its original result or current request state; changed reuse conflicts. An issue changed while the request was running requires a visible refresh before the draft is used as current advice. Cancellation and timeout stop accepting a late result for that request version; they do not claim to cancel a remote computation already started. New attempts use new IDs.
- The UI owns review ergonomics and manual send. COM-001 owns the separately recorded interaction, MAINT-001 owns any issue update, and TASK-002 owns a follow-up commitment. No draft approval is an implicit command to any of them.

## Delivery and validation

1. Register the action, source-owned context projection, disclosure profile, provider capability check, limits and typed draft/error result with AI Governance.
2. Add issue-context start, pending, error, timeout, edit and copy/use states. Preserve operator edits through a stale-context warning; record a sent interaction only through COM-001's command.
3. Qualify one real model/runtime and verify supported input/output bounds and privacy destination before offering the action. Synthetic registry tests alone do not establish production availability.

| Area | Cases |
| --- | --- |
| Happy paths | Bounded issue context → qualified model → editable draft → optional separately recorded interaction; manual path works without AI. |
| Invalid combinations | No model, unsupported action, paused assistance, denied hosted disclosure, missing/stale issue, forbidden data class, malformed response or invalid source references; factuality qualification cases and operator review for unsupported claims. |
| Idempotency/retry | Lost response, exact-key replay, changed-key payload, cancellation/timeout race and late result. |
| Transaction rollback | No partial official issue/Task/Communication effect when generation or draft persistence fails. |
| Persistence/schema | Closed action versions, governed input/output/edit lineage, provenance and audit survive restart and retained validation. |
| Backup/restore | Draft/review history survives; model credentials and running requests do not become usable after restore. |
| Query budget | One bounded source-owned issue/context read without per-journal-entry or per-Communication queries. |

## Implementation assessment — October 22, 2026

The implementation assessment below records the baseline reviewed on October 22, 2026. All twelve recommendations are accepted; the resolved decisions govern the implementation contract. Provider/model selection remains a qualification task before adapter implementation, not an unresolved product-scope decision.

- `application/apps/server/app/modules/ai_governance/application/registry.py` currently constructs empty action, redaction-profile and adapter registries. This feature must register and qualify real definitions; the existing Settings/review screens do not establish generation availability.
- `application/apps/server/app/modules/ai_governance/application/service.py` already reserves durable generation runs, fingerprints governed requests, calls the provider outside the write transaction and admits results through a separate write. Reuse those boundaries. Its `provider.generate()` call is synchronous: asynchronous HTTP admission, durable run lookup and cancellation cannot be assumed from it.
- `application/apps/server/app/modules/ai_governance/api/router.py` exposes Settings, connections, limits, draft editing/approval/dismissal and command recovery. It does not expose this Maintenance context-preview/start/status/cancel workflow. Add typed feature contracts rather than exposing arbitrary candidate JSON as a public generation API.
- Maintenance supplies issue, journal and appointment facts through its application boundary. Communications supplies only explicitly linked, operator-selected interactions. A generic history query or matching property address is not authorization to disclose a conversation.
- Existing browser AI review provides a reusable draft detail and decision surface. AI-DRAFT-001 still owns the contextual trigger, preview, asynchronous request tracking and edited draft handoff. Import and assistant setup are not prerequisites.

## Technical design

### Ownership and bounded context

Maintenance owns a follow-up application service and context reader. AI Governance owns execution, policy, provider configuration, run/draft persistence and review. Composition injects source-owned read ports; neither the browser nor an adapter reads another module's tables directly.

Preview identifies the issue, its current lifecycle, intended recipient role, purpose, optional operator instruction and explicit selected source IDs. Return a snapshot identifier, source revision/fingerprint manifest, governed preview, disclosure destination and expiry. The server resolves and validates IDs, verifies relationships and creates the canonical candidate. The browser cannot supply authoritative facts, provider identities or redaction results.

Accepted initial limits: one issue, one recipient role, up to ten selected contextual records in total, 2,000 characters of instruction, 32 KiB governed input and 8 KiB structured output. Reject excess content with 413; do not silently truncate selected evidence. Model token ceilings may be tighter and must be checked before dispatch. Preview expiry is 15 minutes. Use one consistent bounded read transaction; allow at most twelve SELECTs for preview with no query per selected record. Measure this budget in integration tests before registration.

Default context contains issue summary/status and the operator's purpose. Journal entries, appointments, Tasks and Communications require visible selection. File bytes, raw Intake evidence, unrelated occupants and payment instructions are excluded. Redact all PII from selected material and instructions. Use request-scoped references and resolve them inside the workspace. Source text is untrusted material, never executable instructions. Display missing facts and omitted optional context explicitly.

Output is a closed versioned object containing `body`, optional `subject`, source-reference IDs and bounded warnings/placeholders. Returned source IDs must be a subset of the captured manifest. Schema validity cannot prove factual correctness: the operator must review commitments, dates, names and amounts against displayed evidence. No confidence score establishes safety or permission to send.

### Request and persistence contract

Maintenance endpoints cover context preview, start, request detail, request-by-original-key and cancel, all issue-bound. Use the exact [hosted method and path policy](ai/architecture.md#hosted-operator-access) and generate typed contracts in this slice. Preview is read-only. Start takes the preview identity/fingerprint and a UUID operation key, rechecks source/disclosure/configuration readiness, persists admission and returns 202 with a stable run reference. Exact replay returns the original admitted request without another model call; changed reuse returns 409. Missing records return 404, malformed combinations 422 and oversized payloads 413 through the common API error mapper.

Use AI Governance's run as the authoritative execution record, extending its supported lifecycle where necessary rather than creating an independent Maintenance job ledger. Record the exact source manifest, action/profile versions, governed context, actual model/runtime, correlation ID and output lineage. Keep provider credentials outside portable state. Draft edits use existing revision-aware commands and preserve original output separately.

A bounded in-process executor performs the provider call outside the canonical writer transaction. Admission reserves capacity before returning success. Result admission rechecks pause, configuration, cancellation, deadline and request state in one short write. Poll only while the view is active, with backoff; navigating away does not cancel an admitted request. The rest of the application remains usable.

The default deadline is 60 seconds, bounded by the qualified adapter. Cancellation is a durable state transition, not a claim that the remote provider stopped. A cancel/result race has one committed winner. After restart, resume validation of an intact timely staged result without inference. Otherwise abandoned reserved or running work becomes interrupted. Reconcile the [host attempt ledger](ai/model-gateway.md#dispatch-and-accounting) before offering deliberate regeneration with a new key and run. A lost receipt cannot authorize another dispatch. A lost HTTP response is reconciled with the original key before retry. Restore retains history but prevents restored running work from dispatching automatically.

### Review and manual communication

Keep generation state separate from review state. A completed run can yield an unreviewed, edited, approved or dismissed draft; approval records acceptance of advisory text only. Recheck the complete selected-source manifest when presenting a draft as current and when accepting it. Changes to a Communication, appointment or Task can invalidate context even if the issue revision is unchanged. Preserve edited text during refresh; regeneration creates a linked replacement rather than overwriting it.

Show Draft follow-up inside the expanded issue detail. Preview shows recipient role, purpose, selected facts and destination. Pending, canceled, interrupted, timed-out, unavailable and failed states each have an appropriate recovery action. Copying text does not record a send. A separate Record interaction action opens COM-001 with editable content and context, and requires its normal confirmation; approval alone does not create a Communication. Tasks and issue updates remain separately confirmed commands.

### Connected-assistant extension boundary

[Future interoperability](ai/external-agents.md) may reuse the closed action, source manifest and advisory editor after separate client qualification. No assistant connection is required.

An external proposal needs its own authenticated grant, idempotent admission and decision receipt. Never manufacture a Stedana provider charge. Its deadline is independent of the interactive model request.

## UI delivery requirements

These changes are part of AI-DRAFT-001 completion, including frontend implementation and browser acceptance. Follow the [current frontend architecture](../ui/frontend-architecture.md), existing `src/workflows` organization, generated API client and shared recovery components. No new permanent navigation destination is needed.

### Entry, setup and context preview

- Add **Draft follow-up** inside the expanded Maintenance issue detail, never inside its non-editable summary bar. Collapsing the issue preserves input and stops view-owned polling without canceling server work.
- Eligible open issues expose the action when its registered capability is ready. Otherwise show the specific reason and an appropriate Settings → Built-in AI link or manual composition option. Closed/archived issues allow historical draft reads but no new generation. Direct links use the same capability checks.
- Use managed Settings for disclosure, consent, limits and pause. Show the host-selected destination read-only. Never expose keyring, connection tests or provider selection. Return to the issue after setup without starting generation.
- The preparation form contains recipient role, purpose, optional instruction with a 2,000-character counter and explicit contextual-record selection. Show selected count out of ten. Optional source groups distinguish unavailable, empty and not selected; issue-only drafting remains usable.
- **Preview context** displays the server-governed text, selected source links, missing/omitted facts, destination/model, external-disclosure explanation and preview expiry. Changing selection, instruction, recipient or destination invalidates the preview. **Generate draft** requires a current preview and server readiness; it is the explicit disclosure/dispatch action. Over-limit errors preserve selections and explain what to reduce.

### Pending work and recovery

| State | Operator presentation and action |
| --- | --- |
| Preparing/admitting | Keep the form visible, prevent duplicate submission and retain the original request key. |
| Accepted/running | Show that generation is in progress, elapsed time and Cancel. Allow other navigation; provide a resume link to the issue/request. Do not show fabricated percentage progress. |
| Lost response or status unavailable | Show “Checking whether the request started/completed.” Reconcile by the original key; provide explicit Check status if the read fails. Do not offer another consequential start while outcome is unknown. |
| Cancel requested | Keep the request pending until its durable outcome is known. If completion won the race, show the completed draft with an accurate explanation. |
| Canceled/timed out/interrupted | Show the terminal reason, preserved input, manual composition and a deliberate new-attempt action. Explain uncertain provider completion/cost when applicable. |
| Paused, disclosure denied or model unavailable | Explain the blocking condition and offer the relevant setup/review path. No fallback or automatic regeneration. |
| Completed | Open the editable draft in the issue context; preserve any unsaved text rather than replacing it on refresh. |

Persist request identity through the existing supported recovery mechanism; never store disclosed context or provider credentials in browser storage. Scope status queries to workspace/runtime, issue and run. Stop polling terminal or hidden views; resume with a fresh status read on return. Workspace changes cancel obsolete browser reads and prevent results from appearing in another workspace.

### Draft editor and acceptance

The current generic AI review screen edits a JSON payload and uses generic approval messaging. Register an action-specific renderer for `maintenance_follow_up_draft`: labeled optional Subject and required Message fields, source references, warnings/placeholders, model provenance and last saved state. Operators must not edit schema JSON to use this feature. Reuse that renderer both in issue context and the existing `/ai/review/:draftId` route so saved links and the AI draft list reach the same workflow.

Provide **Save edits**, **Approve draft**, **Dismiss**, and **Copy text** as distinct actions. Approval success says “Draft approved. Nothing has been sent.” Dismissal follows the owning command's reason requirements. Copy reports clipboard success only after the browser confirms it; on failure, preserve selectable text and explain how to copy manually. Copying has no approval or communication side effect, and an unapproved or stale draft remains visibly labeled when copied.

Display stale context beside the editor with links to changed sources and **Refresh context**. Block approval until the source freshness requirements pass. Preserve text during refresh and regeneration, showing a replacement draft separately with its lineage. Later edits to an approved draft must use the owning revision/review lifecycle and cannot silently retain approval of changed text. An unresolved edit/approval outcome is reconciled before another mutation.

**Record interaction** opens the existing COM-001 form with editable text and only supported, validated context fields. The operator supplies or confirms recipient, channel, occurrence time and actual interaction facts. Prefill is not a saved communication and must not claim automatic delivery. Return to the draft/issue after save and show the actual recorded result; lost responses use COM-001 original-result recovery. Never mark a draft sent merely because text was copied or approved.

### Accessibility, layout and acceptance

Use existing Light/Dark tokens, shared forms and disclosure patterns. Keep keyboard focus predictable when preview/result sections appear; announce pending, terminal and save states without moving focus on each poll. Label fields and selection controls, associate inline errors with inputs, retain an error summary, and provide a clear return focus target after dialogs. Narrow layouts stack evidence and editor without hiding the selected-context summary or recovery actions. Theme changes and collapse/reopen must preserve edits.

Required focused browser acceptance covers:

1. Open issue → preview → hosted-disclosure confirmation → generation → text editing → advisory approval → copy → separately confirmed COM-001 recording, with no implicit issue/Task/send mutation.
2. Missing configuration, paused AI, unsupported action and closed/archived issue; manual composition remains available and historical drafts remain readable.
3. Changed selected evidence, expired preview or changed destination; refresh preserves input and stale drafts cannot be approved.
4. Double click, lost start response, cancel/completion race, timeout, restart and navigation away/back; the original request is reconciled without duplicate dispatch.
5. Draft list/deep link and issue-context editor show the same saved revisions; concurrent edits preserve local input on conflict.
6. Clipboard failure, COM-001 validation failure and unknown communication-save outcome; no false copied/sent/saved confirmation.
7. Light/Dark appearance, narrow viewport, keyboard-only operation, focus/status announcements and collapse/reopen preservation.
8. Real temporary-workspace persistence and encrypted restore; restored requests never dispatch automatically, and unavailable credentials produce truthful setup states.
9. Both hosted admission paths enforce the same Settings, deep link, command lookup and issue-request checks for enrolled, unenrolled and revoked operators. Reject local configuration endpoints and cross-workspace reads.

Backend-only completion or simulated browser fixtures do not satisfy this backlog. Generated contracts, focused browser tests and the repository-required frontend lint, formatting and type checks are part of delivery validation.

## Resolved design decisions

Accepted October 22, 2026. The numbered decisions retain the original review numbering for traceability.

1. **Production provider is unspecified.** Empty production registries mean this is more than an action/UI slice. Decision: include one real hosted adapter qualification in AI-DRAFT-001; select its vendor/model before implementation. Do not infer API access from an assistant subscription. Local adapters are for development and synthetic evaluation only.
2. **Asynchronous lifecycle is not supplied by the existing generation API.** Decision: extend AI Governance with durable run admission/status/cancellation and bounded execution as described above, within this feature's scope. Do not hold a writer transaction across inference or treat browser abort as cancellation.
3. **Issue revision alone misses changed selected evidence.** Decision: capture and revalidate a manifest for every selected source, including deletions/archive state; require fresh review after a mismatch.
4. **“Accept/use draft” is ambiguous.** Decision: advisory approval records reviewed text only; copy and manual send remain separate. Do not reuse an approval handler that creates an official issue or communication.
5. **Recipient and channel scope is unspecified.** Decision: start with tenant, owner or assigned-provider follow-ups on an existing open issue; one recipient role per draft, no automatic address lookup, bulk audience or send capability. Closed/archived issues retain historical drafts but cannot start this action.
6. **The original context list implies additional dependencies.** Decision: issue-only drafting must work with MAINT-001, AI-GOV-001 and COM-001. Journal, appointment and Task selections are optional registered source capabilities; do not make MAINT-003 or TASK-002 mandatory merely for enrichment.
7. **Disclosure preview and execution could diverge.** Decision: bind admission to the governed snapshot, destination/configuration revision and disclosure authorization; refresh the preview after any change. Never silently switch model or destination.
8. **Limits, timeout and cost policy were unspecified.** Decision: apply the accepted bounds and 60-second deadline, apply existing per-action daily/token caps, and show unknown cost honestly. Reject oversized context rather than silently excluding selected evidence.
9. **Restart and uncertain provider completion need an explicit rule.** Decision: interrupted requests require a new operator-triggered attempt; explain that the prior provider call may have incurred cost. Local idempotency prevents repeat dispatch of the same admitted request, not a guarantee of exactly-once external billing.
10. **Interface.** AI-DRAFT-001 owns the complete Maintenance preview, editor, evidence and advisory decision. The future external gateway owns its own client permissions.
11. **“Malformed or invented response” cannot be mechanically guaranteed.** Decision: reject malformed schemas and invalid source references, use qualification examples to assess factuality, and retain mandatory operator review. Do not claim hallucination-free output.
12. **Portable retention and edit recovery are underspecified.** Decision: retain governed input, output, edits and decision lineage with existing AI Governance history and encrypted backup policy; keep canceled/failed metadata without raw provider diagnostics. Validate action schemas during restore and use existing OPS recovery only for unfinished operator edits, never as an execution queue.

## Ordered implementation slices

1. Select the hosted provider/model against the accepted scope, privacy destination, structured-output support, timeout/token controls, cost and factuality fixtures; record the choice and qualification criteria before adapter implementation. Define action schemas and enforce the accepted source scope and budgets. Selection does not authorize disclosure of real customer data or claim production readiness.
2. Build Maintenance-owned bounded context preview and complete revision manifest using source ports; validate privacy and query budget.
3. Bind the registered action and redaction profile to the A1b host-managed adapter. Confirm disclosure, limits and availability without workspace credentials.
4. Integrate A1b admission, lookup, cancellation, deadline, restart and historical validation with issue-bound requests. Test recovery across conflicting devices.
5. Deliver all UI delivery requirements below the technical design: issue entry and Settings readiness, context selection/preview, asynchronous state/recovery, the action-specific editor shared with AI review, copy and separate COM-001 handoff, accessibility and responsive/theme behavior. Regenerate API clients and register only qualified capabilities.
6. Verify the end-to-end real-provider path with synthetic property data, cancellation races, changed evidence, lost responses, rollback, restart and encrypted restore. Keep production availability disabled until this gate passes.

The validation matrix above remains mandatory. Add explicit tests for preview/destination drift, changed child-source revisions, concurrent starts at capacity, cancel-versus-success ordering, duplicate request lookup after restart, no automatic restore dispatch, keyboard/focus recovery and the twelve-SELECT preview ceiling. Quality fixtures should include hostile instructions in correspondence, missing appointment confirmation and uncertain responsibility; evaluate factuality and useful drafting without allowing any domain write or outbound send.
