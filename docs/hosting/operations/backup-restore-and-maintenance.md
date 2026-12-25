# Off-Host Backup, Restore, Maintenance Windows & Host-Loss Recovery

This guide covers the nightly backup schedulers, async protection summary relay, Operator workspace restore, Admin clean-runtime repair, whole-host control-loss reconstruction, and shared Pilot 0 maintenance windows.

---

## 1. Nightly Backup Schedulers & Async Protection Relay

### Capture ownership

| Job | Owner | Schedule |
| --- | --- | --- |
| Pilot 0 Operator capture | Host-side `epm-operator-backup.timer` → `epm-operator-backup.service` | 02:00, 08:00, 14:00, 20:00 UTC with up to 10 minutes of jitter and catch-up after downtime. This is the capture-only schedule observed on the live host. |
| Operator protection watchdog | Operator container | Hourly, with a 28-hour overdue threshold. Protected config defaults `backup_capture_owner` to `host`. When set to `operator`, the container also owns the jittered daily capture. |
| Admin control backup | Shared Admin/Central container | Independent jittered daily capture and hourly watchdog. Scope and recovery are described in [Admin control recovery](identity-and-admin-recovery.md#3-admin-control-plane-recovery-damaged-adminsqlite-d5). |

Pilot 0 serves Operator containers as UID/GID `65532:65532` without the backup
proxy mount. The [host runner](../../../application/deploy/hosted-mvp/gcp/operator_backup_runner.py)
selects active operators using `/etc/epm/pilot0-operators/registry.json` and host inventory.
It skips workspaces with verified unchanged protection. For a due capture it quiesces
the serving container and temporarily gives the isolated worker the registered
per-operator UID and file ownership. The worker uses the pinned image, private
deployment config, writer lock and Unix backup proxy. The proxy uses `SO_PEERCRED`
to authorize the exact workspace. Only running Operators are eligible. The runner
restores ownership and checks Admin access, service state and stop holds before
restarting. Missing authorization prevents startup. The protection relay resumes
after restart.

- Use `--slug <slug> --force` for a fresh targeted capture. Stop on any failure.
- A current in-progress maintenance notice or `/run/epm-notices/stop-<slug>`
  prevents startup. Maintain an independent ingress and write fence until ready
  for smoke testing. End the notice and release authorized holds before restarting.
- Before changing Admin or restarting it, obtain a fresh control backup.
  `operator_backup_runner.py --verify-admin` checks the latest retained verified
  point is at most 15 minutes old and control protection is clean. It does
  not create a point. If verification fails, refresh protection before retrying.

Inspect loaded units and logs on the host before assuming a schedule has changed:

```bash
sudo systemctl list-timers --all 'epm-operator*backup*'
sudo systemctl show epm-operator-backup.timer -p NeedDaemonReload
sudo systemctl cat epm-operator-backup.timer epm-operator-backup.service
sudo journalctl -u epm-operator-backup.service -n 30 --no-pager
sudo /opt/epm/python/bin/python3 -B /opt/epm/pilot0/operator_backup_runner.py --dry-run
```

To capture a point for one workspace, run the same runner with
`--slug <slug> --force` during a coordinated window. This can briefly stop the
serving container. Confirm the resulting verified point and container readiness.

### Async Protection Summary Relay (`POST /internal/recovery-status`, H06 D7)
- `shared_identity_entry.py` binds `<socket_directory>/recovery-status.sock` (`0660`) on startup and enforces `SO_PEERCRED` UID (`host_relay_uid`) + Ed25519 signature verification against `SourceRegistry` before upserting `workspace_recovery_status` in `admin.sqlite`. The relay uses the receiving clock for its observation timestamp, accepts a validity window of up to five minutes, and rejects reported timestamps more than 30 seconds ahead.
- Each Operator deployment JSON sets:
  ```json
  {
    "recovery_status_socket": "/run/epm-identity-relay/recovery-status.sock",
    "alert_webhook_url": "https://<OPTIONAL_PUBLIC_HTTPS_WEBHOOK>",
    "maintenance_notice_path": "/run/epm/maintenance-notice.json"
  }
  ```
- `alert_webhook_url` is optional (non-HTTPS, redirecting, loopback, link-local, or private-IP URLs fail closed at startup); alerts always emit to structured JSON logs (`epm.hosted_recovery.alerts`) for Cloud Monitoring.
- If the relay or Admin is unreachable, `UnixSummaryPublisher` times out after `5s`, logs a warning, and never blocks or invalidates a workspace backup.

### Nightly late-fee assessment status

On a qualified nightly assessment path, check **Money → Late fees** for the
latest attempt and **Settings → Data and backup** for independently verified
backup protection. A failed or timed-out assessment can appear alongside a
healthy backup. Look for the redacted `nightly_late_fee_assessment` outcome and
timestamps in runner or Operator logs. A separate status-save warning can explain
an older result in the UI. After restore, the previous incarnation's result is
unavailable until a new nightly attempt. See the [recovery contract](../design/mvp/recovery.md#late-fee-assessment-before-nightly-backup).

### Qualify the nightly assessment runner

The host timer split is implemented and synthetically qualified. The current
capture-only timer still owns all four Pilot 0 slots. Before enabling the split:

1. In an announced window, verify the pinned canary image includes
   `app.bootstrap.pilot0_backup` and the correct workspace schema. Install the
   release-matched runner and compare its proposed units against the loaded units.
2. Exercise the installed runner with `--nightly --slug demo-a` on the synthetic
   canary while the Finance write fence is clear and no rollout or restore is in progress. Measure stop-to-healthy time and verify both its assessment status and
   the off-host R2/KMS point. Use isolated restore validation to verify the ledger.
   Check that a capture-only interim job leaves the assessment record alone.
3. Once qualified for the cohort, coordinate switching the schedules. Use
   `epm-operator-nightly-backup.timer` at 02:00 UTC, and
   `epm-operator-backup.timer` at 08:00, 14:00 and 20:00 UTC. Both share the host
   backup lock. Reload systemd, verify both loaded schedules, and confirm the next
   triggers. Nightly processing visits clean workspaces too because fees can become
   due with time. Expect a short stop and restart for each due workspace.
4. Record evidence using the [nightly qualification matrix](../design/mvp/recovery.md#nightly-assessment-qualification)
   and run all [five live smoke checks](../../active/HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md).
   Hold wider rollout if any gate fails. Until the split is qualified, a missing
   assessment result on the existing capture-only path is expected.

---

## 2. Day-2 Operator Workspace Restore & Minimal Recovery Mode

> **Hard Security Rule (H05 D1 / D10):** There is **no** Admin offline decrypt or customer workspace restore bypass. Workspace restores are strictly Operator-authorized with strong step-up authentication.

- **Normal Mode Restore:** Operator opens **Settings → Data and backup**, selects a verified point (latest by default), clicks **Preview restore**, completes fresh Google/email-link strong step-up (10-min step-up / 10-min preview / 5-min confirm TTLs), confirms rollback, signs in fresh after session revocation, inspects data, and clicks **Accept restored workspace**.
- **Corrupt Business DB (Minimal Recovery Mode):** The Operator container automatically boots into Minimal Recovery Mode (`503 recovery_mode_active` on business routes; never initializes an empty DB). The Operator signs in and completes the same Preview → Step-Up → Confirm → Fresh Sign-In → Accept flow.
- **Lost Browser Response:** Use **Check restore status** (`GET /api/hosted/recovery/operations/{operationId}`) to inspect the original restore phase before retrying.
- **Restored File Layout & `STORAGE-001` Reference-Only Backups:** `ChunkedAeadBackupEngine.restore_point()` stages databases at `<destination_dir>/<db.filename>` into a fresh `incarnation-N` (retaining `prior-N` for 7 days). Once `STORAGE-001.3` (`epm-hosted-recovery-v2-r2-refs`) is active on hosted workspaces, backups reference R2 evidence objects via wrapped `evidence_keys` and signed `evidence-refs.json` rather than duplicating blob bytes, restore runs 4-state R2 integrity reconciliation (`verified` / `verification_pending` / `missing` / `quarantined`, with operator retry via **Settings → Verify pending evidence**), and detached portable exports stream through `/srv/epm/export-spool` (`portable_export.py`).

---

## 3. Admin Clean-Runtime Repair (`repair_runtime`)

When an Operator container fails healthchecks or needs a clean runtime rebuild:
1. Keep ingress **held/closed** (or recovery-mode only).
2. In Admin-lite → select Operator → **Runtime repair**, check the explicit confirmation box and click **Repair runtime** (`POST /api/admin/operators/{operatorId}/repair-runtime`).
3. Verify completion via **Check operation status** (`GET /api/admin/operations/{operationId}`).
4. **Invariants:** `repair_runtime` preserves the original `operator_id`, `workspace_id`, UID/GID, and private SQLite/files volumes, and **never** silently initializes an empty business database over a damaged store (if corrupt, the repaired container boots into Minimal Recovery Mode with `EPM_RECOVERY_MODE_REQUIRED=1`).

---

## 4. Whole-Host Control Loss Reconstruction CLI

On a clean replacement host with `epm-backup-proxy.service` connected to R2 + Cloud KMS and `/run/epm/admin-recovery-authority.json` mounted (4-hour RTO engineering objective):

```bash
cd application
PYTHONPATH=apps/server /opt/epm/host-agent/bin/python -B \
  -m app.modules.hosted_admin.infrastructure.admin_recovery \
  --admin-recovery-db /srv/epm/data/host/admin-recovery/admin-recovery.sqlite \
  --bootstrap-authority /run/epm/admin-recovery-authority.json \
  --control-root /srv/epm/data/host/admin-control \
  --scratch-root /srv/epm/data/host/admin-scratch \
  --backup-proxy-socket /run/epm-backup-proxy/backup-proxy.sock \
  --backup-proxy-uid 940 \
  --kms-key-ref projects/project-47b72bb7-ba90-42c9-910/locations/us-west1/keyRings/epm-h05-recovery/cryptoKeys/admin-control-kek
```

This reconstructs the control catalog from immutable R2 manifests, restores `admin.sqlite` + `host_inventory.sqlite` into a fresh `incarnation_id` (leaving prior in-flight operations inert and revoking prior sessions), and requires explicit reconciliation of host bindings before reopening ingress.

---

## 5. Announced Shared Maintenance Window & Cohort Release (H06 D5)

Pilot 0 uses a single shared cohort maintenance window (per-operator scheduling and canary automation are deferred to H10). Operator containers and offline jobs mount the host directory `/run/epm-notices` at `/run/epm` and read `maintenance-notice.json` **read-only** (`0644`, `root:root`, `<= 8 KiB`); always update it atomically (`tmp` + `os.replace`).

### Prerequisites
1. Build immutable Admin OCI image, Operator OCI image, and Host Agent archive from pinned source.
2. Pass all 9 `image_schema.json` cases and record exact `sha256:` manifest digests.
3. Verify forward-only schema compatibility across all 6 SQLite store families (no destructive downgrade).

### Phase 1 — Announce Window (`>= 24` Hours Before Start)
1. Publish `state: "announced"` atomically (`window_start_utc` and `window_end_utc` are integer UTC epoch-millisecond timestamps matching `MaintenanceNoticeDocument`):
   ```bash
   sudo python3 -c '
   import json, os, time
   now_ms = int(time.time() * 1000)
   doc = {
       "active": True,
       "state": "announced",
       "window_start_utc": now_ms + 86_400_000,
       "window_end_utc": now_ms + 88_200_000,
       "message": "Scheduled platform maintenance for all Pilot 0 workspaces (30 minutes).",
   }
   os.makedirs("/run/epm", exist_ok=True)
   tmp = "/run/epm-notices/maintenance-notice.json.tmp"
   with open(tmp, "w", encoding="utf-8") as f:
       json.dump(doc, f, indent=2); f.write("\n")
   os.chmod(tmp, 0o644)
   os.replace(tmp, "/run/epm-notices/maintenance-notice.json")
   '
   ```
2. Email all active Pilot 0 operators from `dctech92130@gmail.com` with the exact UTC/local start and end window.
3. Confirm the unobtrusive `HostedMaintenanceBanner` appears in the Operator shell header and Settings without blocking normal work.

### Phase 2 — Enter Maintenance, Drain & Capture Pre-Update Points
1. Atomically update `/run/epm-notices/maintenance-notice.json` to `"state": "in_progress"` with `"message": "Updating your workspace. Unfinished drafts are preserved."` (Operator UI displays **`Updating your workspace`** while preserving unfinished local drafts).
2. Allow in-flight HTTP writes to complete cleanly.
3. Capture and verify fresh pre-update off-host points for Admin control and every active Operator workspace before stopping containers for the release. The supported host backup runner may briefly stop the workspace to take its point. Confirm the Admin catalog points to the active control binding and its manifest verifies in R2. Stop the rollout if the binding, point, or verification is missing.

### Phase 3 — Apply Pinned Release & Verify Readiness
1. Use the [canary and cohort procedure](pilot0-release-rollout.md#3-canary-and-cohort-rollout) with exact pinned digests. Coordinate shared identity and protocol updates before the integrated canary gate.
2. Verify loopback health probes (`GET http://127.0.0.1:8081/health/live` and `/health/ready` → `200`) on Admin and every active Operator container.
3. Confirm `epm-gateway.service`, `epm-tunnel.service`, `epm-backup-proxy.service`, `epm-host-guardian.service`, `epm-h03-identity.service`, and `google-cloud-ops-agent.service` are `active`.
4. **Rollback Rule:**
   - **Before reopening ingress:** If any container fails readiness/schema validation, roll back to the previous pinned digest while retaining the pre-update verified recovery point.
   - **After reopening ingress:** **Never** perform destructive data rollback. Preserve all post-reopen writes. Revert only to an image compatible with the current store state.

### Phase 4 — Reopen for smoke checks and close the window
1. After each activation, verify readiness, then clear the applicable maintenance
   fence before running browser smoke checks. The shared `in_progress` notice
   blocks canary writes as well. Atomically clear `/run/epm-notices/maintenance-notice.json`:
   ```bash
   sudo python3 -c '
   import json, os
   doc = {"active": False, "state": "announced", "window_start_utc": None, "window_end_utc": None, "message": None}
   tmp = "/run/epm-notices/maintenance-notice.json.tmp"
   with open(tmp, "w", encoding="utf-8") as f:
       json.dump(doc, f, indent=2); f.write("\n")
   os.chmod(tmp, 0o644)
   os.replace(tmp, "/run/epm-notices/maintenance-notice.json")
   '
   ```
2. Verify the Operator UI clears maintenance state and drafts remain intact. Run
   all five live checks against Demo A before continuing. Before the next cohort
   activation, re-enter maintenance and repeat the drain and recovery-point
   checks, accounting for any writes admitted during canary verification.
3. After the last activation and smoke pass, log actual outage duration (seconds), pinned digests, and Admin minutes in [PILOT_0_COST_AND_OPS_WORKSHEET.md](../qualification/reports/PILOT_0_COST_AND_OPS_WORKSHEET.md).

---

## 6. Handling Production Workspace Validation Failures (`workspace_invalid` & Tier 2 Degraded Modules)

Startup validation is split into two tiers (see [Module-Scoped Integrity & Support-Approved Remediation Design](../../active/MODULE_SCOPED_INTEGRITY_AND_SUPPORT_REMEDIATION_DESIGN.md)):

- **Tier 1 (`workspace_invalid` — structural/Alembic/FK/audit failure):** The container stays alive for diagnostics (`/health/live` returns `200`, `/health/ready` returns `503`), and all workspace APIs return `503`.
- **Tier 2 (per-module data/command invariant failure):** Unrelated modules continue serving `200 OK`, `/health/ready` returns `200` with `{"status": "degraded", "degradedModules": [...]}`, financial/recovery modules (`finance`, `owner_accounting`, `operator_recovery`) fail closed (`503 module_degraded`), and non-financial modules stay read-only (`X-EPM-Module-Degraded`).

**Never** wipe user data, suppress schema validation, or hand-edit production SQLite tables (which breaks `audit_events`, `command_operations`, and revision/fingerprint chains).

1. **Preserve state and diagnose first:**
   - Capture or verify a fresh off-host backup before making changes (`/opt/epm/pilot0/operator_backup_runner.py --slug <slug> --force` for Operators).
   - For Tier 2 degraded modules on hosted, open **Admin → Operator Detail → Workspace integrity & remediation** (`admin.stedana.com`) and click **Inspect integrity** to view non-PII findings, `findingDigest`, `backupReady`, and allowlisted suggested actions (requiring fresh TOTP MFA `<= 15 min` and written operator consent per H06 D10 before applying).
   - **Allowlisted Tier 2 actions:**
     - `finance.void_superseded_prepaid_check`: voids a `scheduled` prepaid check whose rent expectation is already voided or has active rent receipt allocations.
     - `operator.reconcile_or_quarantine_recovery_record`: reconciles a failing `operator_recovery_records` row to its authoritative committed domain receipt when present, or transitions it to terminal `status = 'quarantined'` while closing any open uncommitted `command_attempt_fences` and preserving immutable `operator_operations` and `audit_events` history.
   - Inspect container logs to get the exact `MigrationSchemaError` / `ProductSchemaError`, and run the read-only diagnostic CLI against the workspace (or a **copied** snapshot) to pinpoint the failing check or row IDs without mutating the store:
     ```bash
     /opt/epm/venv/bin/python -B -m app.platform.diagnose_workspace /path/to/property-management.sqlite
     ```
2. **Apply a data-preserving forward fix:**
   - **Tightened rule rejecting valid historical rows:** Move the new validation to the **new-write ingress only** (so historical rows and `operator_recovery` fingerprints remain valid) and roll out the hotfix image.
   - **Write-path bug leaving inconsistent rows:** Fix the write-path guard first, add a **new forward Alembic migration** under `application/database/sqlite-migrations/versions/` (never edit released migrations in place) that deterministically reconciles affected rows (or update the validator if the historical state is valid), and verify `validate_latest_schema` passes on a copy of the production snapshot before rolling out.
3. **Rollback fallback:**
   - If a just-deployed release wrote corrupt state before any post-deploy user writes can be migrated forward, roll back to the prior pinned image and restore from the pre-deploy off-host backup using Section 2.
