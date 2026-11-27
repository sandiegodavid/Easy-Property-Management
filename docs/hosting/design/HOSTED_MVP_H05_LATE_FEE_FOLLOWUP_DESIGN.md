# H05 follow-up — late-fee assessment before nightly backup

**Status: H05-LF.1–4 implemented and qualified with synthetic data.** Pilot 0's
active runner was verified on the live host. The updated runner awaits managed
rollout and live canary verification.

[Delivery plan](mvp/delivery-plan.md#h05-follow-up--late-fee-assessment-before-nightly-backup) · [Recovery design](mvp/recovery.md#late-fee-assessment-before-nightly-backup) · [FIN-009 sequence](../../active/FIN-009_DESIGN.md#sequence-of-interactions)

## Integration contract

The current `WorkspaceBackupScheduler` decides whether a nightly backup is due and
submits a capture command to workspace recovery. `LateFeeService.sync_auto_assessments`
already captures a UTC instant and writes in separate lease transactions. Compose the
two in the hosted Operator runtime through a private, workspace-bound Finance callback.
The scheduler owns ordering and the deadline. Finance owns eligibility, transactions,
audit and deduplication. Recovery owns capture, verification and protection status.

- Preserve existing nightly due and jitter rules. On each due nightly attempt, call
  Finance before the capture's unchanged-content decision. Refresh the recovery
  checkpoint revision after the assessment attempt and use the existing source and
  incarnation checks when issuing capture. The watchdog may still use a preliminary
  freshness read to decide whether a backup is due.
- Admit Finance work only in the ready, writable business runtime for that workspace.
  Respect maintenance, drain and restore fences. If Finance cannot be admitted, record
  it as unavailable and proceed through the normal backup path, subject to recovery's
  own safety gates. Admin backup, operator-requested backup, paid interim capture,
  pre-upgrade backup and local backup keep their existing triggers.
- Use one UTC cutoff per nightly attempt, shared across its retries. Finance derives
  the date in each property's time zone and reads current ledger facts under its
  normal transaction rules. A later scheduled attempt or interactive catch-up uses
  its own cutoff. A completed pass with no eligible fees counts as success.
- Start with a proposed **30-second total assessment budget** per due attempt,
  measured on a monotonic clock. Allow one retry for SQLite contention after a
  wait of up to 250 ms, capped by the same deadline. The previous attempt must
  finish unwinding before the retry. A normally returned pass counts as completed.
  Confirm the default under representative Pilot 0 contention before rollout.
  Enforce the remaining budget on SQLite lock waits and bounded Finance work,
  including candidate paging and lease transactions. Stop admitting work at the
  deadline. Roll back an interrupted lease transaction and reach a safe boundary before
  capture. Cancelling the scheduler's wait alone leaves its worker running, so it does
  not satisfy the deadline. Qualify the time to safe exit as part of the budget.
- A failure after earlier leases committed leaves those charges intact. Back up the
  committed state, including any such charges. Retry outstanding work on the next
  allowed catch-up using current Finance facts and the existing occurrence, accrual
  and `rent_ledger` fences. Recheck the existing capture outcome on scheduler retry
  before issuing another capture. A successful backup does not trigger a second
  backup solely because assessment needs retry.

## Ordered implementation slices

| Order | Delivery | Acceptance before proceeding |
| --- | --- | --- |
| H05-LF.1 — Implemented ([checkpoint](#h05-lf1-checkpoint)) | Add the internal Finance entry point for bounded workspace catch-up. Share FIN-009 assessment logic with startup and interactive sync. Support a fixed UTC cutoff, cooperative deadline and bounded transaction exit. | Multi-zone eligibility, no-op completion, rollback at the interrupted lease and safe replay of a partially committed pass. Focused HTTP and read regression coverage and ready-runtime startup helper coverage. See the checkpoint for the startup wiring gap. |
| H05-LF.2 — Implemented ([checkpoint](#h05-lf2-checkpoint)) | Wire the Finance callback into the Operator's due-nightly scheduler. Refresh capture inputs after assessment and continue capture after success, failure, unavailability or timeout. Reuse existing backup receipt and verification semantics. | Fault-injected scheduler tests prove branch ordering, unchanged-content handling, guarded retries, recovery fencing, and that other capture paths never invoke Finance. |
| H05-LF.3 — Implemented ([checkpoint](#h05-lf3-checkpoint)) | Publish the assessment result independently of backup protection. Give the operator a workspace-scoped status in **Money → Late fees** and give support a redacted event in existing hosted monitoring. | The operator can distinguish an incomplete nightly assessment from a failed backup without reading diagnostic logs. The read uses one bounded file read and a current source check. Programmatic retries and existing write-authorized sync remain available through their existing boundaries. |
| H05-LF.4 — Implemented and synthetically qualified ([checkpoint](#h05-lf4-checkpoint)) | Verify Pilot 0's active runner and add the pre-backup step to that host-side path. Qualify the packaged worker with synthetic workspaces and restore evidence. | Verify the nightly and interim paths separately. After hosted rollout, immediately run all five [live canary smoke checks](../../active/HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md) and require all to pass before continuing. |

For status, keep only the latest nightly assessment outcome in protected Operator
control state outside the portable business tree. Use one bounded, atomically replaced
status record scoped to the workspace and active incarnation. Record the attempted
cutoff, completion time and outcome (`completed`, `failed`, `timed_out` or
`unavailable`). Read only the current incarnation's record. Older nightly results or
an interactive sync do not overwrite the latest nightly outcome. A missing or
unreadable record means status is unavailable. A status publication failure must
leave the backup path runnable and emit a redacted operational warning. This design
uses no new business or recovery tables. Keep customer details and raw exceptions out
of status and telemetry.

## Acceptance matrix

| Scenario | Setup and proof |
| --- | --- |
| Success | Run a due nightly job without an operator session. Use properties in different zones at a grace boundary and include a lease whose fees are waived. Restore the verified point into an isolated test workspace and confirm the eligible charge, frozen calculation, audit and command receipt are present. Confirm the waived lease and other workspace are untouched. Verify that a new charge defeats unchanged-content reuse and a no-op pass can reuse verified content. |
| Failure | Inject an error after one lease commits and during another lease's write. Confirm the interrupted lease's fee, audit, command receipt and revision roll back together. Confirm backup still runs, verifies off-host and restores the earlier commit and other committed changes. Separately prove that a failure in both stages reports both outcomes. |
| Timeout | Use a controlled monotonic clock and a real SQLite lock-contention test. Exhaust the budget while work is pending. Verify no further lease work starts, the active transaction exits safely within the qualified bound, and backup captures and verifies committed state. Confirm the UI and scheduler shutdown remain responsive and the timeout status is separate from protection. |
| Retry | Inject SQLite contention and prove at most one delayed retry with the same cutoff and within the original budget. Retry after partial success and restart, with a concurrent interactive sync. Verify one charge and one matching audit effect per eligible occurrence or accrual interval. Cover backup failure after assessment succeeds and lost capture response after backup succeeds. Existing capture receipts and checkpoint fences govern recovery of the backup result. |
| Scope and status | Exercise no due slot, non-nightly captures, Admin backup, two independent workspaces, unavailable Finance, and restore or maintenance admission denial. Confirm the scheduler never crosses workspace or writer boundaries, successful backup status comes only from verified recovery evidence, and stale or missing assessment status is handled without false success. |
| Load and regression | Measure elapsed assessment and backup time, SQLite writer wait and normal UI read latency under the qualified pilot workload. Confirm no extra per-row queries for the status view and no backup or Finance locks held during remote transfer. |

## H05-LF.1 checkpoint

**November 29, 2026.** Finance exposes private
`LateFeeService.sync_workspace_auto_assessments(cutoff=…, deadline=…)`. The caller
supplies an aware instant and an absolute monotonic deadline. Finance carries that
cutoff through keyset-paged candidate selection, lease eligibility and calculation.
Each lease still commits independently through the existing FIN-009 command boundary.
Deadline expiry raises `TimeoutError` after the interrupted transaction has unwound.
The bounded SQLite connection fails fast on lock contention so the scheduler can
apply its retry budget. It interrupts long-running SQL and restores connection
settings before reuse. The ordinary sync and read contracts retain their existing
behavior.

**Validation.** All 74 focused late-fee and hosted transport tests passed. They covered
property-local eligibility across candidate pages, no-op replay, rollback after a command
receipt was written, retry after a partial commit, a real SQLite lock, in-flight SQL
interruption, the ready-runtime startup helper, and HTTP authorization and read behavior.
Ruff lint and formatting checks passed on all four changed Python files.

**Integration handoff.** H05-LF.2 owns workspace admission, deadline selection,
contention retries, and the backup handoff. The 30-second proposal still requires
hosted workload qualification.

**Adjacent startup wiring gap.** The startup helper works once the runtime is
ready and writable. The existing application calls it during construction, before
the lifespan starts the runtime, so end-to-end app startup alone still does not
trigger catch-up. Track this separately from the bounded Finance entry point.

## H05-LF.2 checkpoint

**November 29, 2026.** The managed Operator composition binds the owning Finance
service to its nightly scheduler. For each due attempt, the scheduler gives Finance
one cutoff and one 30-second monotonic deadline. A SQLite busy or locked result can
retry once within that same budget. The callback holds the recovery operation guard
to keep the active workspace incarnation stable and rechecks the source access and
maintenance fences at each lease write. Finance returns or unwinds before the
scheduler refreshes the recovery checkpoint and submits capture. Assessment failures
produce a separate redacted warning. Capture keeps its existing receipt, verification
and unchanged-content rules.

The backup tests inject assessment failure and timeout after a committed business
change. Both cases create a verified encrypted recovery point, and restoring it
recovers the change. The tests also cover no-op reuse, lost capture response, retry
budget, and disabled, maintenance, and replaced-workspace admission.

**Validation.** All 101 focused Finance, scheduler, backup, and hosted access tests
passed. Ruff lint and format checks passed for all changed Python files. A broader
regression run also encountered six tests blocked by sandboxed Unix socket binding
and an unrelated Admin projection fixture missing `component_deployment_id`.

**Handoff.** H05-LF.3 owns durable operator-facing assessment status. H05-LF.4 owns
packaged and live qualification, including validating the proposed budget under Pilot 0
load.

## H05-LF.3 checkpoint

**November 29, 2026.** The owning scheduler saves the final assessment result in
`nightly-late-fee-assessment.json` under private Operator control. The file is
atomically replaced and limited to 1 KiB on reads. Each record is bound to a
workspace and source generation. Missing, unreadable, foreign or superseded
incarnation records return unavailable. An older attempt cannot replace a newer
one. The status path leaves the business and recovery SQLite schemas unchanged.

The read-only `GET /api/late-fees/nightly-status` endpoint returns the attempt's
cutoff, end time and outcome through the existing managed Operator session boundary.
**Money → Late fees** shows that result in the operator's display time. Settings
continues to report independent backup protection. The scheduler emits
`nightly_late_fee_assessment` with an opaque workspace ID, outcome and timestamps.
A status write failure logs a redacted warning and the backup still proceeds.

**Validation.** Passed 80 focused Python tests and one Playwright component test.
The tests cover protected storage, workspace and incarnation isolation, hosted
authorization, assessment and backup failures in both directions, and the hosted-only
display. Ruff lint and format checks, npm lint, format and type checks, and generated
contract verification passed.

**Rollout dependency.** The documented Pilot 0 host-side backup timer uses a
separate capture path. H05-LF.4 must verify which runner owns the deployed nightly
slot and qualify the assessment and verified-backup sequence on that path before
claiming live coverage. A workspace without a recorded attempt shows unavailable.

## H05-LF.4 checkpoint

**November 29, 2026.** Read-only IAP inspection of `epm-h02-host` confirmed the
active `epm-operator-backup.timer` invokes
`/opt/epm/pilot0/operator_backup_runner.py` at 02:00, 08:00, 14:00 and 20:00 UTC
with jitter. The most recent observed trigger was 14:08:01 UTC. The installed
runner used an isolated container to call capture without the Finance callback.
The timer and service reported `NeedDaemonReload=yes`. The inspection left them
in service.

The candidate host runner assigns 02:00 UTC to `epm-operator-nightly-backup.timer`
and retains 08:00, 14:00 and 20:00 UTC for interim checks. The nightly job admits
clean workspaces because fees can become eligible through the passage of time.
It uses the registered per-operator host UID, pinned image, existing writer lock,
protected access/recovery configuration and an isolated container with networking
disabled. The shared Finance deadline and fences apply before capture. Recovery
continues after failure or timeout, and the host worker separately requires a verified
point for backup success. Interim jobs retain the clean-workspace skip and skip
assessment. Protected Operator configuration selects capture ownership through
`backup_capture_owner`. Pilot 0 uses `host`, the default. Its Operator container
keeps the status read path and an hourly watchdog that detects divergence in the
business database, retained files or source generation. Host interim checks use
the resulting dirty marker. Set `operator` when the Operator container owns
capture. It starts its scheduler even if the configured proxy socket is temporarily
absent. The offline nightly worker validates protected paths, schemas and bindings
before processing the workspace.

The [implementation review response](../../pending_code_review_comments/COMMIT_ab596966_REVIEW_RESPONSE.txt)
records follow-up changes and focused verification.

**Packaged evidence.** Exercised the wheel in the existing Linux AMD64 Operator
qualification image with a read-only filesystem, no network and no capabilities.
The fixture initializes a separate synthetic workspace per case with an eligible
lease, confirmed policy, rent expectations, private access and recovery stores,
and a local encrypted backup transport. It restores the produced point and checks
the ledger. This proof uses local key and object-store substitutes.

| Scenario | Observed result |
| --- | --- |
| Nightly success | Verified encrypted point restored the assessed fee, command receipt and audit event. |
| Finance failure after writing a command receipt | The lease transaction rolled back. Backup verified and restored the committed rent expectations with no partial charge, receipt or audit event. |
| Finance deadline expires after writing a command receipt | The real deadline check rolled back the active transaction. Backup verified and restored the committed rent expectations, and the private assessment result was `timed_out`. |
| Interim capture | Verified backup restored the ledger without running assessment or writing assessment status. |

All 47 focused tests and four packaged scenarios passed. Ruff lint and formatting
checks passed for all changed Python files. End-to-end synthetic cases, including setup and
restore, took 1.49–1.73 seconds each in the local AMD64 container. The focused tests
also cover property-local date boundaries, actual SQLite lock contention, bounded
retry and host command selection. These timings establish the behavior on synthetic
data. Production contention, Cloud KMS/R2, and stop-to-healthy time remain rollout
checks.

**Rollout gate.** Install a qualified Operator image containing
`app.bootstrap.pilot0_backup` before enabling the new nightly units. Compare the
installed and loaded units during the maintenance window. Qualify one synthetic
canary through the actual host timer path and check both its assessment status and
verified backup/restore evidence before expanding. Run SMOKE-01 through SMOKE-05
immediately after any hosted deployment. This checkpoint records read-only live
inspection and isolated qualification. The live timers and images have not changed.
