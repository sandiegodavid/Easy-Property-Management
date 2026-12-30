# Workspace subscriptions and unit pricing

**Accepted design · implementation in progress.** `SUB-001`, `SUB-002`, and `SUB-003` are implemented and locally verified (policy authority, unit counting/observations/UI, transactional capacity enforcement, and restore overage measurement; hosted qualification tracked in [h07-8-qualification.md](../../../active/h07-8-qualification.md)). Hosted rollout and commercial enablement (`SUB-004`–`SUB-011`) remain gated. This is the product and technical authority for SUB-001–011 under HOSTED-001. Prices are experiments. Nothing here authorizes charging, changing a live assignment or retiring data. See the [backlog](../../../FEATURE_BACKLOG.md#workspace-subscriptions), [delivery gates](delivery-plan.md#implementation-slices), [physical sizing](subscriptions-storage-and-runtime.md), [recovery](recovery.md) and [commercial plan](../../../../biz/gtm/stedana-marketing-pricing-plan.md).

## What the customer buys

One hosted workspace buys capacity for simultaneous active rental units. Devices, sessions, owners and future staff share the capacity. Separate workspaces have separate subscriptions. Ownership, vacancy, rent and residential versus commercial use do not affect price. No per-unit overages or automatic upgrades.

| Offer | Active units | USD/month | USD/year when offered | Availability |
| --- | ---: | ---: | ---: | --- |
| Pilot 0 | Unlimited | Free | — | Invitation only, within qualified host capacity |
| Commercial trial | 100 | Free | — | 30 days from first successful claim, no card |
| Starter | 10 | 29 | 290 | Commercial |
| Growth | 25 | 49 | 490 | Commercial |
| Professional | 50 | 79 | 790 | Commercial |
| Business | 100 | 129 | 1,290 | Commercial |
| Custom | Negotiated | Quoted | Quoted | Explicit positive cap and reviewed terms |

All commercial tiers include the same core records, imports when available, owner reporting, audit, security, export, fair-use evidence storage and recovery. Basic email and hosted owner and tenant portals are included when independently qualified. Tenant and owner users do not subscribe. Payment execution requires separate processor approval and fee disclosure. Pilot 0 confers no automatic access to portals, paid providers or experiments. No permanent free hosted fallback.

Local unlimited policy is a development, test and synthetic demo fixture. No supported standalone commercial edition, BYOK or automatic local sync. Future [SUB-011](../../../active/SUB-011_DESIGN.md) provides a separate protected export and independent read-only reader. Hosted backup references alone are insufficient.

## Planned onboarding policy

[ONBOARD-001](../../../active/onboarding/ONBOARD-001_DESIGN.md) requires a qualified change from one to two regular Pilot 0 seats. SUB-001 publishes the policy through bootstrap and assignment. SUB-002 exposes the applied limit and unit preview. SUB-003 enforces active-unit capacity transactionally on every group. SEC-002 checks active plus pending members. Assistance occupies a regular seat and releases it on removal. No special unit exemption or surcharge. Keep Pilot 0 unlimited units. Publish only after the catalog, provisioning, existing assignment, access snapshot, UI and restore tests agree. Self-service spans all hosted tiers. Commercial assistance pricing is undecided.

## Count the resulting portfolio

`SUB-002` delivered Operator Settings, the Admin unit projection, account views, and the unfiltered Properties breakdown. Portfolio owns one unfiltered workspace count of active rentable Spaces with an active parent property. Reuse the directory definition without pagination, search or owner filters. Each home or whole-office rental counts once. Four active suites count four. Count every rentable Space once even in a mixed portfolio. This decision adds no new property types or large-commercial accounting.

| Event | Effect |
| --- | --- |
| Vacancy, renovation, owner occupancy, seasonal closure, rename, ownership change | Unchanged |
| Draft, import preview or unapproved proposal | No reservation |
| Archive | Release slots on commit. Preserve lease, occupancy and last-Space restrictions |
| Reactivate a property | Count only Spaces archived with it. A previously archived fourth suite stays archived and three return |
| Replace or combine Spaces | Evaluate net change only within an already supported atomic command |
| Archive then create in separate commands | Each command stands alone. No capacity guarantee between commits |
| Restore backup | Always allow overage. Normal safety and integrity checks still apply |

`SUB-003` implemented the typed capacity evaluation and advisory preview, transactional enforcement of staged inventory changes and finite policy assignments against live usage under the shared guard, blocked-draft preservation and restore-fence overage measurement (where live usage determines growth eligibility and the source reports overage start for Admin review), and competing-writer / tier-boundary / recovery qualification on isolated fixtures. Pilot retains unlimited units.

For an authorized, finite active subscription, permit a resulting count no greater than the larger of the current count and the limit. At 23/25 adding four suites rejects the whole operation. At 32/25 a correction or net-neutral replacement is allowed, even though adding one is blocked. Preserve existing-unit leasing, money, maintenance, evidence and inspections. Historical corrections follow domain rules. Archive churn can be audited without cooldowns or unique-unit billing.

**Over limit** is a usage condition. Keep ordinary work available, block net growth, offer resolution immediately, remind after seven days and require Admin review after 30 days. No automatic charges, deletion or forced archival. **Expired** is a separate access restriction and takes precedence over capacity.

## Authority and persistence

| Owner | Contract (`SUB-001`–`SUB-003` implemented locally; `SUB-004+` planned) |
| --- | --- |
| Admin catalog | Generalize storage_policies to workspace_policies. Publish immutable (plan_code, policy_version) with stable policy_id, nullable positive max_units, independent storage_mode, reserved usable_bytes, backup_interval_seconds, retained_nightly_points and keep_warm. Remove unit_limited as a storage mode. Reject absent fields and inconsistent combinations. Only an explicit valid unlimited policy permits null max_units |
| Admin subscription | Workspace identity, desired assignment, last acknowledged assignment, increasing assignment revision, lifecycle, effective and expiry times, terms reference, authorization basis, scheduled changes and durable operation history. Trial eligibility survives workspace deletion under a bounded identity-retention policy |
| Commercial terms | Versioned currency, period, agreed price, discount and lock dates independent of policy version. Snapshot the accepted quote. A price change alone does not change capacity. A new policy version requires explicit reassignment |
| Hosted Access | Extend access_meta and trusted provisioning/apply_policy payloads with plan code/version, max_units, lifecycle and UTC validity alongside effective_policy_id, policy_revision and storage settings. Keep authentication epoch and session generation independent |
| Portfolio and shared entitlement evaluation | Portfolio defines actual usage. Shared evaluation returns access, actual count, proposed delta, limit, remaining slots, overage, eligibility reason and revision. The owning command enforces the result. Neither browser nor Admin telemetry supplies authority |
| Hosted Admin observations | Extend operator_source_observations with workspace generation, active units, applied revision, measured time and measurement status. Reuse reporting cadence and request an asynchronous refresh after changes. Ignore stale generations and out-of-order reports. Never substitute zero for unknown |

Standard catalog publication uses reviewed release configuration. Provision the unlimited Pilot policy first. Bootstrap the trial and commercial definitions above as test-only until server-side release gates open. Custom policies may be reused where limits match. Never decode a missing contract as unlimited. Keep secrets, billing and assignment authority outside business exports and restores.

### Changing a plan safely

1. Record an audited request with operation identity, actor, expected workspace binding/generation and policy revision, target policy, effective date, reason and accepted terms. Allow one conflicting change at a time. Changes to the quote or target require fresh review.
2. Admin reviews eligibility against reported usage. Recheck physical admission independently. Upgrades take effect on confirmed application. Schedule downgrades and cancellation at paid-period end by default. Require an explicit date if no period exists. Corrections may be immediate with reason.
3. Deliver through the existing trusted Hosted Access apply_policy command. Require matching access epoch and binding, newer policy revision and no maintenance fence. Never revoke sessions for an ordinary plan change. Defer incompatible releases and serialize with restore, disable and rebind. Restoring an older Admin backup requires reconciliation before dispatch resumes.
4. The workspace validates the live count under the same coordination as capacity changes. Require a fit for trial/Pilot conversion, reactivation, voluntary downgrade and scheduled downgrade at execution. If usage grew, keep the current assignment, notify both parties and resolve terms explicitly. Only a separately authorized exception may accept overage. Record count, overage, justification and acknowledgement.
5. Persist the applied revision and receipt atomically in the access store. Confirm against observed effective facts. Until then Admin displays the last confirmed plan and pending target separately. If the acknowledgement is lost, the workspace enforces its committed policy. Reconcile the original operation before retry or compensation. Never roll back a newer policy, undo a disable or grant capacity from checkout alone.

### Concurrency and failure handling

Use one crash-released, cross-process workspace lock shared by all writers that can change active counts and by entitlement application. Establish one lock order with maintenance and restore. After authentication and original receipt lookup, acquire the workspace guard before reading effective policy and beginning the business write transaction. Recheck command identity and validity, count and evaluate the proposed state inside the transaction, commit business data, audit and receipt together, then release. No network calls or human waits inside the guard. Policy changes hold that guard across live count validation and access-store commit. No distributed transaction across Admin and business SQLite is assumed.

Cover property creation with implicit Spaces, suite creation, activation, replacements, bulk import, seed and approved AI commands. A genuine replay returns the authorized original result without consuming slots. Two concurrent creates for one slot yield one success. When creation races a downgrade, the first commit determines whether the other can proceed. Never retry an uncertain mutation as a new command.

If Admin is offline, continue with the last valid snapshot including server-clock expiry. Reporting failures never undo business commits. Missing or inconsistent capacity blocks increases and unverified premium actions. If subscription validity is unknown, restrict mutations while preserving safe authenticated reads, recovery and export. Surface repair diagnostics. Emergency corrections are workspace-specific, authorized, justified, visible, time-limited and reconciled on expiry. No global bypass.

## Customer lifecycle

- **Pilot transition.** No expiry before formal notice. Give 30 days from notification and at least one full rent cycle, whichever ends later. Record each deadline, notice and outcome. Show appropriate plans by usage. No automatic commercial enrollment or charge. First ten qualifying customers get 50% off their first 12 paid months and the underlying list price locked for 24 months from activation. Keep testimonials voluntary.
- **Commercial trial.** One per verified identity, no automatic reset on reissue, restore, repeat sign-in or workspace deletion. No second trial for Pilot participants. Admin may document an exception including a higher evaluation limit. Start only at first successful claim. Unclaimed invitations follow normal expiry. Independently qualify external services.
- **Active.** Manual paid grants may be open-ended or have a contractual end. Complimentary exceptions are time-bounded and capacity-qualified. Record external payment confirmation, approved agreement, complimentary service, promotion or correction. Admin activation produces no payment receipt. Real charges require separate H12 approval. Later provider renewal failures receive seven days of grace before restrictions. Never grant an unconfirmed initial payment.
- **Notices.** Give a welcome or transition notice, Settings reminder at 14 days remaining, Home notice at seven days, prominent reminders at three and one, then expiry and separate retention warnings. Deduplicate per workspace, deadline and event across devices. Use approved email when available.
- **Days 1–30 after expiry.** Allow sign-in, reads, search, evidence downloads, export, portable backup access, plan history, security, account repair, subscription activation, submission lookup and controlled recovery. Preserve drafts for inspection, copying or discard. Block ordinary business writes, uploads and approvals. Continue integrity, backups, reconciliation, refunds and required payment wind-down. Resume drafts only after reactivation and explicit submission.
- **Days 31–90.** Archive the hosted runtime where safe, retain verified recovery resources and offer restoration or export on request. This lifecycle state never archives portfolio records. After 90 days mark eligible for separately authorized retirement subject to holds, notices and policy. No automatic deletion. Prove an adequate export path before imposing expiry or retirement. Separate offline recovery is deferred.

**Spreadsheet access.** [DATA-004](../../../active/DATA-004_DESIGN.md#3-authority-and-lifecycle) is planned across Pilot, trial and paid tiers. Permit verified Primary CSV export during days 1–30. For days 31–90 SUB-006 must provide a temporary export-only reactivation after verified Primary authorization. Restore no ordinary write access. Neither a complete nor a partial spreadsheet package meets the verified full-export gate.

## Operator workflows

**Settings → Workspace plan and protection.** Show plan, lifecycle, authoritative price if available, active units, capacity and available slots or excess. Unlimited plans show a count without a meter. Pilot shows notice terms and hides commercial controls until transition. Link the count to the unfiltered Properties directory with active and excluded totals and expandable Spaces. Explain vacancy and archive rules. Never suggest terminating a lease or automatically archiving a vacant property.

**Files and storage.** Show “Unlimited storage included, subject to fair use.” Expand to explain individual limits of 25 MB email, 50 MB documents/images/audio and 100 MB video, temporary rate limits and a fair-use link. No byte-consumption meter, vendor names, database sizes or budget diagnostics. Separate backup protection, verified time, recovery options and actionable missing/damaged file messages.

**Capacity.** Highlight remaining slots at 80% or one remaining in Settings and affected forms. At zero keep Add visible and explain before entry with View plans, Manage units and Close. No ordinary Home warning at or below capacity. Above capacity show a dismissible notice with persistent Settings detail. Keep Home notices for expiry and failed plan changes separate from property tasks.

Show current, added and resulting units while editing a limited multi-suite property. Block known invalid submission and show the exact shortfall. Import preview distinguishes updates, duplicates and new units, supports exclusions and saves work without silent omission. Proposal review previews eligibility. If another device consumes capacity, explain the confirmed rejection and preserve input. Distinguish uncertain submission from rejection. Reopen, edit, save or discard blocked drafts. After upgrade or archival offer return to the saved workflow, revalidate and require explicit submit.

**Manage plan.** Compare effective customer prices, capacity, current plan, ineligible choices and Custom contact. Capture requested plan, optional message and terms confirmation. No automatic payment. Show received, reviewing, applying and confirmed progress plus declined, failed, cancelled or checking states. Allow cancellation before application and show history. Service cancellation shows date, restrictions, export and reactivation options and remains separate from account deletion.

## Admin workflows

- Directory shows plan, used/limit, subscription status, separate usage state and observation freshness. Filter by plan, lifecycle, at/over limit, trial deadline, stale reports, pending or failed changes. Use a bounded snapshot query without opening workspace databases.
- Operator detail shows effective policy/version, requested change, commercial terms, expiry, usage and history. Plan requests lists upgrades, downgrades, cancellations, scheduled work and interrupted operations. Review before/after capacity, price, discount, date and reason. Allow explicit decline, safe cancel, retry and original-operation reconciliation.
- Add Operator defaults to Pilot 0 in pilot deployments, Trial after commercial activation, or an explicitly eligible assignment. Confirm entitlement before normal use. Docker may select synthetic plans. Keep test controls unavailable in production.
- Provide a read-only published catalog and controlled Custom creation. Bulk transition notices, deadlines, founding terms and version changes use reviewed cohorts and independent durable per-workspace results. Retry failures without duplicating successes.

## Protection and operations

Pilot keeps the nightly 24-hour objective and seven nightly points. Target the same six-hour recovery objective for all commercial plans and trials after qualification. Keep up to four recent intraday points over 24 hours plus seven nightly points, deduplicating overlaps. Preserve verified unchanged handling, pre-maintenance safeguards and independent nightly Finance scheduling. See [recovery qualification](recovery.md). Do not advertise unmeasured targets.

Evidence blobs stay in durable storage with signed reference inventories. Internal byte/inode limits, upload safeguards, staging reserves and fair-use intervention remain independent of subscriptions. Forecast SQLite and evidence growth, time to intervention, host headroom, recovery reserves and costs. Resolve infrastructure pressure operationally. A larger subscription never repairs a full disk.

Restore business data even above the cap. Retain the latest trusted assignment outside the restored database, reconcile current authority, recount and report. A restore cannot reset a trial, change a price or resurrect a grant. If reconciliation is delayed apply the outage rules above without undoing a successful restore. Keep existing identity and session recovery checks.

## Optional capabilities and economics

Base eligibility, add-on entitlement, permissions, governance, consent and approval must all pass. Check at acceptance, before new provider spending or dispatch and before a business mutation. Reconcile external work already admitted. On expiry preserve outputs, evidence, review and manual continuation. Stop new premium work. Show available options in Settings without locked controls throughout daily work.

[AI Operations and External Agent Access](../../../active/ai/observability-and-economics.md) are separate future entitlements. Previous AI Operations $19/$29/$49/$79 and external access $20–40 hypotheses are research only. No offer before measured workflow costs. Pilot requires explicit invitation and guardrails. Keep basic statements, security and export independent. Defer a general add-on catalog. SMS and voice use separately authorized prepaid allowances with low-balance notices, retained drafts and no automatic overage. Payment and screening services own their transaction ledgers.

Required operational data covers assignments, expiry, bounded capacity outcomes, usage, audit and resource consumption. OBS-001 optional analytics require consent and allowlisted aggregates. No business content, tenant identities or default local reporting. During Pilot evaluate hypothetical tier fit from reported counts only, without visible warnings, changes or requests.

Show Admin plan distribution, active counts, coverage of measurements, utilization, expiring trials, requests and failures. Track conversion, time to value, abandonment, cancellation reasons and support effort under the applicable privacy boundary. Distinguish list value and discounted contracted monthly estimates from actual revenue. Estimate runtime, storage, recovery, network, shared services and support per workspace and unit. Review after 10 pilot participants, then 10, 25 and 50 paying customers and quarterly thereafter. No automatic policy change.

## Delivery and qualification

Use the [ordered SUB backlog](../../../FEATURE_BACKLOG.md#workspace-subscriptions). Milestone A runs under unlimited Pilot 0. Milestone B enables manual commercial service only after qualification. Milestone C is independently prioritized. Use server release gates for catalog visibility, enrollment, expiry, automation and experiments. No dependency on automated billing for authorized manual grants.

| Boundary | Required evidence |
| --- | --- |
| Policy and schema | Reject absent, malformed, wrong binding, stale revision and incompatible releases. Validate published versions, receipts and assigned policy across restart and older Admin restore |
| Portfolio | Synthetic caps and real boundaries 10/25/50/100, Pilot unit 101, last slot, vacancy, archive blockers, partial suite restoration, seed/import/AI parity |
| Transactions | Two devices and multiple processes, downgrade race, rollback after count, duplicate delivery, lost acknowledgement, delayed reporting and replay after downgrade |
| Lifecycle | Fake server clock, first claim, duplicate trial, deadline changes, scheduled downgrade conflict, restricted access, outstanding payments and reactivation |
| Recovery | Over-limit restore, prior unlimited backup, interruption, Admin outage, invalid snapshot, unchanged protection and verified export including evidence |
| Performance | Indexed unfiltered count, bounded directory queries without N+1, representative backup and restore contention, cold restart and failed canary |
| UI | [Interaction scenarios](../../../ui/interaction-test-plan.md#subscription-qualification) on qualified fixtures, both themes, narrow screens, keyboard navigation and retained form state |

Milestone A (`SUB-001` policy delivery, `SUB-002` usage, and `SUB-003` enforcement) is implemented and locally verified (Git history `03a8bce1`); hosted qualification is tracked in [h07-8-qualification.md](../../../active/h07-8-qualification.md). Later functional designs (`SUB-004`–`SUB-011`) follow when scheduled.
