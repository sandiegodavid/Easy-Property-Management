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
  J->>W: Check fences, store result and stage proposal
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
| Inference | Governed run, attempt IDs, frozen input version, actual provider provenance, dispatch status, usage, validated outcome or failure |
| Proposal | ID, item, version, permitted action, evidence manifest, proposed fields and warnings, superseded ID, decision and actor |
| Command | Stable operator intent key, canonical payload digest, expected revisions, selected effects, result IDs and immutable original receipt |
| Acknowledgement | Producer and scoped key, correlation, accepted/pending/rejected reason, decision receipt and outcome reference. A technical acknowledgement never claims approval |

Scope uniqueness by workspace, producer, operation and stable key. Same key and same payload recover the original receipt or pending state before new validation. Changed reuse conflicts. Authenticate current access even for replay. Distinct attempts can incur cost, never duplicate a committed consequence. Index due work by state, priority and deadline, claims by expiry, source and command keys uniquely. Jobs reference records instead of copying sensitive payloads.

## Claim and completion

1. Persist event and required work in the owning transaction. Schedule from confirmed facts. Periodically reconcile missing jobs and expired claims against current obligations.
2. Atomically claim eligible queued or retry-due work with a fresh generation and bounded lease. Use a bounded interactive lane and initially one background inference per workspace. Prioritize capture, possible emergencies and interactive work, then routine tasks, then historical jobs. Reserve capacity for capture, age waiting work and enforce host fairness.
3. Recheck actor, account, source, qualification, authorization, plan and budgets at acceptance and immediately before dispatch. Commit sensitive-read and disclosure audit before release. Never hold SQLite writes across network calls. Isolate blocking SDK calls and constrain parsing subprocesses.
4. Accept completion only for the current claim, restore generation, request, deadline and applicable permissions. Persist run result independently of proposal validation. Reject stale input or changed evidence, label existing drafts outdated and retain edits. Cancellation stops acceptance of late results, without assuming remote cancellation.
5. A human decision revalidates all selected effects and revisions under the domain transaction. Concurrent approvals converge on one immutable outcome. A conflicting edit returns a refreshable conflict. Reconciliation looks up the original command before issuing anything new.

## Restart and failure matrix

| Last durable fact | Recovery and visible state |
|---|---|
| Queued or expired undispatched claim | Resume or reclaim with a new generation. Release unused reservations only after confirming no dispatch |
| Dispatch started with no trustworthy response | Show uncertain, reconcile provider receipt where possible, retain conservative charge. A fresh bounded inference needs policy permission and a new attempt. Never replay an uncertain credential change or probe |
| Result retained | Resume validation without inference |
| Proposal already admitted | Recover same proposal and acknowledgement |
| Command response lost | Look up immutable domain receipt. Never retry a business mutation blindly |
| Lease lost, paused, grant expired or cancelled | Fence stale completion and show reason. Accounting may settle independently |
| Retry budget exhausted | Show manual review and eligible recovery actions. Keep source and oldest age visible |
| Audit, storage or scheduler unhealthy | Block unsafe work, emit health exception and preserve manual paths where safe |

Transport retry ownership sits in one layer per operation. Use bounded exponential backoff with randomized jitter on **every eligible automatic retry**, including mailbox sync, safe token refresh, jobs and recovery. Honor provider minimum delay before adding jitter and cap by deadline. No SDK retry multiplication. See [gateway](model-gateway.md).

## Restore, suspension and deletion

Before backup, protect admitted data under the existing [hosted recovery rules](../../hosting/design/mvp/recovery.md). Durable receipts and checkpoints survive. Isolate temporary unadmitted content and derived payloads outside ordinary snapshots, including journals and exports. A backup of the whole workspace database cannot satisfy this if that database holds staging payloads.

On restore, freeze claims and rotate restore generation. Reconcile fresh control-plane identity, live subscriptions, deletion directives and revoked grants before any disclosure or access. Purge forbidden restored content. Revalidate approvals, superseded jobs, external receipts and mailbox intervals. Re-fetch temporary sources only within active authorization. Missing post-backup work or unrecoverable content leaves a dated exception. Resume each proven-safe channel separately. Do not reconstruct secrets or infer a new authorization from restored settings.

Continuous monitoring requires reserved keep-warm capacity. Interactive-only workspaces may suspend. Drain or fence claims before suspension, record gaps and catch up on wake. Never simulate human activity. AI-only expiry stops new AI execution and rechecks pending work. Full workspace expiry also blocks approvals under [subscription rules](../../hosting/design/mvp/workspace-subscriptions.md). Keep recovery, permitted export and security operations available.

**Effort** is shared across phases 1–3. Defer distributed leases across application writers, dedicated workers and external queues. Extract only if measured contention or missed deadlines justify them.
