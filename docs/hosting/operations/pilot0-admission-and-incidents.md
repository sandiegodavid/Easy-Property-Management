# Pilot 0 Admission, Capacity Review, Incident Triage & Retirement

**Owner:** `DC Technology` (`dctech92130@gmail.com`)

**Scope:** H07 Admin Add Operator admission, capacity checks, safe retry/seed failure handling, alert triage, runtime repair, audited break-glass, and 7-day workspace retirement on `epm-h02-host` (`stedana.com`).

**Worksheet:** [PILOT_0_COST_AND_OPS_WORKSHEET.md](../qualification/reports/PILOT_0_COST_AND_OPS_WORKSHEET.md)

---

## 1. Pre-Admission Gate (Per Invited Operator)

1. **Verified Capacity Headroom (No Arbitrary Count Cap):**
   - Check Admin **Cohort Overview** and host metrics (`disk/percent_used`, `memory/percent_used`, `cpu/utilization`).
   - Confirm qualified physical disk, inode, and RAM headroom remain above reserve margins (`r2-sqlite-v1` flat SQLite profile `1 GiB / 64 MiB / 1.25 GiB` once `STORAGE-001` is live; historical Pilot 0 sizing pins in `HOSTED_MVP_H04_9_FREE_SIZING.json` + `HOSTED_MVP_H05_9_RECOVERY_SIZING.json`).
   - Five operators is an initial test target, **not** a hard cap. Admit a 6th+ operator only if qualified host resources permit; if capacity is unknown, stale, or exhausted, leave the request `Pending` (`Capacity review required`) and never overcommit.
2. **Google OAuth Testing Allowlist:**
   - Add the invited operator's exact Google email to **GCP Console → project `project-47b72bb7-ba90-42c9-910` → Google Auth Platform → Audience → Test users** (limit: 100 test users).
3. **Pilot 0 Disclosure (Zero Paid Claims):**
   - Confirm the operator understands Pilot 0 is Free, invitation-only, best-effort support, 24h nightly backup objective with platform-managed encryption keys (not zero-knowledge), encrypted cloud object storage with fair-use limits for uploaded evidence (`STORAGE-001`), shared announced maintenance window, and no contractual SLA.

### 1.1 Refresh or Revise Host Capacity

If **Add operator** reports an unavailable or stale capacity observation, check the snapshot revision, observation time, completeness, and referenced profile in Admin’s database. Compare the observation time with the profile’s maximum age. A fresh observation can still be unavailable if shared usage exceeds a pinned reserve.

1. On the GCP host, measure CPU affinity, available RAM, process use, and free bytes and inodes on both boot and data mounts. Verify that the data mount is the expected project-quota filesystem. Match live Operator containers and workspace, control, and scratch trees to the Admin commitments. Measure attributable usage from cgroups, allocated filesystem blocks and inodes, and identifiable container logs. Charge unattributed usage to shared consumption. Keep all existing reservations in the calculation.
2. Build a new observation using the resource accounting in `application/deploy/hosted-mvp/gcp/capacity_observer.py`. In one Admin transaction, recheck the profile, snapshot and commitment revisions, save the per-Operator observations, and publish a strictly newer snapshot with `record_capacity_snapshot`. Read the result back. If measurement or reconciliation fails, leave admission closed and diagnose the failure. Do not extend the old timestamp without new measurements.
3. If measured use requires a reserve change, review and register a new immutable profile revision, preserve the recovery reserve and per-Operator budget unless separately approved, and publish a fresh snapshot referencing that revision (see [README.md](README.md#live-pilot-0-host-inventory--constants) for current live reserves and active headroom).
4. Run the existing admission planner with a proposed pending commitment using the pinned Free budget. A preview does not reserve capacity. Submit in Admin only after confirming the result and reload the form to pick up the latest snapshot. Admission rechecks the profile and commitments in its own transaction.

Periodic capacity observation runs automatically via `epm-h07-capacity.service` (`capacity_observer.py`). Use the manual procedure above only when investigating stale/failed observations or registering a revised capacity profile.

---

## 2. Standard Pilot 0 Admission Flow

Use the current H07 Admin Add Operator wizard from the repository root:

```bash
bash application/scripts/epm-hosted-add-operator.sh --target pilot0
```

The wizard targets `epm-h02-host` and runs without live transactional email. It verifies the VM instance ID and `/srv/epm/data` UUID over IAP, checks the onboarding configuration and services (read-only by default), and guides these steps:

1. Enter the invitee's Google email and workspace slug. Add the exact email to Google OAuth Audience **Test users** if needed.
2. Confirm the H07 onboarding services are active. Use `--sync-services` only when intentionally deploying their checked-in scripts and units.
3. Add the email to the qualification allowlist and reload ingress projection and Admin. On Pilot 0, the wizard verifies a fresh clean Admin control recovery point before the Admin restart and asks for confirmation before changing host state.
4. In Admin, submit **Add operator** with the display name, invited email, slug, support contact, and initial data choice (**Empty workspace** or **Sample portfolio**). Review the assignment, then select **Create and invite**.
5. Wait for the local-inbox claim URL. The wizard polls provisioning and prints the one-time URL when available. Because live email remains disabled, share the URL with the invitee through the approved private channel; do not open it in the support browser.

If provisioning does not produce a claim URL, stop and inspect the wizard's reported safe stage in Admin. Do not create a second assignment, repeat **Create and invite**, or manually construct a claim URL. Resolve the original operation before retrying.

Record start time, actor, and elapsed Admin minutes in [PILOT_0_COST_AND_OPS_WORKSHEET.md](../qualification/reports/PILOT_0_COST_AND_OPS_WORKSHEET.md). The older `epm-pilot0-add-operator.sh` manual flow is legacy and is not the standard H07 admission path.

### Transfer Operator Email (Onboarding Handoff)

When an operator workspace is initially provisioned and populated (properties, tenants, leases, balances) under an onboarding/admin Gmail and then handed off to the real owner's Gmail, run the interactive transfer wizard from your workstation:

```bash
bash application/scripts/epm-pilot0-transfer-email.sh
```

The wizard preserves the existing `workspace_id`, `workspace_slug`, and workspace data while walking through:
1. Confirming the new owner's exact Google email is in the GCP **Google Auth Platform → Audience → Test users** allowlist and selecting the target `OPERATOR_ID` / `WORKSPACE_SLUG`.
2. Capturing a fresh off-host backup via `/opt/epm/pilot0/operator_backup_runner.py` before restarting the container.
3. Revoking active `access_sessions`, disabling `access_meta`, clearing the prior bound `subject`, updating `invited_email` / `email_key` in `admin.sqlite` (`setup_state = 'ready_for_claim'`) and `access.sqlite`, incrementing `access_epoch` / `session_generation` / `revision`, revoking prior open `invitations`, relaunching via `launch_operator.py`, and restarting `epm-h03-identity.service`.
4. Issuing/delivering a new invitation in Admin-lite, syncing `assignment_revision`, binding the new owner's verified Firebase UID from `managed_identity_sessions` after their first Google sign-in, and verifying container health + public HTTPS ingress.

### Exception Handling (Safe Retry & Seed Failure)
- **Lost Create / Provision response:** Do not create a second assignment or submit **Create and invite** again. Inspect the original operation and provisioning stage in Admin. Resume or retry only through the original Admin operation after confirming its current state.
- **Interrupted fresh seed:** Keep business ingress held and follow the H07 provisioning recovery procedure. Never replay a seed over live business data or manually enable the workspace.

---

## 3. Alert Triage Matrix & Support Break-Glass

| Alert Source | Signal | First-Response Action |
| --- | --- | --- |
| **Backup Overdue / Failure** (`epm_hosted_recovery_alerts`) | `backup_overdue`, `backup_failed`, `backup_unknown` | Inspect Cloud Logging for `hosted_recovery_alert` (operator ID, error code, consecutive failures). Check `epm-backup-proxy.service`, R2 reachability, and Cloud KMS IAM. Do not clear until a verified recovery point succeeds and `backup_recovered` emits. |
| **Host Guardian Containment** (`epm_host_guardian_containment`) | `runtime_containment_attention` | Inspect `journalctl -u epm-host-guardian.service` for contained container and reason. Verify no cross-operator breach; repair runtime before re-enabling ingress. |
| **Disk / Inode / RAM / CPU Headroom** | Disk/Inodes `> 80%`, RAM `> 85%`, CPU `> 85%` (10m) | Pause new Pilot 0 admissions immediately. Inspect per-tree `repquota -P /srv/epm/data`, Docker logs, and container RSS. Clear only after headroom returns below thresholds. |
| **Host-Loss Heartbeat** (`epm-pilot0-host-heartbeat`) | Uptime check failed `> 5m` | Check `epm-h02-host` VM status, `epm-tunnel.service`, and `epm-gateway.service`. If host is lost, run whole-host recovery in [backup-restore-and-maintenance.md](backup-restore-and-maintenance.md) (4h RTO objective). |
| **Module Integrity Degradation (Tier 2)** | `module_integrity_degraded` log or `/health/ready` `degradedModules != []` | Capture/verify a fresh off-host backup first (`operator_backup_runner.py --slug <slug> --force`). Inspect findings in **Admin → Operator Detail → Workspace integrity & remediation**; obtain written operator consent (H06 D10) and fresh TOTP MFA (`<= 15 min`) before executing an allowlisted repair (`finance.void_superseded_prepaid_check` or `operator.reconcile_or_quarantine_recovery_record`). See [backup-restore-and-maintenance.md §6](backup-restore-and-maintenance.md#6-handling-production-workspace-validation-failures-workspace_invalid--tier-2-degraded-modules). |

### Audited Support Break-Glass Policy (H06 D10)
1. **Metadata-Only Default:** Support inspects only non-content operational metadata (status, backup freshness, error codes, quota usage, redacted logs).
2. **Consented Troubleshooting:** Any broader troubleshooting requires explicit written operator consent (retained in ticket), recorded reason/actor/expiry in `admin_audit`, and zero offline decrypt or key export.
3. **Post-Incident Audit:** Verify temporary access is revoked on expiry and log elapsed support minutes in the Pilot 0 worksheet.

### Download Operator SQLite Snapshot (Consented Troubleshooting)

**Purpose:** Safely capture a consistent, read-only snapshot of a hosted Pilot 0 operator's business database (`/srv/epm/data/workspace/<operator_id>/active/database/property-management.sqlite`) so support can reproduce and debug a customer-reported issue locally without stopping the live container or risking WAL corruption.

**When to use:** Only when metadata/logs are insufficient and the operator has given explicit written consent under the break-glass policy above.

**Run from the repository root:**

```bash
bash application/scripts/epm-pilot0-download-db.sh
```

**What the wizard does:**
1. **Consent & Target Selection:** Prompts for confirmation of explicit operator consent, connects to `epm-h02-host` via IAP SSH, lists recent operators from `admin.sqlite`, and captures `OPERATOR_ID`, `WORKSPACE_SLUG`, and the local output path (defaulting to `~/Downloads/<workspace_slug>-<timestamp>.sqlite`, outside the git repository).
2. **Hot-Backup Snapshot on Host:** Runs Python's `sqlite3.Connection.backup()` in read-only URI mode (`?mode=ro`) to create a self-contained snapshot in `/tmp` with all committed WAL changes merged cleanly, verifies `PRAGMA quick_check == ok`, and sets `0600` permissions for your SSH user.
3. **IAP SCP Download & Cleanup:** Downloads the snapshot via `gcloud compute scp --tunnel-through-iap`, deletes the temporary file on `epm-h02-host`, and runs a local `PRAGMA quick_check`.

**After troubleshooting:**
- Inspect or run local reproduction against the downloaded `.sqlite` file (do **not** copy customer data into the repository).
- Delete the local `.sqlite` file once the issue is resolved and record the troubleshooting session in the Pilot 0 worksheet / `admin_audit`.

**Written consent template (send and retain reply in ticket before running):**

```text
Subject: Request for Temporary Support Access to Troubleshoot Your Workspace (<workspace_slug>)

Hi <Operator Name>,

To investigate and reproduce the issue you reported (<brief description of issue / ticket #>), we need your written permission to temporarily inspect a read-only copy of your workspace database (<workspace_slug>).

Under our Pilot 0 support policy:
- Purpose & Scope: Used solely to reproduce and diagnose <brief description of issue>.
- Actor: <Your Name / Support Email> (Stedana / DC Technology).
- Duration / Expiry: Temporary troubleshooting window ending no later than <YYYY-MM-DD> (or upon issue resolution, whichever comes first).
- Handling & Deletion: The temporary copy will be stored only on the support engineer's local workstation during troubleshooting and permanently deleted once investigation is complete. No backup encryption keys are exported.

Please reply to this email confirming:
"I authorize Stedana support (<Your Name>) to capture and inspect a temporary read-only copy of my <workspace_slug> workspace database to troubleshoot <brief description of issue> until <YYYY-MM-DD>."

Thank you,
<Your Name>
Stedana (dctech92130@gmail.com)
```

---

## 4. Deliberate Workspace Retirement (7-Day Hold — H06 D10)

Never hard-delete an active or newly retired workspace immediately:
1. **Day 0 (Disable & Fence):** Disable the operator in Admin (revokes sessions and fences ingress). Capture one final verified recovery point via `epm-backup-proxy` and confirm `manifest_sha256` is recorded.
2. **Days 0–7 (Hold Window):** Retain disabled workspace data and encrypted R2 recovery points for **7 full days** (reversible via operator-authenticated re-enable/restore).
3. **Day 7+ (Final Retirement & Verified Cleanup):** Run explicit `retire_resources` through host-agent. Verify container removal, `ext4` project-quota tree cleanup (`cleanup_verified_at` recorded in `inventory.sqlite`), R2 prefix cleanup (once `STORAGE-001` is active, run `host_agent/infrastructure/evidence_erasure.py` to delete both `epm-evidence` and `epm-backups` deployment-scoped prefixes and verify 0 remaining objects), and Google OAuth Testing allowlist removal. Record completion in `admin_audit` and the Pilot 0 worksheet.

## H07 first-canary gate and incident handling

H07 Add Operator is the current Pilot 0 admission path. The first admitted operator remains a canary: complete the first claim and immediately pass all five [live smoke checks](../../active/HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md) before admitting additional operators. Never send a live invitation to test a local assignment.

For a stalled automatic assignment, record the operation reference and last verified stage. Check worker health, capacity, source access epoch, protection receipts and the sender journal for that generation. If delivery is uncertain, reconcile the original provider key before considering reissue. Do not create another operator, copy an invitation into a ticket or manually enable a workspace.

For rollback, block new submissions, stop external dispatch and automatic claims, fence outstanding workers and preserve the registry, provider history, assignment volumes and reservations. Check existing sessions and unrelated operators. Reconcile each effect before reviewed takeover. For a control restore, follow the [restore hold](../design/mvp/recovery.md#automated-onboarding-after-control-restore) before restarting dispatch.

### H07 preflight triage

Run the [read-only checks](pilot0-release-rollout.md#h07-read-only-qualification-and-canary). Keep the operator's existing access intact while investigating.

| Condition | Support response | Evidence before clearing |
| --- | --- | --- |
| Active source, pending reservation, incomplete provision | Quarantine new placement. Count the reservation once. Never retry creation or resend an invite to repair registry state. | Signed comparison of assignment, runtime, source epoch, ingress, image, operation and ledger |
| Capacity stale or larger than the machine | Report no verified slots. Request a separately authorized measurement and publication. | Current measured profile and headroom including recovery and pending work |
| Unknown identity eligibility or route mismatch | Hold the invitation. Escalate privately to the identity owner. | Exact approved account and origin, projection receipt and matching source |
| Missing, overdue or inconsistent point | Block restarts and deployment. Notify recovery owner. | Verified off-host recovery and fresh protection before restart |
| Uncertain provider result | Reconcile the original generation and key. Keep delivery closed. | Independent journal agrees with provider and registry, suppression checked |

Record UTC time, opaque operation reference, stage, owner and resolution. Deduplicate incidents by operation and stage. Close only after verifying recovery and the recovery notification. Never attach account lists, raw callback URLs, cookies or sender secrets.
