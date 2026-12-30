# Delivery plan and Pilot 0

[Hosted MVP design index](../HOSTED_MVP_DESIGN.md) · [Schema catalog](../../../database/overview.md)

Part of the accepted HOSTED-001 design. Requirements here do not establish implementation, deployment or qualification; Pilot 0 exceptions are in the [delivery plan](delivery-plan.md).

In this guide: [Suggested delivery and acceptance order](#suggested-delivery-and-acceptance-order) · [Pilot 0 — capacity-qualified Free operators](#pilot-0--capacity-qualified-free-operators) · [Implementation slices](#implementation-slices) · [Pilot 0 operational follow-ups](#pilot-0-operational-follow-ups) · [Live Architecture](../../ARCHITECTURE.md) · [Operations Handbook](../../operations/README.md)

The [shared notification delivery plan](../../../active/NOTIFY-001_DESIGN.md) consumes effective channel permissions. The [SUB roadmap](../../../FEATURE_BACKLOG.md#workspace-subscriptions) sequences H08 and H09. H12 approval governs real charges including manually arranged service.

## Portfolio onboarding gate

Workspace provisioning gets a customer signed in. [Portfolio setup](../../../active/onboarding/README.md) begins after claim. Before the first assisted workspace, qualify SEC-002 in hosted operation, identity allowlist capacity and MFA, the two-member Pilot policy, time-limited restricted Editor admission, immediate revocation, transfer, restoration and truthful attribution. Preserve the existing live backup and smoke gates. Start with a manual appointment and customer-controlled invitation. No Admin entry or spreadsheet dependency. Self-service can proceed separately.

## Suggested delivery and acceptance order

<a id="11-suggested-delivery-and-acceptance-order"></a>

This sequence is scheduled as HOSTED-001 in the [backlog](../../../FEATURE_BACKLOG.md). Start H01 below; Pilot 0 is the first usable release milestone. Tenant and owner portals follow in PORTAL-001/002, outside hosting acceptance.

1. Prove container/private storage isolation, persistent SQLite, gateway/subdomain
   routing and identity handoff; measure the small-host workload and gross cost.
2. Prepare Admin-lite creation/invitations, Free nightly recovery, basic Settings
   usage and a full operator/control-plane restore rehearsal. Bounded manual operations
   may support this stage; complete automatic provisioning remains a subsequent target.
3. Run **Pilot 0: invited operators within qualified capacity, Free plans only**, under the operating
   rules and acceptance gates below. Observe real use and operational cost before
   investing in subscriptions and wider automation.
4. Complete automated provisioning, H08 unit enforcement and manual subscription administration.
   Qualify commercial recovery, verified export and restricted access before commercial activation.
   H09 adds provider automation separately. Do not sell a benefit before it can
   actually be delivered and verified.
5. Deliver independent update scheduling, canary rollout, schema-safe recovery,
   idle suspension/wake, operator notices and representative multi-device acceptance.
6. Run the paid pilot, validate repeat use/payment/support effort, then expand
   admission toward measured 100-operator capacity within the spending envelope.

<a id="pilot-0--capacity-qualified-free-operators"></a>
### Pilot 0 — capacity-qualified Free operators

Pilot 0 is an invitation-only learning stage. Five operators are an initial qualification
target, not a hard-coded cap; Admin may add more dynamically within verified capacity. It uses
unlimited active units, fair-use evidence storage, nightly verified off-host backups and seven
nightly recovery points. No paid enrollment, Stripe integration, checkout or billing
credentials are needed. Show **Free pilot**, usage and support/recovery information
in Settings; do not expose paid upgrade controls as available.

Admission is capacity-based, not an operator-count constant. Admin-lite Add operator
requires a [qualified Free storage profile](subscriptions-storage-and-runtime.md#per-tier-physical-storage-sizing-acceptance) before invitations, then
checks current warm-runtime memory/CPU/IO headroom, physical byte/inode commitments,
backup retention and restore staging capacity, support effort and the approved spend
envelope. Count active, pending and unknown provisioning commitments; retained disabled
data still consumes disk/backup capacity. Persist the reviewed capacity-profile/evidence
reference and admitted resource commitment in the provisioning operation's typed request.
Serialize admission in the control transaction so concurrent Add actions cannot spend
the same headroom. Unknown effects retain their commitments until reconciled.

Admin may invite another operator without a code/configuration change to a hard-coded
cohort size when that admission fits the current qualified profile. If measurements no
longer cover the proposed population or protection/support is degraded, show Capacity
review required, keep the request pending and qualify additional capacity first. No
silent overcommit, automatic VM purchase or broader H07 scheduler is required: Pilot 0
may use a supported manual capacity review with recorded evidence. Extra operators
remain Free, warm and in the same announced maintenance window. Five real invitees
remain the minimum adoption-evidence target, not an admission ceiling; do not wait for
paid automation or completion of the four-week demand review merely to add an operator
that already fits qualified capacity.

| Area | Pilot 0 delivery |
| --- | --- |
| Admin-lite provisioning | Admin records the verified operator assignment, slug, Pilot policy and operation status, then runs a supported provisioning action/script. Show Pending/Ready/Needs attention and safe retry status. Manual completion is acceptable; no generic shell or Docker socket in the public Admin process. Retain original operation/resource identities so a retry cannot duplicate a workspace or enable an uncertain result. |
| Onboarding and isolation | Keep dedicated containers/private SQLite/files, managed identity, registered-origin routing and host-only sessions. Business access stays disabled through preparation/seeding and readiness checks. Admin may manually verify readiness; the invited verified identity must still claim the correct assignment. |
| Backups and recovery | The operator service runs nightly consistent database-and-file capture with verified off-host manifests/checkpoints and external protection alerts. Rehearse operator and control-plane restore, including recovery without the failed host, before admitting real records. Operator chooses/authorizes workspace recovery; the internal engine executes it, through authenticated recovery mode with no offline operator restore/decrypt command and no separate approval; retain the source, validate the restored destination and fence the old writer before reopening. |
| Releases | Use one announced maintenance window for the whole cohort. Notify all admitted operators, preserve unfinished input, drain admitted work across devices, capture a verified pre-update recovery point and apply a pinned compatible release. No per-operator window preferences or scheduling automation. Preserve post-reopen writes; a maintenance window does not make destructive rollback safe. |
| Runtime | Keep all admitted containers running within qualified host capacity. No idle suspension or wake automation; polling and concurrent devices do not trigger lifecycle changes. Monitor health and use documented restart handling. |
| Manual operations | Provisioning completion, exceptions, recovery and maintenance may be handled manually through restricted supported tools. Record who acted, result/unknown state, elapsed time and follow-up; manual handling does not bypass identity, isolation, source fences, safe retries or backup verification. |
| Storage and cost | Show measured infrastructure usage/freshness to Admin and enforce bounded storage admission through qualified limits or conservative supported write gates. Monitor physical headroom and alert before exhaustion; do not rely only on a scan after a write. Record gross cloud spend before credits, retained backup bytes/traffic, support incidents and Admin minutes per operator/task. Full automated tier changes and quota reconciliation follow in step 4. |

Pilot admission requires the isolation/identity proofs from step 1, a successful
nightly backup and rehearsed restore, supported safe provisioning/retry, sufficient
capacity for the admitted continuously running container population, and a named operational owner.
Manual work must be visible and repeatable through a short runbook, not unrecorded
changes to authority or resource ownership.

Review activation, weekly repeat use, backup freshness, restore results, user friction,
Admin time and before-credit spend with this cohort. Use the four-week repeat-use
measurement above; payment conversion is evaluated only in the later paid pilot.
Proceed to step 4 when observed demand and operating effort justify the investment;
otherwise revise or stop admissions. No paid feature or 100-operator capacity claim
follows from Pilot 0 alone.

### Implementation slices

**Slices `H01–H06` (Pilot 0) are complete and LIVE / GO** (see [Live Architecture](../../ARCHITECTURE.md), [Operations Handbook](../../operations/README.md), and [H06.10 Exit Review](../../qualification/reports/HOSTED_MVP_H06_10_EXIT_REVIEW.md)). **H07** is implemented and deployed on `epm-h07-candidate` and `epm-h02-host` (live `SMOKE-01`–`SMOKE-05` verification and live transactional email remain open; see [status & pins](h07-8-checkpoint.md) and [remaining rollout gates](../../../active/h07-8-qualification.md)). **`STORAGE-001`** (`STORAGE-001.1`–`STORAGE-001.5`) and **`H08` (`SUB-001`–`SUB-003`)** are implemented and locally verified pending live rollout and hosted qualification. Remaining `H08` (`SUB-004`–`SUB-008`) and **`H09–H12`** slices remain planned and gated on the 4-week Pilot 0 repeat-use evaluation.

| Slice | Status | Delivery and implementation boundary | Acceptance before proceeding |
| --- | --- | --- | --- |
| H01–H06 | **Done (Pilot 0 LIVE / GO)** | Baseline contracts, Docker/ext4 `prjquota`/Caddy/guardian host foundation, managed identity (historical launch domain `epmdemo.xyz`, current Pilot 0 `admin.stedana.com` + `login.stedana.com`, Google + TOTP MFA, `100/day` & `90/24h` mail ceiling), historical Free 50 MB admission (retired by `STORAGE-001`), encrypted Cloudflare R2 + Cloud KMS off-host recovery (`SO_PEERCRED` `epm-backup-proxy`), nightly schedulers, async summary relay, shared maintenance notice, GCP observability & `$250/mo` budget, and 6/6 live GCP launch-day gates. | Complete 4-week Pilot 0 repeat-use evaluation (`>= 5` genuine invitees, `>= 3` weekly recurring users for 4 consecutive weeks, 0 unresolved critical isolation/data-loss defects, verified nightly backup + live restore drill, gross spend `<= $250/mo` before credits) before expanding beyond H07. |
| H07 | **Deployed on candidate & Pilot 0; email disabled, live smoke pending** ([status & pins](h07-8-checkpoint.md) · [rollout gates](../../../active/h07-8-qualification.md)) | [Automated provisioning](automated-provisioning.md) and control reconciliation, plus programmatic transactional mail. Durable jobs/reservations, typed restricted agent, verified source receipts, deduplicated invites and automatic claim/readiness activation; Admin retry/reconciliation UI. Own durable job/claim, reservation, effect-receipt and reconciliation schema additions. | Interrupted effects, duplicate clicks, stale workers and later disable preserve ownership and one outcome. No second manual Admin completion required on normal onboarding; no network/host operation under a DB writer lock. Pass the [schema acceptance contract](implementation-contracts.md#schema-ownership-and-acceptance-contract). |
| STORAGE-001 | **Implemented & locally verified (`STORAGE-001.1`–`STORAGE-001.5`)** ([design](r2-evidence-storage.md) · [checkpoint](storage-001-checkpoint.md)) | Hosted Cloudflare R2 evidence storage (`epm-r2-cred-issuer`, Create-Only Evidence Worker, `epm-blob-proxy`, container-side `epm-evidence-cse-v1`), reference-only backups + signed `evidence-refs.json`, fenced GC & verified erasure, `50 MB` logical storage quota retirement (`unmetered_fair_use`), and Operator/Admin UI updates. | Pass live disposable-bucket permission qualification, CSE golden fixtures, GC-vs-publisher race proofs, detached portable export, and Operator/Admin UI acceptance gates in [r2-evidence-storage.md](r2-evidence-storage.md#6-required-validation-test-matrix). |
| H08 | **In progress (`SUB-001`–`SUB-003` locally verified; hosted rollout & `SUB-004`–`SUB-008` gated)** | `SUB-001`–`SUB-003` ([subscription design](workspace-subscriptions.md)) are implemented and locally verified (policy authority, unit counting/observations/UI, transactional capacity enforcement & restore overage; hosted qualification tracked in [h07-8-qualification.md](../../../active/h07-8-qualification.md)). Remaining [SUB-004–008](workspace-subscriptions.md) deliver manual commercial assignments, Operator requests, expiry, cohort transition, and reporting. | Exercise limited fixtures, simultaneous writes, replay, restore overage and recovery. Qualify common six-hour commercial protection and verified export before activation. Pass the [schema contract](implementation-contracts.md#schema-ownership-and-acceptance-contract). |
| H09 | Planned | SUB-009 extends existing change/cancel UI with Stripe checkout and subscriptions. Checkout, verified inbox/provider reconciliation, desired/effective plan, prorated upgrades/capacity, compensation, scheduled downgrade/cancel and renewal grace. Own provider inbox, billing projection and compensation-operation schema additions. | Sandbox duplicate/out-of-order events, lost browser return, delayed/failed payment, unapplied paid benefits and grace end all reconcile safely. No initial paid benefits without confirmed payment. Real charging requires explicit release approval and published qualified prices. Pass the [schema acceptance contract](implementation-contracts.md#schema-ownership-and-acceptance-contract). |
| H10 | Planned | Independent Admin and per-operator release operations; define future Tenant/Owner release contracts. Admin qualified release/canary/bounded rollout, operator suggested window/time zone/deferral and notices, drain across devices, compatible image/schema checks, safe pre-upgrade recovery. Own release compatibility, update preference/schedule and rollout-operation schema additions. | Qualify old/new component and API/schema combinations; one component update leaves other compatible assignments unchanged. Failed canary halts its rollout; unfinished input survives; admitted work drains; no second writer; automatic data rollback only before post-reopen writes. Pass the [schema acceptance contract](implementation-contracts.md#schema-ownership-and-acceptance-contract). |
| H11 | Planned | Trial idle suspension/wake and expired runtime archival. All-device human activity, owned-work gates, gateway deduplicated wake, safe waking/error UI and independent due-work scheduling. Own runtime desired/observed state, wake-operation and bounded activity-state schema additions where durable state is required. | Polling never keeps a workspace alive; no suspended admitted work; wake/reboot storms bounded; no automatic write replay. Measure cold/warm latency; paid stays warm initially. Pass the [schema acceptance contract](implementation-contracts.md#schema-ownership-and-acceptance-contract). |
| H12 | Planned | Paid pilot and capacity qualification (including Google OAuth Production verification). Real-use/operator support evidence, complete monitoring/runbooks, measured admission/spending envelopes and staged growth toward 100. | Approve real charges separately; verify at least five genuine invitees/three weekly users for four weeks and at least one informed paid subscriber. Test approximately 20 active of 100 plus bursts, warm mix, restore and costs; revalidate workload profiles/reserves for the admitted workload/population and do not claim unmeasured capacity. |

#### Pilot 0 operational follow-ups

- [Operator sign-in and renewal](operator-sign-in.md) describes the shipped workflow. Use the [live verification gate](../../operations/pilot0-release-rollout.md#3-canary-and-cohort-rollout) for releases that change identity.
- [Nightly late-fee assessment](recovery.md#late-fee-assessment-before-nightly-backup) is implemented and synthetically qualified. Complete [host runner and timer qualification](../../operations/backup-restore-and-maintenance.md#qualify-the-nightly-assessment-runner) before counting this capability as live.

## Separate AI and recovery gates

[DATA-004](../../../active/DATA-004_DESIGN.md#8-delivery-order) has independent core and operational release gates. Qualify destination verification, role revocation, protected control headroom, shared export spool and cleanup before enabling CSV. Keep commercial recovery and full-export acceptance independent of spreadsheet availability.

[Managed AI delivery](../../../active/ai/delivery-plan.md) does not gate core HOSTED-001 or portals. Require current host identity, entitlements, scoped secrets, recovery fences, redacted operations and all five deployment smoke checks before separate capability activation. Require warm capacity before continuous monitoring. Reassess migration safety before durable customer admission. [SUB-011](../../../active/SUB-011_DESIGN.md) targets read-only independent continuity outside commercial rollout.
