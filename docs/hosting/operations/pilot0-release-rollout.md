# Pilot 0 release rollout

Use this runbook to package, deploy, verify and roll back Pilot 0 images on
`epm-h02-host`. Start with the [host connection settings](README.md#live-pilot-0-host-inventory--constants)
and the [announced maintenance procedure](backup-restore-and-maintenance.md#5-announced-shared-maintenance-window--cohort-release-h06-d5).

## Add a new Pilot 0 operator

New operator admission uses the H07 Admin Add Operator wizard, not the release
rollout wizard. From the repository root, run:

```bash
bash application/scripts/epm-hosted-add-operator.sh --target pilot0
```

The script verifies the Pilot 0 VM and data disk, checks H07 onboarding services,
updates the invitee allowlist, and guides **Add operator** in Admin. On Pilot 0,
service synchronization is off by default, and a fresh Admin control recovery
point is verified before the script offers to restart Admin. The wizard waits for
the local-inbox claim URL because live transactional email is disabled; share the
one-time URL with the invitee through the approved private channel. See the
[admission and incident runbook](pilot0-admission-and-incidents.md#2-standard-pilot-0-admission-flow)
for pre-admission checks and failure handling.

Use this release runbook for packaging, qualifying, deploying or rolling back
images for existing workspaces. New admissions and release changes have separate
recovery and smoke gates.

## Choose the rollout path

- **Recommended declarative path (`epm-ctl`):** See the dedicated [`epm-ctl` runbook](epm-ctl-runbook.md) for one-time Artifact Registry + `/opt/epm/releases/current` cutover and full day-2 operations. Build immutable Linux AMD64 images + pre-merged host bundle via `.github/workflows/build-hosted-release.yml` (or `application/scripts/build_hosted_release.py`), then inspect, plan, apply (with enforced pre-restart Admin/Operator backup gates and automatic `SMOKE-01`–`SMOKE-05` canary gating before cohort rollout), verify zero drift, or roll back:
  ```bash
  application/scripts/epm-ctl inspect --target pilot0
  application/scripts/epm-ctl plan --target pilot0 --release release-<tag>.json
  application/scripts/epm-ctl apply --target pilot0 --release release-<tag>.json \
    --smoke-storage-state /path/to/demo-a-storage-state.json
  application/scripts/epm-ctl verify --target pilot0
  application/scripts/epm-ctl rollback --target pilot0
  ```
- **Legacy interactive macOS wizard (`epm-pilot0-rollout.sh`):** Retained for break-glass/offline macOS-packaged rollouts. Reads host defaults from `application/deploy/hosts/pilot0.json` and writes `/etc/epm/current-release.json` + `/etc/epm/previous-release.json`. Review the maintenance and recovery gates below before selecting rollout.
- Confirm schema compatibility before rollout. Both `epm-ctl` and the wizard preserve existing
  workspaces and refuse incompatible `schema_compat` transitions while live operators exist. See the
  [schema upgrade design](../research/SQLITE_SCHEMA_UPGRADE_WORKFLOW_2026-10-31.md).

```bash
bash application/scripts/epm-pilot0-rollout.sh inspect
bash application/scripts/epm-pilot0-rollout.sh rollout
```

## 1. Package Operator & Admin Contexts Locally (macOS → Linux AMD64 VM)

Start from a reviewed source checkout. Run the [local smoke gate](local-dev-and-qualification.md#release-browser-checks)
against the matching synthetic stack before uploading the release. For initial host
or wheelhouse setup, see [host provisioning and packaging](host-provisioning-and-packaging.md).

`epm-h02-host` intentionally does not install `npm` or `uv`. Package the offline Docker build contexts locally on macOS using the VM's pinned `dependencies.lock` and `wheelhouse`, then build the AMD64 OCI images on `epm-h02-host`.

> **Gotcha (macOS `/tmp` Symlink):** On macOS, `/tmp` is a symlink to `/private/tmp`. `hosted_package.py` and `schema_resources.py` reject symlinked parent paths — always pass `/private/tmp/...` paths.

1. **Fetch the pinned lockfile and wheelhouse from `epm-h02-host` (once per dependency lock):**
   ```bash
   mkdir -p /private/tmp/epm-agent-bundle
   gcloud compute ssh "$INSTANCE" --project="$PROJECT_ID" --zone="$ZONE" --tunnel-through-iap \
     --command='sudo tar -C /opt/epm/agent-bundle -cf - dependencies.lock wheelhouse' \
     | tar -C /private/tmp/epm-agent-bundle -xf -
   ```

2. **Build frontend bundles and package both OCI build contexts from `application/`:**
   ```bash
   cd application
   npm run build && npm run build:admin && npm run build:central

   EPM_BUILD_DIR="$(mktemp -d /private/tmp/epm-build.XXXXXX)"

   PYTHONPATH="apps/server:." .venv/bin/python scripts/hosted_package.py \
     --component operator --architecture amd64 \
     --lock /private/tmp/epm-agent-bundle/dependencies.lock \
     --wheelhouse /private/tmp/epm-agent-bundle/wheelhouse \
     --output "$EPM_BUILD_DIR/operator"

   PYTHONPATH="apps/server:." .venv/bin/python scripts/hosted_package.py \
     --component admin --identity --architecture amd64 \
     --lock /private/tmp/epm-agent-bundle/dependencies.lock \
     --wheelhouse /private/tmp/epm-agent-bundle/wheelhouse \
     --output "$EPM_BUILD_DIR/admin"
   ```

3. **Archive without macOS AppleDouble files and upload to `epm-h02-host`:**
   ```bash
   EPM_ARCHIVE="$EPM_BUILD_DIR/contexts.tar.gz"
   EPM_REMOTE_ARCHIVE="/tmp/${EPM_BUILD_DIR##*/}.tar.gz"
   COPYFILE_DISABLE=1 tar --no-xattrs --exclude='._*' \
     -C "$EPM_BUILD_DIR" -czf "$EPM_ARCHIVE" operator admin
   EPM_ARCHIVE_SHA="$(shasum -a 256 "$EPM_ARCHIVE" | cut -d ' ' -f 1)"

   gcloud compute scp "$EPM_ARCHIVE" "$INSTANCE:$EPM_REMOTE_ARCHIVE" \
     --project="$PROJECT_ID" --zone="$ZONE" --tunnel-through-iap
   ```

---

## 2. Build Immutable AMD64 OCI Images on `epm-h02-host`

Set a unique release tag before building offline.

```bash
export RELEASE_TAG="pilot0-$(date -u +%Y%m%d)-candidate"

(
set -e
printf '%s\n' "$RELEASE_TAG" | grep -Eq '^pilot0-[0-9]{8}-[a-z0-9-]+$'
gcloud compute ssh "$INSTANCE" --project="$PROJECT_ID" --zone="$ZONE" --tunnel-through-iap --command="
set -e
printf '%s  %s\n' '$EPM_ARCHIVE_SHA' '$EPM_REMOTE_ARCHIVE' | sha256sum -c -
BUILD_DIR=\$(mktemp -d /tmp/epm-build.XXXXXX)
tar -C \"\$BUILD_DIR\" -xzf '$EPM_REMOTE_ARCHIVE'
printf 'Remote build directory: %s\n' \"\$BUILD_DIR\"

sudo docker buildx build --platform linux/amd64 --network=none --provenance=false \
  --load -t epm-pilot0-operator:$RELEASE_TAG \"\$BUILD_DIR/operator\"

sudo docker buildx build --platform linux/amd64 --network=none --provenance=false \
  --load -t epm-pilot0-admin:$RELEASE_TAG \"\$BUILD_DIR/admin\"

sudo docker image inspect --format '{{.RepoTags}} {{.Id}}' \
  epm-pilot0-operator:$RELEASE_TAG epm-pilot0-admin:$RELEASE_TAG
"
)
```

Record the exact `sha256:...` image IDs printed at the end.

---

## 3. Canary and cohort rollout

1. Record the exact live Operator image IDs, Admin `MANIFEST`, target image IDs,
   registry and effective release assignments. Compare packaged migration resources
   for every affected store and verify the target images against representative
   copies. If compatibility is unknown, hold the release. Confirm Docker health,
   shared identity/relay compatibility, and current backup ownership before changing
   any runtime.
2. Complete the maintenance and fresh verified recovery-point gates. For coupled
   changes, confirm the existing Operator fleet interoperates with the new shared
   identity while it remains on the previous Operator image. Apply the
   [shared Admin/Central pin](#4-roll-live-pilot-0-admin-epm-h03-identityservice)
   and matching relay changes in the same window as Demo A.
3. Recreate only `demo-a`. After readiness, clear the shared write fence for the
   live gate. Verify fresh Google sign-in and
   renewal with unfinished input for any sign-in change. For relay changes confirm
   **Refresh source** on Demo A in Admin. Run the five live smoke checks immediately
   against the updated pairing and record the exact running pins.
4. Continue with the remaining Operator workspaces only after all five checks pass.
   Re-enter maintenance and check recovery points against any newly admitted writes.
   Verify each workspace's readiness, reopen, and run the final live smoke gate before closing
   maintenance. Register a new immutable `qualified_releases` row for future
   admissions if the new image is qualified. Recheck the assigned image separately
   from the running pin.

### Recreate the selected Operator containers

Install matching versions of `operator_backup_runner.py` and `launch_operator.py`
under `/opt/epm/pilot0/` first. Verify the serving image supports forced fresh
captures. Stop if the running version cannot prove a fresh point.

Use the rollout wizard's Operator replacement step for the selected cohort.
For coupled releases, complete the Admin change first. Resolve each image ID,
keep ingress independently fenced, and follow the [restart checks](backup-restore-and-maintenance.md#capture-ownership).
The wizard requires a successful targeted backup before removing each container,
including during rollback. It registers the replacement with
`epm-pilot0-operator@<slug>.service`. Confirm the unit is active and the container
healthy with Docker restart policy `no` before opening ingress for smoke checks.

### Live smoke gate and rollback

From `application/` in the release checkout, use a dedicated authenticated
canary browser session. Protect its Playwright state file with mode `0600`,
keep it outside the repo, and delete it when checks finish.

```bash
EPM_SMOKE_BASE_URL=https://demo-a.stedana.com \
EPM_SMOKE_STORAGE_STATE=/private/path/to/canary-state.json \
npm run test:smoke
```

All [SMOKE-01 through SMOKE-05 checks](../../active/HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md)
must pass. On failure, halt expansion, collect sanitized traces and HTTP/console
evidence, clean up any canary fixtures and restore the previous compatible image
pins for a release-induced defect. Preserve all committed writes after ingress
reopens. Verify readiness and rerun the live gate after rollback.

---

## 4. Roll Live Pilot 0 Admin (`epm-h03-identity.service`)

> **Important (2026-12-24 alignment note):** Both `epm-h02-host` and `epm-h07-candidate` now select the Admin image via `Environment="EPM_ADMIN_IMAGE_SHA=<digest>"` inside `epm-h03-identity.service` (used by `epm-hosted-redeploy.sh`; see [hosted-redeploy.md](hosted-redeploy.md)). Note that legacy in-place helpers (`epm-pilot0-rollout.sh` and `pilot0_release_cleanup.py`) still expect a top-level `MANIFEST = "..."` line in `/opt/epm/h0312/run_identity.py` — verify which selector is active on the VM before running an in-place Admin roll, or update `EPM_ADMIN_IMAGE_SHA` in the systemd unit and `daemon-reload` directly.

1. Back up `/opt/epm/h0312/run_identity.py`, set the verified Admin image ID and restart `epm-h03-identity.service`. Run this only inside the approved maintenance sequence.
   ```bash
   export ADMIN_IMAGE_ID='sha256:<verified-image-id>'
   (
   set -e
   printf '%s\n' "$ADMIN_IMAGE_ID" | grep -Eq '^sha256:[0-9a-f]{64}$'
   gcloud compute ssh "$INSTANCE" --project="$PROJECT_ID" --zone="$ZONE" --tunnel-through-iap --command="
   set -e
   NEW_ID=\$(sudo docker image inspect --format '{{.Id}}' '$ADMIN_IMAGE_ID' | sed 's/^sha256://')
   printf '%s\n' \"\$NEW_ID\" | grep -Eq '^[0-9a-f]{64}$'
   echo \"NEW_ID=\$NEW_ID\"
   sudo /opt/epm/python/bin/python3 -B /opt/epm/pilot0/operator_backup_runner.py --verify-admin
   sudo cp -p /opt/epm/h0312/run_identity.py /opt/epm/h0312/run_identity.py.bak-\$(date -u +%Y%m%dT%H%M%SZ)
   sudo python3 -c '
   import os, re, stat, sys, tempfile
   from pathlib import Path
   p = Path(\"/opt/epm/h0312/run_identity.py\")
   text, n = re.subn(r\"^MANIFEST = \\\"[0-9a-f]{64}\\\"$\", f\"MANIFEST = \\\"{sys.argv[1]}\\\"\", p.read_text(), count=1, flags=re.M)
   assert n == 1, \"MANIFEST line not found\"
   fd, tmp = tempfile.mkstemp(dir=p.parent)
   try:
       with os.fdopen(fd, \"w\") as f:
           f.write(text)
           st = p.stat()
           os.fchown(f.fileno(), st.st_uid, st.st_gid)
           os.fchmod(f.fileno(), stat.S_IMODE(st.st_mode))
           f.flush()
           os.fsync(f.fileno())
       os.replace(tmp, p)
   finally:
       Path(tmp).unlink(missing_ok=True)
   ' \"\$NEW_ID\"
   sudo grep -n '^MANIFEST = ' /opt/epm/h0312/run_identity.py
   sudo /opt/epm/python/bin/python3 -B /opt/epm/pilot0/operator_backup_runner.py --verify-admin
   sudo systemctl restart epm-h03-identity.service
   sleep 20
   sudo systemctl is-active epm-h03-identity.service epm-gateway.service epm-tunnel.service epm-backup-proxy.service epm-host-guardian.service google-cloud-ops-agent.service
   sudo docker ps --format '{{.Names}} {{.Image}} {{.Status}}'
   sudo journalctl -u epm-h03-identity.service --since '2 minutes ago' --no-pager
   "
   )
   ```

2. **Confirm startup succeeded:**
   - All 6 host services report `active`.
   - `docker ps` shows the new Admin container running on the new `NEW_ID` prefix (note: during startup `run_identity.py` briefly runs a temporary inventory container before launching the long-lived Admin container).
   - `journalctl -u epm-h03-identity.service` shows `identitytoolkit bearer refreshed (600s)` with no `verify-shared` failure.

> **Gotcha (`qualified_releases` Immutability):** `admin.sqlite` enforces an `immutable hosted record` trigger on `qualified_releases`. Never `UPDATE` an existing `qualified_releases` row in place; when admitting brand-new Pilot 0 operators on a newer release, `INSERT` a new `release_id` row with the new Operator image digest instead.

### Admin source inspection

The private Host Agent identity relay reads effective access, subscription/active-unit usage (`SUB-002`), and internal SQLite/R2 storage diagnostics (`STORAGE-001.5`) from the bound Operator. Verify **Refresh source** on Demo A and check **Source access** and usage readings against the source. For protocol changes, follow the coordinated [canary sequence](#3-canary-and-cohort-rollout).

---

## 5. Clean Up Temporary Build Artifacts

After live verification, remove the exact local and remote staging paths
created by this release. Retain the pinned dependency cache, rollback snapshot and
images required by the active rollback window.

## 6. Reclaim Disk Space from Old, Unused Releases

When old Pilot 0 OCI images, exited containers, Docker build cache, or legacy qualification directories under `/opt/epm` accumulate on `epm-h02-host`, run the interactive release cleanup wizard from your workstation:

```bash
# Read-only inventory of disk usage and KEEP vs. REMOVABLE items
bash application/scripts/epm-pilot0-release-cleanup.sh inspect

# Interactive cleanup wizard (stopped containers, unused images, build cache, unreferenced /opt/epm dirs)
bash application/scripts/epm-pilot0-release-cleanup.sh cleanup
```

The wizard streams `application/scripts/pilot0_release_cleanup.py` over IAP SSH (no extra files installed on the VM) and enforces automatic protections before every deletion:
- **Never removes** running containers or their images, the active Admin `MANIFEST` image (`/opt/epm/h0312/run_identity.py`), the latest or operator-referenced `qualified_releases` catalog entries in `admin.sqlite`, the offline-build `python:*` base image, core `/opt/epm` runtime directories or anything referenced by `systemd`, `/etc/epm`, symlinks, or running processes, or any `/srv/epm/data` workspace/control/backup data.
- Supports explicit `--keep` rollback image retention and requires typed `DELETE` confirmation for bulk image or `/opt/epm` directory removal.

### Retained Host Dependencies & Cleanup Precautions

When inspecting or pruning files on `epm-h02-host` outside the automated wizard, keep these dependencies intact:

| Area | Retained dependency |
| --- | --- |
| Snap | Keep the active `google-cloud-cli` revision plus any `core24` / `snapd` / CLI revisions still referenced by `/var/lib/snapd/seed/seed.yaml`. |
| `/usr` | Keep `libllvm*` packages supporting installed BPF tools and the running GCP kernel; use `apt` rather than manual file removal. |
| `/opt` | Keep `/opt/epm/h0311-agent` (referenced by `/opt/epm/h0312/qualify_source.py`, `qualify_email.py`, and `qualify_operator_email.py`), the active Host Agent, source inspector, Ops Agent, and pinned Python/Docker build dependencies. |
| Runtime & provisioning | Keep active Operator and Admin images, pinned Docker installation packages in `/var/cache/epm-host/`, host journals, and retained qualification evidence. |

Measure allocated blocks with `du -x` and verify before-and-after filesystem figures with `df -B1`, scanning the root disk and `/srv/epm/data` separately. Before removing any candidate, recheck running processes, Docker bindings, loop devices, mount namespaces, symlinks, and service configuration. Use package-manager removal for package-owned artifacts, prune off-host recovery points only after verifying the latest point for each Operator workspace and Admin control, and verify live services afterward.

## H07 read-only qualification and canary

### Inspect without deployment

Run the [host preflight](../../../application/scripts/h07_preflight.py) from the repository root with existing OS Login credentials and a verified host key. Use the [host constants](README.md#live-pilot-0-host-inventory--constants). Verify the instance ID with `gcloud compute instances describe` before connecting. Stop if it differs. This path deliberately avoids adding SSH keys, uploading files, refreshing capacity or invoking backup jobs.

```bash
ssh -o BatchMode=yes -o StrictHostKeyChecking=yes \
  -o UserKnownHostsFile="$HOME/.ssh/google_compute_known_hosts" \
  -o HostKeyAlias=compute.6955052781247608210 -o IdentitiesOnly=yes \
  -i "$HOME/.ssh/google_compute_engine" \
  -o "ProxyCommand=gcloud compute start-iap-tunnel $INSTANCE 22 --listen-on-stdin --project=$PROJECT_ID --zone=$ZONE --verbosity=error" \
  "$OS_LOGIN_USER@$INSTANCE" sudo -n python3 -B - < application/scripts/h07_preflight.py
```

Set `OS_LOGIN_USER` to the current approved POSIX username from `gcloud compute os-login describe-profile`. Exit 0 means the sampled host checks passed. Exit 1 means blocked. Exit 2 or a connection error means evidence is unavailable. Preserve the sanitized JSON with the release review. The checks use separate read-only snapshots and can race with legitimate updates. Repeat after any change. Never use this output as a capacity publication, proof of off-host contents or rollout authorization.

1. Confirm the current Google Auth Platform audience and exact invitee eligibility privately. Check the configured Google client, callback, project issuer and token audience. Verify authorized domains and investigate any legacy domains separately.
2. Compare the active proxy configuration, tunnel ingress, protected registry, source binding, peer identities and deployed digests against signed inventory. Confirm positive projection acknowledgements separately. Verify runtime limits and fresh measured headroom for all resource dimensions. Count pending reservations once. Treat mismatches as holds.
3. Require valid independent recovery evidence, verified restoration and key recovery. An unchanged workspace needs a matching protected revision and recent assessment. It still requires a fresh off-host point before restart. Resolve every [qualification hold](../design/mvp/h07-8-checkpoint.md) before selecting a canary.

### Approved rollout only

- Require repeat-use sign-off, documented legacy disposition, isolated hosted rehearsal, sender qualification, rollback pins and separate deployment approval. Keep external sends disabled until explicitly authorized. Run all five local smoke checks before packaging.
- Use one approved canary. Validate the exact current registered origin rather than relying on historical domain examples. Follow the backup and maintenance steps above. Verify fresh off-host protection for each affected Operator and Admin before any manual restart, including rollback.
- Immediately after each hosted deployment run the [five smoke checks](../../active/HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md) with the private authenticated canary session. Stop on any failure. Retain redacted failure evidence and clean test records. Confirm unaffected peers, receipts, session continuity and alerts before expansion.
- For a release defect stop new admission, dispatch and claim effects. Preserve reservations, outbox, independent journal, recovery points and signed inventory. Reconcile in-flight effects before retry. Verify the prior digest supports the current stores before reverting. If incompatible, keep automation closed and escalate for reviewed recovery. Repeat all five smoke checks immediately after rollback. Never replay legacy jobs or reset hosted stores under the local reset authorization.

## Isolated H07 candidate rechecks

Use IAP with OS Login and match the [candidate instance ID and data UUID](../design/mvp/h07-8-checkpoint.md#isolated-gcp-replacement) before any writes. The guest disk alias alone cannot distinguish the hosts. Stop on a missing mount, missing store, different image ID, active application or unexpected data. Never run first-boot formatting or point pilot release scripts at this VM.

On the empty candidate only, check all six database files against the original manifest before repeating validation. The initializer can create missing files. As root in `/opt/epm-h078`, inspect `before.sha`, check its recorded hash and verify the mounted stores first. Run `bash check-stores.sh > recheck.sha` and compare with `diff -u before.sha recheck.sha`. Reuse `bash quota-check.sh` only while its scratch project is unassigned. Keep the sender disabled and the candidate tunnel deny-only. The [isolated service and capacity procedure](local-dev-and-qualification.md#isolated-h07-service-and-capacity-checks) uses a separate empty host inventory. Do not reinstall it during rechecks. After any application deployment use the normal backup and smoke gates.
