# Pilot 0 release rollout

Use this runbook to package, deploy, verify and roll back Pilot 0 images on
`epm-h02-host`. Start with the [host connection settings](README.md#live-pilot-0-host-inventory--constants)
and the [announced maintenance procedure](backup-restore-and-maintenance.md#5-announced-shared-maintenance-window--cohort-release-h06-d5).

## Choose the rollout path

- For a schema-compatible Operator release that interoperates with the running shared
  identity service, the interactive macOS wizard offers `rollout`, `inspect`,
  `smoke`, `rollback` and `cleanup`. Review the maintenance and recovery gates
  below before selecting rollout. Skip the optional Admin restart on this path.
  The wizard records previous image IDs and the
  Admin `MANIFEST` in a private snapshot under
  `~/Library/Application Support/EPM/pilot0-rollout/snapshots/`.
- Use the manual sequence for shared Admin/Central, handoff or relay protocol
  changes. The wizard's full path runs its initial canary gate before its optional
  Admin deployment. A coupled release must pass with the new shared service already
  active while the remaining Operator containers are on their previous images.
- Treat the wizard's workspace reinitialization prompt as a disposable fixture
  operation. Keep it off for retained live data. A schema change needs a qualified
  data-preserving upgrade or a schema-compatible release build. See the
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

Recreate only the selected containers using `/etc/epm/pilot0-operators/registry.json`. Compare the installed `/opt/epm/pilot0/launch_operator.py` with the example and preserve the current mounts, bindings, network and runtime flags.

> **Gotcha (Do Not Pass `--health-cmd`):** `Dockerfile.operator` already embeds an exec-form `HEALTHCHECK` against `127.0.0.1:8081/health/live`. Do **not** pass `--health-cmd` to `docker run` when recreating containers — overriding it with shell-escaped quotes causes Docker to mark healthy containers `(unhealthy)`.

```bash
export OPERATOR_IMAGE_ID='sha256:<verified-image-id>'
export TARGET_SLUGS='demo-a' # Use explicit remaining slugs only after the canary passes.

(
set -e
printf '%s\n' "$OPERATOR_IMAGE_ID" | grep -Eq '^sha256:[0-9a-f]{64}$'
printf '%s\n' "$TARGET_SLUGS" | grep -Eq '^[a-z0-9-]+(,[a-z0-9-]+)*$'
gcloud compute ssh "$INSTANCE" --project="$PROJECT_ID" --zone="$ZONE" --tunnel-through-iap --command="
sudo python3 - << 'PY'
import json, subprocess, time
from pathlib import Path

IMAGE = '$OPERATOR_IMAGE_ID'  # exact sha256: image ID from the offline build
wanted = set('$TARGET_SLUGS'.split(','))
CENTRAL_UID = 65532
reg = json.loads(Path('/etc/epm/pilot0-operators/registry.json').read_text())

ops = [(op_id, op) for op_id, op in reg['operators'].items() if op['workspace_slug'] in wanted]
if {op['workspace_slug'] for _, op in ops} != wanted:
    raise SystemExit('Unknown slug in TARGET_SLUGS.')
for op_id, op in ops:
    slug = op['workspace_slug']
    ctr_name = f'epm-op-{slug}'
    net_name = f'epm-op-{slug}'
    op_ip = op['ip']
    op_dir = f'/etc/epm/pilot0-operators/{op_id}'
    print(f'Recreating {ctr_name} ({op_id}, {op_ip})...')
    subprocess.run(['docker', 'rm', '-f', ctr_name], check=False, capture_output=True)
    stale = Path(f'/run/epm-operator-sockets/{op_id}/{op_id}.sock')
    if stale.exists():
        stale.unlink()
    subprocess.run([
        'docker', 'run', '-d', '--name', ctr_name, '--restart', 'unless-stopped',
        '--pull', 'never', '--user', f'{CENTRAL_UID}:{CENTRAL_UID}',
        '--network', net_name, '--ip', op_ip,
        '--read-only', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
        '--tmpfs', '/tmp:rw,nosuid,nodev,noexec,size=32m',
        '--mount', f'type=bind,source={op_dir},target=/control,readonly',
        '--mount', f'type=bind,source=/srv/epm/data/workspace/{op_id},target=/data/workspace',
        '--mount', f'type=bind,source=/srv/epm/data/control/{op_id},target=/data/control',
        '--mount', f'type=bind,source=/srv/epm/data/scratch/{op_id},target=/data/scratch',
        '--mount', 'type=bind,source=/run/epm-central-identity,target=/run/epm-central-identity',
        '--mount', f'type=bind,source=/run/epm-operator-sockets/{op_id},target=/run/epm-identity-sockets',
        '--entrypoint', '/bin/sh', IMAGE, '-ec',
        'rm -f /run/epm-identity-sockets/*.sock; mkdir -m 700 /tmp/epm-identity-sockets; exec /opt/epm/venv/bin/python -B -m app.modules.hosted_access.infrastructure.operator_entry --configuration /control/deployment.json --tls-key /control/tls.key --tls-certificate /control/tls.pem',
    ], check=True)

time.sleep(35)
print(subprocess.check_output(['docker', 'ps', '--format', '{{.Names}} {{.Image}} {{.Status}}'], text=True))
PY
"
)
```

Verify both readiness and Docker health:
- `docker ps` reports `(healthy)` for every `epm-op-<slug>` container.
- Inside each container, `GET http://127.0.0.1:8081/health/ready` returns `200 {"status":"ready"}`.

### Live smoke gate and rollback

From `application/` in the release checkout, use a dedicated authenticated
canary browser session. Protect its Playwright state file with mode `0600`,
keep it outside the repo, and delete it when checks finish.

```bash
EPM_SMOKE_BASE_URL=https://demo-a.epmdemo.xyz \
EPM_SMOKE_STORAGE_STATE=/private/path/to/canary-state.json \
npm run test:smoke
```

All [SMOKE-01 through SMOKE-05 checks](../../active/HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md#5-rollout-integration--passfail-gate)
must pass. On failure, halt expansion, collect sanitized traces and HTTP/console
evidence, clean up any canary fixtures and restore the previous compatible image
pins for a release-induced defect. Preserve all committed writes after ingress
reopens. Verify readiness and rerun the live gate after rollback.

---

## 4. Roll Live Pilot 0 Admin (`epm-h03-identity.service`)

`epm-h03-identity.service` runs `/opt/epm/h0312/run_identity.py`, which pins the Admin container image via the top-level `MANIFEST` constant (64-hex `sha256` without the `sha256:` prefix).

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

The private Host Agent identity relay reads effective access and logical usage from the bound Operator. Verify **Refresh source** on Demo A and check **Source access** and **Free usage** against the source. For protocol changes, follow the coordinated [canary sequence](#3-canary-and-cohort-rollout).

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

# Interactive 6-stage cleanup wizard (stopped containers, unused images, build cache, /tmp, unreferenced /opt/epm dirs)
bash application/scripts/epm-pilot0-release-cleanup.sh cleanup
```

The wizard streams `application/scripts/pilot0_release_cleanup.py` over IAP SSH (no extra files installed on the VM) and enforces automatic protections before every deletion:
- **Never removes** running containers or their images, the active Admin `MANIFEST` image (`/opt/epm/h0312/run_identity.py`), the latest or operator-referenced `qualified_releases` catalog entries in `admin.sqlite`, the offline-build `python:*` base image, core `/opt/epm` runtime directories or anything referenced by `systemd`, `/etc/epm`, symlinks, or running processes, or any `/srv/epm/data` workspace/control/backup data.
- Supports explicit `--keep` rollback image retention and requires typed `DELETE` confirmation for bulk image or `/opt/epm` directory removal.

## 7. December 2, 2026 Host Cleanup Record

This records what was removed from `epm-h02-host` on December 2, 2026 (Pacific). Sizes are measured changes in filesystem free space. The root disk and the separate `/srv/epm/data` disk are reported separately. Off-host pruning reclaimed storage in R2.

| Cleanup | Filesystem | Space reclaimed |
| --- | --- | ---: |
| Retired release images, stopped containers, staging and build cache | Root | About 9 GB |
| Disabled Cloud CLI revision and obsolete quota test directories | Root | 588 MiB |
| Cached Ops Agent package | Root | 111.3 MiB |
| Old release staging, qualification payloads and APT archives under `/var` | Root | 672.6 MiB |
| Synthetic fixtures under `/srv/epm/data/qualification` | Data disk | 2.15 GiB |
| `/usr` and `/opt` inspections | Root | 0 bytes |

### Removed files and directories

| Area | Paths and artifacts removed |
| --- | --- |
| Retired releases | 17 stopped Operator containers, 27 unused Pilot 0 Operator and Admin image tags, unused Docker build cache, and 30 retired Demo A build directories and archives under `/tmp/epm-demo-a-*`. |
| Local rollback copies | Eight `active.bak-*` trees in the Demo A, Demo C and WWJDF workspace directories under `/srv/epm/data/workspace/`. The Demo C and WWJDF copies of `active/database/property-management.sqlite.pre-lease-form`. The old Admin catalog snapshot directory `/var/backups/epm-release-catalog/wwjdf-support-7q_rud9b`. |
| Obsolete scripts | Ten dated `run_identity.py` backup or pre-release copies under `/opt/epm/h0312/` and `/opt/epm/pilot0/launch_operator.py.before-assigned-image-20261125`. The live scripts remained in place. |
| Cloud CLI | Disabled revision `521` was removed with `snap remove google-cloud-cli --revision=521`. The leftover cache link to the same snap inode under `/var/lib/snapd/cache/` was removed after the revision was deregistered. |
| Quota laboratory | Eight unmounted `/var/lib/epm-quota-qualification-*` directories containing sparse `shared.ext4` images and lab fixtures. |
| APT downloads | `/var/cache/apt/archives/google-cloud-ops-agent_2.73.0~ubuntu24.04_amd64.deb` was removed first. A later `apt-get clean` cleared the remaining downloaded packages in `/var/cache/apt/archives/`. The installed Ops Agent stayed active. |
| Host-agent staging | `/var/tmp/epm-h0311-r3/{admin.oci.tar,operator.oci.tar,host-agent.tar.gz,agent-bundle,agent-runtime}`. The other staging records and logs remained in place. |
| Old qualification archives | `/var/tmp/h02-{source,capacity-source,acceptance-source}-*.tar` and `/var/tmp/h02-current-5-agent.tar.gz`, 12 files in total. |
| Service qualification | The `tools/` and `application/` payloads in `/var/lib/epm-service-qualification-gi8jbebz/` and `/var/lib/epm-service-qualification-jsec9jjp/`. Both `result.json` files and service logs were retained. |
| Data-volume qualification | Synthetic `workspace/`, `control/`, `scratch/` and `image/` payloads, where present, from five `h02-capacity-*`, six `h04-sizing-*` and two `epm-quota-qualification-*` runs under `/srv/epm/data/qualification/`. Capacity progress files, profiles and logs were retained. The directory dropped from 2.16 GiB to 4.7 MiB. |

Twenty older off-host recovery points and 389 unreferenced encrypted chunks were also pruned. The latest point for each Operator workspace and Admin control was verified after deletion. Admin retained three withdrawn release records for audit and offered the latest Operator release as its only qualified choice. [Cohort rollout and recovery verification](../../ui/live-interaction-test-results-2026-12-02-cohort-rollout.md#cleanup)

### Retained and why

| Area | Retained dependency |
| --- | --- |
| Snap | Cloud CLI revision `525` was active. Revision `519` and the older `core24` and `snapd` revisions remained referenced by `/var/lib/snapd/seed/seed.yaml`. |
| `/usr` | `libllvm18` supports the installed BPF tools. `libllvm19` supports the tooling for the running GCP kernel. Only the running kernel was installed and APT offered zero automatic removals. |
| `/opt` | `/opt/epm/h0311-agent` is still referenced by the installed `/opt/epm/h0312/qualify_source.py`, `qualify_email.py` and `qualify_operator_email.py` scripts. The active Host Agent, source inspector, Ops Agent, pinned Python and Docker build dependencies were retained. |
| Runtime and provisioning | The active Operator and Admin images, pinned Docker installation packages in `/var/cache/epm-host/`, host journals and qualification evidence were retained. |

For future cleanup, measure allocated blocks with `du -x` and verify the before-and-after filesystem figures with `df -B1`. Scan the root disk and the data volume separately. Before removing a candidate, recheck running processes, Docker bindings, loop devices, mount namespaces, symlinks and service configuration. Use package-manager removal for package-owned artifacts and verify live services afterward.
