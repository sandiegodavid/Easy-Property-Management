# Operations and cost per outcome

[Runtime](runtime-and-execution.md) · [Pilot gates](delivery-plan.md) · [Hosted monitoring](../../hosting/operations/observability-and-budgets.md)

```mermaid
flowchart LR
  G[Gateway attempt] --> B[Reserve and settle usage]
  B --> A[Admin cost and budgets]
  W[Workspace workflow] --> H[Sanitized health]
  H --> A
  W --> L[Local decision metrics]
  L -->|Consented aggregates| P[Product evaluation]
  W --> S[Required security review]
```

HOSTED-001 owns production health, logs, alerts and budgets. Keep workspace evidence and decision audit, required security events, release evaluation artifacts and optional product analytics separate. Use OBS-001 privacy and measurement patterns. A reporting subset never represents all operators. No content, full prompts, party data or URLs in telemetry.

## Costs and safeguards

For each provider attempt persist workspace/operator pseudonym, workflow, task, run, attempt, correlation, config versions, escalation/retry reason, queue delay, provider and end-to-end times, input/output, reasoning and cache usage where reported, rate-card version, amount and confidence (reserved, estimated, confirmed or uncertain), and outcome. Include cancellations, timeouts and outputs rejected before application use. Count already-inclusive token categories once. Missing usage is unknown, never zero. Reconcile to provider invoices and retain unattributed residuals.

Use integer sub-cent units, versioned rates and atomic reservation of worst permitted cost against deployment → workspace → workflow → request. Settle actual usage and release verified surplus. Retain conservative reservations on unknown dispatch outcomes. Enforce independently of caller-supplied limits. Recheck plan and release authority on admission, dispatch and mutation. Pause affected inference at the ceiling. Continue authorized capture and manual review. Protect initial maintenance classification before urgency is known.

The [host attempt ledger](model-gateway.md#dispatch-and-accounting) owns reservations and settlement. Workspace records mirror receipts by attempt ID. Replayed receipts, job reclaim, restore and delayed invoice corrections reconcile the same entry. Count distinct attempts once, including failed validation. Preserve unresolved holds beyond routine pruning until reconciled. Rebuild totals from host entries before reopening dispatch after host recovery.

| Planning guardrail | Initial setting |
|---|---|
| Workspace inference | $10 monthly, $2 daily. Reserve 20% of each for intake. Warn at 75%, critical at 90%, stop at 100% |
| Deployment | Explicitly authorize before activation. Proposed monthly pilot inference $50, evaluations $25 and incremental infrastructure $25 |
| Hosting | Preserve existing $250/month before-credit monitoring. Combined planning envelope $350 excluding assessment and legal costs. No spending approval |
| Backfill | Estimate count, effort and cost first. Separately authorize exceptional allowances |

Compute paired cohort metrics over a stated period. Divide all attributable inference, failures, retries, escalations, OCR and processing costs by distinct emails inspected, relevant messages, approved proposals, documents extracted and supported answers respectively. Show separate denominators and zero-volume status. Track per active unit and workspace. For commercial cost include keep-warm capacity, connector service, annual verification allocation and recurring support. Reconcile shared allocations once. Report median and high-usage workspaces, before credits.

**Never price before measured cost.** Keep managed AI Operations and external access as separate future entitlements on top of unit plans. Pilot grants are explicit. Show assistance limits and pending work rather than tokens. Test contribution margin (net revenue less attributable variable and allocated operating costs divided by net revenue) ≥75% representative and ≥50% high usage within allowance. No unlimited expense exposure or inference charge for externally funded runs. Treat existing pricing hypotheses as unvalidated.

## What users see

Home and Settings show scope, last successful capture, last verified interval, oldest pending item and actionable exceptions separately. Never equate an empty queue with complete processing. Show healthy, processing, delayed, reconnect, paused or coverage uncertain. Offer manual review. Settings report shows period, messages reviewed, issues found, accepted without material edits, corrections and undecided age. No unverified accuracy claims.

Admin sees workspace health, mailbox gaps, queue ages, failures/retries, open incidents, active qualifications, consumption, forecasts, unit costs and P50/P95 with counts and dates. Permit scoped pause, eligible recovery and kill switches by deployment, provider, model, workflow, workspace, connection and capability. Outages open a circuit. Drift requires investigation. Missing qualification blocks activation. Critical failures follow [incident policy](security-and-privacy.md). No customer approval or raw prompt inspection.

Separate capture pause from inference pause. Provide **Pause everything** and revoke/disconnect. Explain if capture continues, invalidate outstanding work appropriately and never promise a remote computation stopped. No automatic resumption of revoked access.

| Provisional P95 objective | Time |
|---|---:|
| Structured lease lookup | <500 ms |
| Interactive draft / full-context answer | <8 s / <12 s |
| Short digital lease extraction | <30 s |
| Triage after capture / arrival to surfaced review | <60 s / <5 min |

Measure actual elapsed intervals separately from queue and provider time. Show real progress, let operators navigate away and return, and avoid streaming unvalidated output. Report breaches and delayed or missing results alongside successes. These are objectives, not guarantees.

**Effort** included in phases 1–3. No new telemetry vendor or standalone dashboard.
