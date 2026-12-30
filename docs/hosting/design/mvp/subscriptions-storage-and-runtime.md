# Subscriptions, storage and runtime behavior

[Hosted MVP design index](../HOSTED_MVP_DESIGN.md) · [Schema catalog](../../../database/overview.md)

Part of the accepted HOSTED-001 design. Requirements here do not establish implementation, deployment or qualification; Pilot 0 exceptions are in the [delivery plan](delivery-plan.md).

In this guide: [Subscription and storage workflows](#subscription-and-storage-workflows) · [Upgrades, downgrades and payment failures](#upgrades-downgrades-and-payment-failures) · [What storage means and how it is enforced](#what-storage-means-and-how-it-is-enforced) · [Physical sizing acceptance](#per-tier-physical-storage-sizing-acceptance) · [Operator account UI](#operator-account-ui) · [Idle workspaces, sessions and multiple devices](#idle-workspaces-sessions-and-multiple-devices)

## Subscription and storage workflows

<a id="6-subscription-and-storage-workflows"></a>

The [workspace subscription contract](workspace-subscriptions.md) owns the catalog, manual terms, usage, lifecycle and Operator/Admin flows. This guide covers later provider automation, infrastructure safeguards and runtime behavior.

### Upgrades, downgrades and payment failures

SUB-009 extends the manual assignment path. Verify Stripe signatures and current provider state. Show prorated charges before confirmation, validate prices, terms and tax configuration and reconcile even when the browser closes. A redirect cannot authorize a grant.

| Event | Required behavior |
| --- | --- |
| Online upgrade | Confirm payment and capacity, deliver through the existing policy operation and verify the effective assignment. |
| Upgrade failure | Preserve the last verified effective settings and retry/reconcile the original operation. Conclusively undelivered benefits require provider compensation and notice. Unknown outcomes require reconciliation before blindly refunding or reversing a change. |
| Scheduled downgrade | Check actual units at execution. If the target cannot fit, retain the current grant and reconcile terms with the customer without silently renewing the old charge. |
| Failed renewal | Retry and notify during seven days of grace for existing paid customers, then restrict access. No grace on failed initial checkout. |
| Cancellation | End renewal, preserve benefits through the paid period, then apply restricted access. Respect promised recovery retention. |

Reserve capacity before checkout where feasible, but reconcile delayed payment and
reservation expiry; do not overcommit or lose the charge if the browser closes.
Provider status, desired plan, last verified effective entitlement and operation state
are separate facts. Receipt/audit and observed revisions determine Applied, not an
editable plan badge. New policy cannot override a later account disable or maintenance gate.

### What storage means and how it is enforced

Fair-use storage has no commercial byte allowance. Archiving releases unit slots while retained bytes still consume resources. Track physical capacity privately. Keep backup, control, staging and database headroom in host budgets.
Use bounded application growth reservations plus qualified filesystem hard byte/inode
limits for private persistent trees. Ext4 project quotas are the preferred candidate
for H02 evaluation based on the [selectively imported qualification work](implementation-contracts.md), subject
to fresh native Docker/GCP proof; historical success is not runtime qualification.
Docker memory/CPU limits do not enforce bind-mounted workspace storage. Do not create
an OS/filesystem/image per operator solely to express a tier. Qualify the chosen host
quota mechanism, attribution, restart/restore and escape prevention before activation.

Protect applied policy with the same trust separation as access. Internal
`access_meta.effective_policy_id`, `max_units`, `usable_bytes` and `policy_revision` are changed
only through authenticated, fenced policy-application commands backed by admitted
control-plane authority and verified results. No portal/public API directly edits
them or accepts a caller-supplied entitlement. A paid subscription request is not
proof that a benefit has been authorized and applied.

The privileged host independently enforces physical byte/inode ceilings. Operator
containers cannot change quotas, project assignments or protected policy configuration;
host operations must not trust their reported tier as authorization to raise limits.
Reconcile local applied state with Admin intent and protected host observations;
unexpected divergence raises an actionable alert and external containment when
compromise is suspected. Retain data during investigation. A compromised process
could bypass local logical admission within its existing physical ceiling, including
reserved headroom: project quotas bound this damage, not guarantee exact logical
entitlement enforcement. Externally controlled paid capabilities must likewise use
trusted entitlement checks, never the local policy ID alone. H02/H04 and later paid
slices must test tampered fields, forged policy commands, stale changes and attempted
quota escalation before their respective capabilities are enabled.


Use the [R2 safety profile](r2-evidence-storage.md) for evidence, SQLite and recovery lanes. Forecast time to intervention from usage growth. Resolve infrastructure pressure independently of plan upgrades. Protect acknowledged data, safe reads, export and recovery at exhaustion.

<a id="per-tier-physical-storage-sizing-acceptance"></a>

### Physical storage sizing acceptance

Qualify each supported workload and host configuration with real measurements. Pin schema, storage backend, image and enforcement boundary. Historical trial constants and nominal unit caps cannot establish safe sizing.

#### Measured peaks and justified margins

For each workload, record all of the following in its profile/evidence:

- Measured allocation and a reconciled workspace at the maximum supported load. Cover database-heavy, retained-file-heavy and many-small-file/history
  shapes; record file sizes and counts and all supported operation/concurrency bounds.
- Observed allocated-byte **and inode high-water marks for each private tree**,
  using kernel/filesystem allocation accounting rather than apparent file length or
  a post-operation directory total. Include filesystem rounding, database/index/free-page
  allocation, WAL/journals, retained versions and live/deleted-open files without
  double-counting the same committed logical state.
- Peaks during supported writes/updates, uploads/publication/rollback, checkpointing,
  exports, cleanup and maintenance. Exercise the largest admitted operations and
  allowed overlap with backup/recovery work; include compaction/rebuild only if supported.
  Capture temporary peaks, not just settled size after cleanup. Unsupported operations
  or larger workloads remain explicitly unavailable until separately qualified.
- Separate control, scratch, shared-host/image/log, backup staging/retention and restore
  destination commitments. Backup bytes stay excluded from business usage measurements,
  but their real physical locations still need bounded reservations. Identify which
  peaks overlap; do not omit them or charge the same storage twice.
- A nonzero byte margin and inode margin with an explicit rationale: repeated-run
  variation, declared growth/transaction bounds, allocation granularity and required
  safe failure/cleanup work. A round number or unexplained percentage is not evidence.

Derive each tree's proposed bounds from those observations:

```text
physical byte ceiling = round_up(measured peak allocated bytes + justified byte margin,
                                 enforced quota allocation unit)
physical inode ceiling = measured peak allocated inodes + justified inode margin
```

Record the terms, units, rounding and resulting enforced values independently for
workspace, control and scratch. The measured peak already includes logical data and
its physical overhead; do not add the logical allowance a second time. Record host-wide
and off-host recovery budgets separately. Retain source/image/schema/tool/host pins,
workload procedure, raw observations, failures, profile revision and evidence hashes.

#### Byte/inode exhaustion and recovery checks

Test the proposed real limits on isolated synthetic storage with the supported native
runtime; tiny fault fixtures alone do not qualify profile sizing. Acceptance requires:

1. Supported workloads at the maximum supported load fit the proposed physical byte
   and inode ceilings with the declared operational reserve. If they do not, revise
   the profile or explicitly qualify/document supported workload limits before activation;
   do not silently turn an internal inode bound into an advertised file/property cap.
2. Unsafe physical growth is rejected while safe reads/export, supported cleanup and
   protection operations remain usable. Independently force **physical byte exhaustion**
   with inode capacity remaining, and **inode exhaustion** with byte capacity remaining,
   in workspace, control and scratch. Verify actual kernel refusal and attribution,
   including deleted-open charging and WAL/journal failure paths.
3. Failed writes/commits preserve acknowledged database/file data, audit/receipt
   consistency, original operation identity and valid reopen/integrity checks. Verify
   staged-publication cleanup or explicit unresolved cleanup state; no success metadata
   for unretained bytes, duplicate effects, silent deletion or fresh empty initialization.
4. Cleanup/reclaim and retry remain bounded: release resources only after verified
   cleanup, reconcile uncertain original results before retry, and prove the permitted
   workflow can resume without consuming its safety reserve indefinitely. Retain
   existing business data; never lower a ceiling below observed use.
5. Reopen/restart and the supported backup/restore flow preserve ownership and limits.
   Restore staging/retention must fit their separate reservations. Test stale/missing
   sizing evidence, unknown or insufficient host commitments and competing admissions;
   they must remain pending/unavailable rather than overcommit or reuse the same hold.

Settings shows unit usage and fair-use guidance. Admin sees infrastructure capacity.
Admission/upgrade UI must not offer an unqualified tier as ready.
Exhaustion or unavailable capacity uses plain-language status, retains form input and
provides original-submission reconciliation; it must not display unknown usage as zero
or suggest buying more logical storage to conceal an inadequately sized physical profile.
Include focused operator/Admin browser checks with the owning workflow delivery.

Provisioning and tier-change reservations pin the reviewed workload,
physical profile revision and sizing-evidence identity to the original operation;
retries cannot select a different profile or spend the same host headroom twice.

The [validation matrix](validation.md#required-validation-matrix) and
[delivery gates](delivery-plan.md#implementation-slices) consume this requirement.
Changing supported workload, relevant schema/image or storage configuration
requires applicable remeasurement/requalification before promising that capacity.

### Operator account UI

Follow the [Operator workflows](workspace-subscriptions.md#operator-workflows). Keep billing repair, cancellation, recovery, export and original status checks accessible during restrictions.

For planned [CSV exports](../../../active/DATA-004_DESIGN.md#6-capacity-and-cleanup), account for the private host spool separately from evidence quotas. Preserve running work and authorized transfers through ordinary idle handling. Enforce absolute expiry and host-side cleanup even during suspension. Show a capacity retry message when admission fails.

## Idle workspaces, sessions and multiple devices

<a id="7-idle-workspaces-sessions-and-multiple-devices"></a>

[Monitored intake](../../../active/ai/maintenance-intake.md) requires reserved keep-warm capacity. Refuse activation without headroom. Account for warm costs and show actual maintenance gaps. A proven wake scheduler could replace this restriction later.

Other eligible trial containers may suspend after approximately 15 minutes without human activity,
paid containers stay warm initially. Automatic polling does not count as human activity.
Track activity across all devices with bounded ephemeral/control observations rather
than turning every request into business history. No suspension while admitted writes,
uploads, exports or owned background work still require the runtime.

A persistent gateway validates the intended assignment, starts the registered container
once through a deduplicated wake operation, and shows a safe waking page. Private
business content is unavailable until source checks pass. Target a few-second wake;
measure it under cold starts, simultaneous demand, image availability and contention.
On wake failure provide status/retry without resubmitting the original write. Before a planned stop/suspension, finish protection of all admitted business/file
changes and persist the checkpoint. No workspace writes occur while stopped; an
unchanged stopped workspace needs no repeated full upload. On wake/restart reconcile
actual source/file generations and catch up unprotected changes before claiming health.
External monitoring alerts on stale/unknown dirty protection; it does not run routine
workspace backups. H11 must qualify this stop/wake contract before enabling suspension.

Multiple devices retain full permissions but not last-writer-wins behavior. Stale saves
conflict, preserve input and provide comparison/review. Independent records remain
independently editable. Shared unfinished forms require explicit ownership/takeover
where applicable; opening a tab never silently steals another device's edit authority.
Do not add offline mutation queues or automatic replay after reconnect, wake or upgrade.

