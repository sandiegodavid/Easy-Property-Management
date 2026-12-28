# Model execution and routing

[Runtime](runtime-and-execution.md) · [Evaluation](evaluation-and-release.md) · [Metering](observability-and-economics.md)

Use official SDKs behind one narrow adapter interface. Benchmark Google Gemini and OpenAI on identical synthetic cases. Add Claude to the comparison only for an unmet quality need. Qualify one paid provider first, with one economical model and at most one advanced model. No customer keys or model picker. Show the authorized provider, purposes and processing terms in Settings and the actual runtime in audit.

```mermaid
flowchart LR
  T[Task] --> D{Deterministic answer?}
  D -->|Yes| A[Authorized result]
  D -->|No| C[Bound context, redact and authorize]
  C --> G[Host identity and spend reservation]
  G --> P[Qualified provider]
  P --> V[Validate result and evidence]
  V -->|Supported| A
  V -->|Missing facts| H[Human clarification]
  V -->|Eligible ambiguity| E[Separate governed advanced run]
  E --> F[Validate once or abstain]
```

## Contract

The workspace registers a closed action, versions its input schema, prompt, allowed evidence, output schema, validator, disclosure profile, eligible provider/model pairs and limits. Keep task files and digests beside release-owned definitions. Change through review, offline tests, live qualification and rollback. No editable production prompt console.

Use `maintenance_follow_up_draft` throughout the first registration, evaluation manifest, renderer, run and receipts. Dispatch resolves a current qualified definition by action and release. History resolves an immutable definition ID and digest covering action, input/output schemas, prompt, validator, disclosure/redaction, route and allowed runtime provenance. Ship a read-only validation catalog for every retained definition. Validate stored representations and lineage against that catalog without loading a retired adapter, secret or live connection. A historical entry cannot authorize generation or approval.

| Direction | Fields |
|---|---|
| Request | operation, execution, run and attempt IDs, task/version, prompt digest, schema and routing versions, qualified selection, redaction profile, host-bound workspace assignment and incarnation, restore epoch, grant and cancellation revisions, claim ID/generation and expiry, immutable definition ID, bounded redacted input, context/output limits, deadline and correlation |
| Receipt | IDs, requested and actual provider/model/version, adapter version, provider request ID, timestamps, billed usage categories, finish reason, typed outcome and accounting status |
| Result | Schema-constrained task payload, supporting opaque references, uncertainty, omissions and typed errors. Even prose drafts return structured fields |

The gateway independently authenticates host assignment and caller, verifies qualification, authorization generation and current budget against release configuration. Reject arbitrary endpoints, overrides, raw credentials and increased limits. Keep provider-specific details inside adapters. Record every attempt before transport. Return content only to the originating authorized workspace. Keep source selection, business validation and human review there. An identity mismatch or unverifiable runtime outside the qualified policy blocks result use.

## Dispatch and accounting

The host gateway owns a durable **attempt ledger** independent of workspace snapshots. Key it by deployment, workspace, operation, run and attempt, bind the immutable request digest and generations, and index by operation for reconciliation across restore. Store no prompt or result text. A repeated submission returns status only. Reject changed reuse. The authenticated workspace can look up a specific attempt or enumerate its operation's receipts under current assignment, including prior incarnations for settlement only.

1. **Reserved.** Atomically record the attempt and reserve worst-case cost against all budgets. Queue admission does not authorize transport. The host's dispatch authority tracks current assignment, incarnation, restore epoch, active grant, cancellation revision and leased claim generation. Publish a claim only after local claim commit. Require authenticated registration and monotonic replacement. Missing or conflicting authority blocks sending. For interactive work A1b issues a bounded execution claim at admission. Scheduled work uses A2a job claims.
2. **Sending.** Prepare the transport first. Under the [workspace interlock](runtime-and-execution.md#authority-without-a-browser), compare the entire fence, claim expiry, deadline, release, grant scope, audit receipt and budget immediately before the actual outbound write. Persist sending before handing bytes to transport. Hold the fence through non-deferred send initiation, never across response wait or inside a workspace write. No hidden queue or SDK retry after this check. Cancellation, replacement, revocation and restore invalidate authority under that same lock before acknowledging the fence. If they win, seal the attempt never sent. If transport wins, suppress obsolete results and settle independently. Apply the send fence to mailbox requests too.
3. **Settlement.** Only the gateway can close an unsent reservation, settle confirmed usage once, or hold an uncertain charge pending reconciliation. Lookup after a crash can atomically close reserved work or create a never-sent tombstone for a never-registered attempt under the fence, preventing delayed arrival. Require intact authoritative ledger coverage. Missing history, an unavailable ledger or a crash after marking sending without proof of outcome means unknown. Block further sends on uncertain ledger integrity. Recover by host receipt or provider reconciliation. Never release a reservation solely because a local receipt is missing.

## Route by evidence

| Task | Route |
|---|---|
| Known terms, entity eligibility, schedules, monetary comparisons | Deterministic |
| Classification, routine extraction, contextual prose | Economical candidate |
| Complex supported interpretation across amendments | Advanced directly if qualified |
| Missing pages, unresolved precedence, ambiguous identity or missing permission | Ask the operator or decline |
| Possible emergency | Surface immediately without waiting for inference |

Use independently measured accuracy by class, match uniqueness, explicit evidence, completeness, consistency and ambiguity. A model score alone grants nothing. Explain uncertainty in words. Compare economical-only, advanced-only, conditional escalation and deterministic task selection on paired holdout cases. Require useful savings or quality gains at equivalent safety. Keep one model if it suffices.

Escalate only for resolvable reasoning complexity. One separately authorized advanced run at most, with its own budget, disclosure and provenance. Never silently substitute provider or switch from a local experiment to cloud. Use a qualified repair attempt at most once for a malformed response within the total execution budget. Validate schema, supporting facts, domain references, recipient, identifiers and commitments after every attempt. Prefer deterministic checks over a second opinion. Defer double inference unless measured material errors warrant it.

## Failure policy

For verified retryable failures allow at most three total transport attempts per logical inference, including repair, bounded by the shared workflow deadline and cost ceiling. Apply [jitter and uncertain-outcome rules](runtime-and-execution.md). Throttle by workspace, workflow, provider and deployment. A sustained outage opens a provider-specific circuit, defers work and exposes the oldest delayed item. After cooldown allow one bounded probe under current policy, close on verified health or reopen with jitter. Credential failures require intervention. Never convert a refusal, unsupported modality or safety violation into an automatic prompt workaround.

For unpinned model aliases, track actual revision where available and require drift checks and synthetic canaries. Never stream unvalidated tokens. Background progress reports only completed or actually running stages. Preserve input and manual alternatives when blocked.

**Effort** spans the experiment and phase 1. No general agent framework, model-directed tools, cross-workspace caches, fine-tuning, managed routing platform or explicit provider caching at launch. Consider batch APIs only for separately authorized, nonurgent workloads.
