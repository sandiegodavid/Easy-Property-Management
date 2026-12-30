# CSV Export Incident Response & Support Runbook (`DATA-004`)

This runbook covers Platform Admin operational controls, incident containment, capacity alerts, revocation behavior, backup exclusions, and recovery verification for Workspace CSV Export (`DATA-004`).

> [!IMPORTANT]
> **Never ask an operator to attach or send a CSV export ZIP to a support request.** Diagnose exclusively via the safe `supportReference` (the 12-character uppercase prefix shown in the operator's **Recent exports** table), safe reason codes, reservations, and operational telemetry. Platform Admin has **no** impersonation, generation, or download capability for operator CSV exports.

---

## 1. Boundary & Privacy Invariants

| Boundary | Policy |
| --- | --- |
| **No archive inspection or impersonation** | Admin endpoints return only sanitized operation metadata (`operationId`, `supportReference`, `workspaceGeneration`, lifecycle/artifact states, safe `reasonCode`, timestamps, byte reservations, dataset outcome counts, and workspace alerts). Financial totals, CSV cells, filenames, selected dataset lists, raw proofs/grants, and contact details are never exposed to Admin. |
| **Mandatory reason & dual audit** | Every Admin incident action (`cancel`, `invalidate`, `retry_cleanup`, `suspend`, `resume`) requires an MFA-verified sensitive Admin session, CSRF token, and a safe `reasonCode` matching `^[a-z][a-z0-9_]{2,63}$` (for example `inc_2026_spool_pressure`). Every action is durably audited in both the operator's `exports.sqlite` (`export_events`) and Admin's `admin.sqlite` (`admin_audit`). |
| **Backup & restore exclusions** | `exports.sqlite`, `spool.key`, encrypted spool files (`exports/spool/` or `.csv-exports/`), and all `export_*` tables are strictly excluded from local `.epmb` packages, hosted R2 evidence/backup sets, and restore operations. Restoring a workspace never resurrects an old CSV archive, admission receipt, or download grant. |
| **Expiry & revocation policy** | Published artifacts expire **15 minutes** after publication (absolute, never extended by reads). An already-admitted stream has at most **5 minutes** of grace from stream start across natural expiry. Explicit deletion, Admin invalidation, sign-out everywhere, Primary transfer, member removal, workspace disable/rebind/drain/restore, or single-session sign-out (for that session's stream) override grace immediately. |
| **Commercial expiry** | Days 1–30 after expiry allow self-service Primary read/export under hosted policy; Days 31–90 require `SUB-006` verified export-only reactivation (download access is capped at the reactivation deadline even if artifact time remains); after Day 90, retention and legal holds apply. CSV export never reopens workspace access or triggers deletion. |

---

## 2. Admin Incident API Reference

All endpoints are served on the protected Admin origin (`https://admin.<domain>`) through the Host Agent Unix-socket identity relay (`InspectExports` / `ExecuteExportsIncidentAction`).

### Inspect workspace export status or find by support reference

```bash
# Workspace overview (recent operations, reservations, suspension state, and alerts)
GET /api/admin/operators/<operator_id>/exports

# Lookup a specific operation by the operator's support reference (e.g. A1B2C3D4E5F6)
GET /api/admin/operators/<operator_id>/exports?support_reference=<SUPPORT_REF>
```

Key response fields:
- `admissionsSuspended` / `suspensionReasonCode` — whether new export admissions are halted for this workspace.
- `activeOperationCount` / `availableArtifactCount` — live workspace-wide counts (even when filtered by `support_reference`).
- `reservedBytes` / `spoolBudgetBytes` / `capacityAlertActive` — current spool byte reservation vs the 2 GiB host spool budget (`capacityAlertActive: true` at `>= 80%`).
- `cleanupBacklogCount` / `cleanupAlertActive` — terminal artifacts still awaiting verified removal and reservation release.
- `denialCount15m` (`denialSpikeAlert: true` at `>= 5` in 15 min) and `failureCount15m` (`failureSpikeAlert: true` at `>= 3` in 15 min).
- `operations[]` — sanitized operation rows with `operationId`, `supportReference`, `lifecycleState`, `stage`, `artifactState`, `reasonCode`, `reservedBytes`, `packageBytes`, dataset counts, and timestamps.

### Execute a scoped incident action

```bash
POST /api/admin/operators/<operator_id>/exports/actions
Content-Type: application/json
X-CSRF-Token: <admin_csrf_token>

{
  "action": "suspend | resume | cancel | invalidate | retry_cleanup",
  "reasonCode": "inc_2026_spool_pressure",
  "operationId": "<canonical-uuid-required-for-cancel-and-invalidate>"
}
```

| Action | Requires `operationId` | Effect |
| --- | --- | --- |
| `suspend` | No | Immediately blocks new CSV export admissions for this workspace (`503 exports_suspended`) while keeping cleanup and existing recovery services online. |
| `resume` | No | Lifts export admission suspension for this workspace. |
| `cancel` | Yes | Transitions an unstarted `queued` operation directly to `canceled` (immediately freeing the active slot and reservation), or transitions an active `generating`/`validating` job to `canceling` so the supervised worker aborts at the next safe checkpoint. Returns HTTP `409` with `applied: false` (`errorCode: "operation_not_pending"`) while still recording `ADMIN_INTERVENTION` if the operation is already `canceling` or terminal (for example, lost race against publication). |
| `invalidate` | Yes | Immediately signals active download streams to abort, removes the transient protected result, transitions `artifactState` from `available` to `invalidated`, schedules spool file removal, and attempts immediate cleanup. Returns HTTP `409` with `applied: false` (`errorCode: "artifact_not_available"`) while still recording `ADMIN_INTERVENTION` if no available artifact remains. |
| `retry_cleanup` | No | Sweeps newly expired artifacts, re-schedules all uncleaned terminal artifacts, runs due cleanup retries (deferring only artifacts with active readers), and releases stale reservations. |

---

## 3. Incident Containment & Resolution Procedure

Follow these steps in order during an export incident (spool saturation, stuck job, unexpected exposure report, or repeated failure/denial spike):

### Step 1 — Stop new export admissions (if containing load or an active incident)

```bash
POST /api/admin/operators/<operator_id>/exports/actions
{"action": "suspend", "reasonCode": "inc_contain_admissions"}
```

Confirm `applied: true` and `admissionsSuspended: true`. Suspending export admissions is independent of cleanup and does **not** affect business writes, `.epmb` export, or off-host backups.

### Step 2 — Locate the operation by support reference and inspect state

```bash
GET /api/admin/operators/<operator_id>/exports?support_reference=<SUPPORT_REF>
```

Record:
- `operationId` (canonical UUID)
- `lifecycleState`, `stage`, `artifactState`, and `reasonCode`
- `reservedBytes`, `cleanupBacklogCount`, `capacityAlertActive`, `cleanupAlertActive`, `denialSpikeAlert`, `failureSpikeAlert`

### Step 3 — Revoke delivery and/or drain the worker

- **If an artifact must be pulled immediately** (suspected unauthorized device, support request, or bad release):
  ```bash
  POST /api/admin/operators/<operator_id>/exports/actions
  {"action": "invalidate", "operationId": "<operation_id>", "reasonCode": "inc_revoke_artifact"}
  ```
  This immediately aborts active download streams and attempts spool deletion.
- **If a generation job is running or stuck:**
  ```bash
  POST /api/admin/operators/<operator_id>/exports/actions
  {"action": "cancel", "operationId": "<operation_id>", "reasonCode": "inc_drain_worker"}
  ```
  Poll `GET /api/admin/operators/<operator_id>/exports?support_reference=<SUPPORT_REF>` until `activeOperationCount == 0` and `lifecycleState` reaches a terminal state (`canceled`, `interrupted`, `failed`, `complete`, or `partial`). If the job completed during the race, immediately run `invalidate` on `<operation_id>`.

### Step 4 — Retry cleanup and confirm released capacity

```bash
POST /api/admin/operators/<operator_id>/exports/actions
{"action": "retry_cleanup", "reasonCode": "inc_reclaim_spool"}
```

Verify in the action reply and a follow-up `GET /api/admin/operators/<operator_id>/exports`:
- `deferredCount == 0`
- `cleanupBacklogCount == 0` and `cleanupAlertActive == false`
- `reservedBytesAfter` / `reservedBytes` dropped to the expected baseline (`capacityAlertActive == false`)

If `deferredCount > 0`, an active stream is still draining (capped at 5 minutes, or immediate if invalidated). Re-run `retry_cleanup` once readers finish. If spool removal still fails due to host disk/permissions, inspect the Operator host filesystem per [backup-restore-and-maintenance.md](backup-restore-and-maintenance.md) without opening or copying any encrypted spool file.

### Step 5 — Verify independent recovery before closing the incident

Before closing any export incident or resuming admissions, confirm that workspace recoverability is intact:

1. Check `GET /api/admin/operators/<operator_id>/integrity` and confirm `backup_ready: true` with a recent `last_point_id` / `last_verified_at` (and `status: "ok"` unless an unrelated Tier 2 finding is already tracked).
2. Confirm no export files (`exports.sqlite`, `spool.key`, `.csv-exports/`) leaked into host recovery points or `.epmb` packages (guaranteed by backup staging exclusions).
3. If the incident required restarting the Operator container, capture and verify a fresh off-host backup **before** container restart per [backup-restore-and-maintenance.md](backup-restore-and-maintenance.md).

### Step 6 — Resume admissions when safe

```bash
POST /api/admin/operators/<operator_id>/exports/actions
{"action": "resume", "reasonCode": "inc_resolved_resume"}
```

Confirm `admissionsSuspended: false`, `capacityAlertActive: false`, and `cleanupAlertActive: false`.

---

## 4. Revocation & Lifecycle Fence Matrix

| Trigger | Export Grants & Receipts | Running Generation | Active Download Stream | Available Artifacts |
| --- | --- | --- | --- | --- |
| **Ordinary single-session sign-out** | Revoked for that session only | Continues for still-authorized Primary | Aborted for that session | Remain available to other authorized Primary sessions |
| **Sign-out everywhere** (`revoke` all devices / `revoke_member_sessions`) | All grants/receipts for member revoked | Interrupted & fenced | Aborted immediately | Invalidated & scheduled for cleanup |
| **Member removed** (`remove_member`) | All grants/receipts for member revoked | Interrupted & fenced | Aborted immediately | Invalidated & scheduled for cleanup |
| **Primary ownership transfer** (`accept_primary_transfer`) | Outgoing Primary's grants/receipts revoked (even if other sessions kept) | Interrupted & fenced | Aborted immediately | Outgoing Primary's artifacts invalidated; new Primary never inherits them |
| **Workspace disable / rebind / drain / restore / break-glass transfer** | All workspace export grants/receipts revoked | Interrupted & fenced (workspace generation advances) | Aborted immediately | All prior-generation artifacts invalidated & cleaned |
| **Periodic ~60s sweep & startup reconciliation** | Expired receipts/grants ignored on lookup | Abandoned jobs marked `interrupted` on boot | Natural expiry honors 5-min active-stream grace | Expired artifacts marked `expired`, cleaned up, reservations released; 30-day detail compaction & 12-month retention applied |

## 5. Full records and partial exports

Full records describes catalog availability. A custom selection or a partial result can still show that heading. Ask the Primary to check the inventory locally. Use only the support reference and sanitized diagnostics.

- For missing message text, check whether content was selected. Draft text also requires unsent drafts. Required parent rows contain only identifying fields.
- For missing files, distinguish attachment bytes from metadata. Only permitted associations are listed. Storage availability reflects the last recorded state. For integrity issues use the separate evidence verification workflow.
- For a blocked source or failed reference, follow the incident procedure above. Preserve independent successful datasets. A missing Money file means unavailable financial results, never zero income. Once the source is healthy the Primary can retry failed categories from a fresh snapshot.
- Never reconstruct records from audit history or ask for screenshots containing private data. Confirm cleanup releases the reservation and verify independent recovery before closing the incident.
