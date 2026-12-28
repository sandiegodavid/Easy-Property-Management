# Runtime, receipts and recovery

[System](architecture.md) · [Intake](maintenance-intake.md) · [Workspace persistence](../../platform/persistence.md)

The API returns a durable operation identity quickly. The UI can leave and resume. A supervised scheduler runs only after the hosted workspace obtains its validated writer lock, restore clearance and current grants. Extend the non-hosted-only startup path in [bootstrap](../../../application/apps/server/app/bootstrap/api.py#L552). Reconcile stranded AI runs before accepting new claims. A degraded or fenced workspace never dispatches work.

```mermaid
sequenceDiagram
  participant S as Owning service
  participant W as Workspace SQLite
  participant J as Executor
  participant G as Host gateway
  participant H as Operator
  S->>W: Commit event and due work together
  J->>W: Claim generation, snapshot and reserve
  J->>G: Authorized request outside transaction
  G-->>J: Result and attempt receipt
  J->>W: Check fences and record staged result receipt
  J->>W: Validate and promote eligible items
  W-->>H: Needs action
  H->>S: Confirm exact proposal revision and effects
  S->>W: Commit consequence, decision, audit and acknowledgement
```

## Logical records

Reuse existing operation, run, draft and receipt identities. These contracts specify semantics, not new tables per concept.

| Record | Required information |
|---|---|
| Source event | Stable source identity, observed revision, occurrence and capture times, scope and coverage receipt |
| Workflow | ID, task type/version, subject, trigger, source manifest, authorization and restore generations, correlation ID |
| Job | ID, workflow, closed handler kind, subject reference, dedupe key, priority, due instant, deadline, status, attempts, lease expiry, claim generation, sanitized error, creation and completion |
| Inference | Governed run, attempt IDs, immutable definition ID, input fingerprint, result ID and retention class, actual provider provenance, dispatch status, usage, validated outcome or failure |
| Proposal | ID, item, version, permitted action, evidence manifest, proposed fields and warnings, superseded ID, decision and actor |
| Command | Stable operator intent key, canonical payload digest, expected revisions, selected effects, result IDs and immutable original receipt |
| Acknowledgement | Producer and scoped key, correlation, accepted/pending/rejected reason, decision receipt and outcome reference. A technical acknowledgement never claims approval |

Scope uniqueness by workspace, producer, operation and stable key. Same key and same payload recover the original receipt or pending state before new validation. Changed reuse conflicts. Authenticate current access even for replay. Distinct attempts can incur cost, never duplicate a committed consequence. Index due work by state, priority and deadline, claims by expiry, source and command keys uniquely. Jobs reference records instead of copying sensitive payloads.

## Authority without a browser

A1b (interactive continuation) and A2a (scheduled work) install a service actor and guarded workspace mutation scope explicitly. The HTTP actor ends with the request. The service actor binds authenticated workload identity, workspace, operator assignment and incarnation, restore epoch, purpose, capability and grant revision, workflow, claim generation and expiry. Preserve the initiating operator separately. Logout ends UI access but leaves authorized monitoring running. No session cookie, impersonation, approval, grant change, domain command or outbound communication authority.

Allow only the handler's enumerated writes, such as capture and cursor, result and proposed items, reminders due, audit and accounting. Reserve storage, scratch space and worker capacity for the bounded operation. Release or reconcile on commit, rollback or abandoned claim. The gateway alone reserves inference cost. Deny missing actor, reservation, live authority or guard even when the process holds the writer lock.

For the single-host pilot, serialize authority changes and guarded commits with a host-owned per-workspace interlock shared across processes. Under it, compare current assignment, incarnation, restore status, entitlement, grant and cancellation generations against authoritative host state, then verify the local claim owner, generation, expiry, subject and permitted write set in the same immediate transaction. Recheck before commit and hold the interlock through commit. Use a single lock order for participating HTTP commands, jobs and restore. Acquire host authority before opening the workspace writer transaction. Never upgrade to the host lock from a workspace write. Use local host authority state updated under that lock. Fail closed if freshness cannot be established. Check claim acquisition against the queued job version and prior lease, then require the newly issued claim on subsequent writes. Replace or revoke host claim authority before a successor works. A crash between fencing and local claim publication leaves work paused for reconciliation. Audit service actions separately from operator decisions.

## Claim and completion

1. Persist event and required work in the owning transaction. Schedule from confirmed facts. Periodically reconcile missing jobs and expired claims against current obligations.
2. Atomically claim eligible queued or retry-due work with a fresh generation and bounded lease. Use a bounded interactive lane and initially one background inference per workspace. Prioritize capture, possible emergencies and interactive work, then routine tasks, then historical jobs. Reserve capacity for capture, age waiting work and enforce host fairness.
3. Recheck actor, account, source, qualification, authorization, plan and budgets at acceptance and immediately before dispatch. Commit sensitive-read and disclosure audit before release. Never hold SQLite writes across network calls. Isolate blocking SDK calls and constrain parsing subprocesses.
4. Accept completion only for the current claim, restore generation, request, deadline and applicable permissions. Persist run result independently of proposal validation. Reject stale input or changed evidence, label existing drafts outdated and retain edits. Cancellation stops acceptance of late results, without assuming remote cancellation.
5. A human decision revalidates all selected effects and revisions under the domain transaction. Concurrent approvals converge on one immutable outcome. A conflicting edit returns a refreshable conflict. Reconciliation looks up the original command before issuing anything new.

## Result retention and promotion

A1b removes the requirement that every successful run have exactly one draft. Replace uniqueness on run ID alone with the item binding below. A run records execution separately from its result. A result moves from **received** through validation to **rejected**, **private answer**, **awaiting admission** or **admitted**. Track payload availability independently as staged, retained or purged. A rejected result cannot produce drafts. A successful private answer or validated empty classification can have zero drafts. Keep failed or empty classification visible. A1d permits exactly one advisory draft per successful follow-up. A2b supports multiple independent problems.

1. The workspace writes encrypted temporary bytes to a workspace-specific store outside the business database, journals, backups and exports. Publish the opaque locator and integrity digest only after durable staging. Sweep unreferenced objects after crashes. Never put temporary inputs into `governed_input_json`, operation responses or audit. Private questions and answers stay in their own expiring store. Apply [retention limits](security-and-privacy.md#retention-defaults-for-qualification).
2. Validate once against pinned evidence and definition. Show staged candidates with stable item references. For already admitted sources, or after the operator admits exact staged evidence, commit permitted context, validated output, result manifest and all initial drafts together. Use unique (run, result, item) bindings and one live draft per item. Later regrouping records successor lineage. Decide siblings independently. No provisional official effect.
3. Replay returns the original ordered manifest including zero or many IDs, with current availability and links to authorized decision receipts. A durably staged result awaiting validation resumes without another call if still timely and authorized. After expiry replay returns metadata only. Purge removes temporary content and locators, retaining only scoped IDs, keyed fingerprints, versions, times, state, item references, accounting and audit reasons. Missing bytes before admission produce an explicit recovery exception. Never infer approval, recreate text or dispatch on replay.

## Restart and failure matrix

A1b replaces blanket startup failure of reserved/running managed runs with reconciliation. One operation key identifies one user intent or scheduled event. One governed run per model stage, one new attempt ID per permitted transport send. Persist the ID before handoff. The [host attempt ledger](model-gateway.md#dispatch-and-accounting) decides whether dispatch was possible. Exact replay is lookup only.

Interactive work with no durable result after restart becomes interrupted, including reserved work. Fence outstanding attempts and reconcile spend. Only a deliberate new operation key starts a new run. On restart fence old send authority before recovery. Validation of a previously accepted result uses a fresh local claim with no send permission. Background work can reclaim the same operation and nonterminal run after closing the previous claim and proving retry eligibility. Keep original deadline, total attempt count and spend across claims. Never revive a terminal run. A new authorized reprocessing request links its predecessor.

| Last durable fact | Recovery and visible state |
|---|---|
| Queued or expired background claim | Fence and query the old attempt. Only a sealed never-sent or verified retryable failure permits another bounded attempt under a new claim |
| Possibly sent, lost response or ledger unavailable | Show uncertain, reconcile host and provider receipts, retain conservative charge. No automatic redispatch. Explicit new work requires fresh authority and awareness of possible duplicate cost |
| Result retained before interruption | Resume local validation without inference if still authorized, timely and intact. Otherwise report stale, expired or unavailable |
| Proposals admitted | Recover the complete original item manifest and acknowledgement |
| Command response lost | Look up immutable domain receipt. Never retry a business mutation blindly |
| Lease lost, paused, grant expired or cancelled | Fence stale completion and show reason. Accounting may settle independently |
| Retry budget exhausted | Show manual review and eligible recovery actions. Keep source and oldest age visible |
| Audit, storage or scheduler unhealthy | Block unsafe work, emit health exception and preserve manual paths where safe |

Transport retry ownership sits in one layer per operation. Use bounded exponential backoff with randomized jitter on **every eligible automatic retry**, including mailbox sync, safe token refresh, jobs and recovery. Honor provider minimum delay before adding jitter and cap by deadline. No SDK retry multiplication. See [gateway](model-gateway.md).

## Restore, suspension and deletion

Before backup, protect admitted data under the existing [hosted recovery rules](../../hosting/design/mvp/recovery.md). Durable receipts and checkpoints survive. Isolate temporary unadmitted content and derived payloads outside ordinary snapshots, including journals and exports. A backup of the whole workspace database cannot satisfy this if that database holds staging payloads.

Before restore, close host admission, invalidate old dispatch permits, drain workspace workers and host queues including connector and gateway work, and rotate restore generation under the same fence. Require durable proof that no old attempt can still begin sending before switching bindings. Record already-sent work for host settlement and discard late content. If drain or fencing cannot be proven, keep the workspace fenced. Reconcile outstanding attempts from host history independently of restored local receipts. Reconcile fresh control-plane identity, live subscriptions, deletion directives and revoked grants before any disclosure or access. Purge forbidden restored content. Revalidate approvals, superseded jobs, external receipts and mailbox intervals. Re-fetch temporary sources only within active authorization. Missing post-backup work or unrecoverable content leaves a dated exception. Resume each proven-safe channel separately. Do not reconstruct secrets or infer a new authorization from restored settings.

Continuous monitoring requires reserved keep-warm capacity. Interactive-only workspaces may suspend. Drain or fence claims before suspension, record gaps and catch up on wake. Never simulate human activity. AI-only expiry stops new AI execution and rechecks pending work. Full workspace expiry also blocks approvals under [subscription rules](../../hosting/design/mvp/workspace-subscriptions.md). Keep recovery, permitted export and security operations available.

**Effort** is shared across phases 1–3. Defer distributed leases across application writers, dedicated workers and external queues. Extract only if measured contention or missed deadlines justify them.
