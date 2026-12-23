# Shared notification service and rent notice delivery plan

Under the [subscription contract](../hosting/design/mvp/workspace-subscriptions.md), basic email is included on active commercial tiers and qualified trials. Check channel availability, permissions and effective entitlement at dispatch. SMS needs a separately authorized allocation. No automatic overages. Preserve the draft and offer eligible email fallback when exhausted. Pilot 0 tests remain capture-only.


**Accepted design · all slices planned.** Stedana is the external product name. EPM is internal. This design owns hosted ingestion, dispatch, reconciliation and operational acceptance. The [rent notice contract](RENT_NOTICES_DESIGN.md) owns eligibility, billing behavior and operator/tenant workflows. Implementation follows the [hosted platform](../hosting/design/mvp/delivery-plan.md), [application architecture](../ARCHITECTURE.md) and [workspace schema catalog](../database/overview.md). Provider selection, registration, spending allowances and production queue settings require qualification.

## Architecture and ownership

Use one GCP region, colocated with hosted workspaces where practical. Run Cloud Run with zero minimum instances and bounded scaling. Use regional Firestore for durable shared records and separate regional Cloud Tasks queues for email and SMS. Both notice types use the same service. Use one qualified provider per channel initially. A single operator's private SQLite database remains authoritative for lease participation, contact, pause, ledger, exact sent communication and eligibility. Shared workers never open it directly.

```mermaid
flowchart LR
  W["Workspace nightly job"] --> O["Workspace SQLite outbox"]
  O --> I["Authenticated ingestion"]
  I --> F["Regional Firestore"]
  F --> P["Publisher and reconciler"]
  P --> E["Email queue"]
  P --> S["SMS queue"]
  E --> D["Authenticated dispatch"]
  S --> D
  D --> H["Hosted workspace dispatcher"]
  H --> W2["Workspace final send decision"]
  D --> V["Email or SMS provider"]
  V --> C["Signed callback ingress"]
  C --> F
  D --> F
  F --> R["Outcome push and cursor reconciliation"]
  R --> O2["Lease communication history"]
```

Workspaces submit complete envelopes with recipient and ready-to-send text. Cloud Tasks carries only opaque delivery identity and revision. Stedana publishes versioned templates; the workspace renders them. Ingestion reproduces the text from approved fields and rejects mismatches. Pin template and envelope versions independently. Support the formats of installed, supported workspace releases and show remaining consumers before retirement. New wording applies to new notices. Withdraw a defective template and regenerate affected pending occurrences.

## Durable records and transitions

| Owner and record | Identity and essential state |
| --- | --- |
| Workspace preferences and outbox | Tenant/lease preferences and evidence of verified destination, channel permissions, period pauses, business date, original occurrence ID, monotonic revision, payload digest, eligibility and receipt. Store SQL definitions under application/database during implementation. |
| Generation batch | Workspace, run kind, business date, batch ID, immutable close manifest of occurrence IDs/revisions, counts generated, suppressed, accepted, rejected and outstanding. Distinguish successful zero from missing summary. |
| Firestore delivery | Authenticated workspace, environment, occurrence ID, revision/digest, template version, approved fields, destination, rendered content, local date/zone, UTC window, batch, state and retention dates. Maintain workspace-scoped physical delivery links for shared recipients. |
| Provider attempt | Delivery, channel, immutable attempt ID/client reference, claim owner/expiry, submission-start marker, allowance reservation, provider ID, timestamps and outcome. Preserve distinct attempts across fallback. |
| Service operations | Versioned suppression scope, entitlement reference, usage period/reservations, incident pauses, restore holds, durable unmatched callbacks/tasks, outcome sequence, consumer cursor and audit. Index due/unpublished deliveries, overdue claims and unreconciled outcomes by workspace/channel/time. |

Use a stable pre-due key per workspace/lease/tenant/period/type and overdue key per workspace/lease/tenant/property-local day/type. Exclude amount, channel and destination from identity. Duplicate ID/revision/content returns the original receipt; conflicting content at the same revision is rejected. A higher revision replaces pending content. Cancellation prevents stale tasks from sending. Provider-accepted content is immutable. Tests and corrections have distinct identities.

1. **Ingest and close.** Authenticate the workspace, validate type, version, size and financial fields, then commit envelope and publication intent together. Acknowledge **Accepted** once durable. The service owns subsequent queue publication retries. Mark **Scheduled** only after successful task creation. Return individual failures including HTTP 413 for oversized envelopes. Never truncate amounts. Close a batch only when all manifest entries have durable outcomes. Release valid entries after volume checks. Missing close triggers reconciliation; a new eligible occurrence after close uses a supplemental submission.
2. **Guard volume and privacy.** Compare activation preview or recent volumes and current eligible population, allowing normal month-start peaks. Hold a workspace-specific spike or repeated destinations across unrelated leases before dispatch. An isolated bad destination holds only that delivery. Operator corrects/confirms private records; Admin sees masked evidence and resumes revised eligible work. No blanket override. Rate-limit malformed/conflicting submissions and excessive batches per workspace. Reserve capacity for pauses/cancels. Legitimate identical replays remain cheap.
3. **Dispatch.** Enforce per-workspace fairness, provider limits, current environment/channel/identity, current revision, pause, entitlement, cutoff and SMS allocation priority. Obtain provider capacity before asking the hosted dispatcher for a small batch of send/replace/cancel decisions. Resolve only registered workspace bindings. Final authorization binds occurrence, revision and channel for at most 60 seconds and expires at cutoff. Recheck changed contacts, payment/waiver, pause and lease eligibility. Check shared suppression immediately before submission. Fail closed when authorization or suppression is unavailable.
4. **Submit.** Claim transactionally; confirm ownership and durably mark submission started before calling the provider outside the transaction. An expired claim before submission can be reclaimed. After submission starts, reconcile first or reuse a provably still-valid provider idempotency key. Provider acceptance, delivery, definitive rejection and uncertainty are distinct. Acknowledge the task after a durable outcome or transfer to reconciliation. Transient pre-submission failure stays retryable within the window. Routine retry never repeats an ambiguous provider call.
5. **Fallback and reconcile.** Before eligible email fallback, prove the first channel never submitted or cannot deliver and obtain fresh authorization. For a known SMS outage, default grace is 30 minutes bounded by the remaining window. No fallback after an ambiguous send. Store authenticated callback events before acknowledgment, deduplicate, retain unmatched events until mapped, and apply history per attempt. Late events cannot erase stronger evidence or another channel’s success. Flag contradictions. Reconcile stalled records even after queue retry exhaustion. Missing delivery records produce an incident and zero sends.
6. **Return outcomes.** Persist before push; reconnecting workspaces import by durable cursor and record each communication once. Keep exact content centrally until workspace acknowledgment, then purge within seven days. Cap unacknowledged content at 30 days with advance alert. Retain minimal receipt/deduplication evidence at least through supported restore horizons. Logs and provider errors must exclude raw addresses, numbers, balances and message bodies. Admin traces by ID with masked diagnostics; operators retain their own detailed history.

## Access, operations and recovery

Provision a separately revocable workspace credential outside the portable DB/backups. Only authenticated ingestion/publishing and reconciliation roles enqueue. Use separate dispatch identity, fixed routes, signed public callback endpoint and IAM-protected worker. A submitted envelope cannot select a target URL, workspace or database. Isolate production and testing projects/resources, credentials and sender identities. Bind production authority to the enrolled hosted deployment. Copies, local installs and synthetic tests cannot inherit it.

Admin can pause one workspace, one channel or all outbound delivery with actor/time/reason. Accept envelopes during incident pauses; reject new requests and block pending sends when operator access is disabled. Resume current eligible occurrences only. A provider-authenticated STOP immediately blocks the applicable sender/destination across workspaces, even if tenant matching is pending. Route permanent bounces/complaints to the applicable suppression scope. Fail closed on SMS when suppression coverage is unknown. Keep an unresolved prior-day attempt distinct from today’s freshly authorized occurrence.

Admin monitors missing workspace summaries, per-workspace reconciliation counts, oldest eligible task nearing cutoff, provider unknowns, subscription mismatches, throttling, missed windows and segment usage. Count due notices using workspace summaries, with missing generation shown as unknown. Measure share submitted in the 9–10 a.m. target hour. Report submission separately from confirmed receipt. Group channel incidents. Offer scheduled submission and visible outcomes; publish measured performance before promising a delivery SLA.

On shared-store restore, pause submissions, reconcile the gap against workspace histories and providers, recover unmatched callbacks and rebuild suppressions separately. Resume unaffected channels/workspaces individually. On queue loss or misrouting, restore reviewed configuration, preview current eligible/expired/canceled/accepted/unknown counts and rebuild eligible unsubmitted tasks only. Verify repaired routing with a capture probe. Credentials, queues, template versions and worker revisions support workspace-scoped canaries and rollback with original occurrence IDs. Use one active region; after prolonged outages expire old occurrences at their original cutoff.

## Ordered implementation and acceptance

Each slice includes focused tests and a checkpoint in this plan during implementation. UI uses the [existing interaction and command patterns](../ui/frontend-architecture.md). Keep Free Pilot 0 and live tenant delivery disabled throughout synthetic qualification.

| Order | Deliverable | Acceptance gate |
| --- | --- | --- |
| 1 | **Contracts and storage.** Define versioned payloads, outcomes, stable IDs, revision transitions, workspace SQLite resources/dictionary and regional Firestore records, indexes and retention. | Schema constraints, money/date validation, rollback, concurrent duplicate requests, revision conflict, isolation and format compatibility across two workspace releases. |
| 2 | **Workspace generator.** Implement participation/period selection, posted Finance amounts, schedule, outbox, manifest, targeted payment events and catch-up on the actual nightly runner. | Assessment/backup failure and timeout independence; same-date restart; prepaid, full/partial/failed pending payments, fee-only, multiple periods, moves, shared contacts and DST. Verify bounded queries for a batch and no per-tenant ledger scan. |
| 3 | **Setup, lease and tenant UI.** Deliver activation preview, verification/preferences, plan/cap controls, pause/resume/skip, correction preview, limited tests and lease history projection with simulated delivery. | Keyboard/mobile workflows, two-device edits, separate roommate settings, opt-out, compulsory overdue channel limits, paid activation, downgrade/history, payment links with and without portal. |
| 4 | **Ingestion and infrastructure.** Provision isolated regional resources, identity, versioned templates, close/volume guard, receipt and publication reconciliation, and authenticated private workspace dispatcher. | Restart between commit and queue creation; 39 valid entries plus one rejected; conflicting/oversized/malformed requests; privacy hold, stale revisions, secure cancellation during throttle and misrouted staging/channel task. |
| 5 | **Delivery and billing.** Implement claim/fence, final check, suppression, adapters, atomic segment reservations, optional cap, overdue priority and conditional fallback. | Crash before/after provider acceptance; limited idempotency lifetime; STOP seconds before send; unknown subscription/block list; 4:59 authorization expires at 5; parallel last-segment claims, upgrade/downgrade, two-channel callbacks. |
| 6 | **Outcomes, Admin and recovery.** Add durable callbacks, cursor import, tracing, incident controls, admission of supplemental batches, correction ordering, retention, restore and queue-rebuild runbooks. | Offline workspace reconnect, early/duplicate callbacks, 30-day retention alert, restored workspace with missing payments, corrected amount vs subsequent payment, and wrong-recipient review. |
| 7 | **Capture qualification.** Exercise deployed topology with simulated paid workspaces, capture provider, real queue and synthetic content. Load-test month-start volumes and bounded latency/fairness. | $620 becomes $20 after payment; waiver cancels; duplicate produces one submission; offline workspace expires; A paused/credential rotated while B sends once. Restore four occurrences (delivered, ambiguous acceptance, unsent, canceled): only the eligible unsent item produces a new submission. Reconcile lost STOP coverage before reopening SMS. |
| 8 | **Paid canary and channel rollout.** Enable one enrolled paid workspace with explicit recipient allowlist after subscription enforcement passes; use a synthetic test for operator device probes. Independently qualify email and US-only SMS and run required hosted post-deploy smoke tests before expanding. | Measure actual delivery evidence, missed windows, provider failures and segment costs over a full rent cycle. Roll back worker/queue revision without duplicate sends. Meet the isolation drill before the second workspace. |

### Launch qualification owners

| Owner | Evidence required before enabling the relevant capability |
| --- | --- |
| Hosting/Ops | Nightly path verified on target host; access/restore drills, queue route probe, sustainable regional costs, scalable concurrency and retry settings. A throttled workspace does not make another healthy workspace miss its window. Follow the [post-deployment smoke gate](HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md). |
| Delivery integration | One provider per channel with authenticated callbacks, stable-reference lookup or documented unknown-outcome behavior. Qualify email bounce/complaint handling, US sender registration and destination reachability, recoverable SMS STOP history, actual segment billing and failed-attempt charges. A US property or +1 prefix alone does not establish SMS eligibility. |
| Product and operations | Stedana-controlled sending domain, verified operator reply/contact and portable sender/suppression/receipt exports where supported. Publish only qualified channels. Choose allowances from measured full-cycle cost before advertising them. Preserve paid-only production entitlement and the narrow historical correction exception. |

GCP references: [Cloud Tasks delivery model](https://docs.cloud.google.com/tasks/docs/dual-overview), [duplicate execution and ordering](https://docs.cloud.google.com/tasks/docs/common-pitfalls), [Cloud Run scaling](https://cloud.google.com/run/docs/about-instance-autoscaling), [Firestore transactions](https://firebase.google.com/docs/firestore/manage-data/transactions).
