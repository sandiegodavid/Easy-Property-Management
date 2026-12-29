# `epm-ctl` Declarative Host Release & Cutover Runbook

Operational runbook for building immutable hosted releases, cutting existing VMs (`epm-h07-candidate` and Pilot 0 `epm-h02-host`) over to `/opt/epm/releases/current`, and running day-2 `inspect`, `plan`, `apply`, `verify`, `rollback`, and `cleanup` with [`application/scripts/epm-ctl`](../../../application/scripts/epm-ctl).

- **Host inventories:** [`application/deploy/hosts/candidate.json`](../../../application/deploy/hosts/candidate.json) (`candidate` → `epm-h07-candidate` / `epmdemo.xyz`) · [`application/deploy/hosts/pilot0.json`](../../../application/deploy/hosts/pilot0.json) (`pilot0` → `epm-h02-host` / `stedana.com`)
- **Live cutover status:** Both `candidate` and `pilot0` completed first-time cutover to `/opt/epm/releases/current` + GCP Artifact Registry (`epm-hosted`, `epm-hosted-bundles`) with zero drift on **2026-12-29**; GitHub Actions WIF (`github-actions`/`github-oidc`, `epm-release-builder`) is configured.
- **Related runbooks:** [Pilot 0 release rollout](pilot0-release-rollout.md) · [Hosted zero-operator redeploy](hosted-redeploy.md) · [Backup, restore & maintenance](backup-restore-and-maintenance.md) · [Post-deploy smoke gate (`SMOKE-01`–`SMOKE-05`)](../../active/HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md)

---

## When to Use `epm-ctl` vs. Interactive Wizards

| Task | Tool | Notes |
| --- | --- | --- |
| Read-only host inspection & drift check | `application/scripts/epm-ctl inspect` / `verify` | Enforces GCP instance-ID + `/srv/epm/data` disk-UUID fencing. |
| Compatible in-place release rollout (Admin + canary + cohort) | `application/scripts/epm-ctl plan` → `apply` | Enforces pre-restart backups (15-min freshness), canary-first upgrade, and mandatory `SMOKE-01`–`SMOKE-05` gating before cohort rollout. |
| Instant rollback to previous release | `application/scripts/epm-ctl rollback` | Atomically restores `/etc/epm/previous-release.json` and `/opt/epm/releases/previous`. |
| Dry-run & prune unreferenced images, staged releases, and venvs | `application/scripts/epm-ctl cleanup [--apply]` | Protects active + previous pins across all pointer/unit/container sources. |
| Destructive zero-operator wipe (wipe operators + R2 recovery bucket) | [`epm-hosted-redeploy.sh`](hosted-redeploy.md) | `epm-ctl apply --mode redeploy-zero-op` refuses to run while live operators remain; use `epm-hosted-redeploy.sh` to wipe operators & R2 first. |
| Provision a new operator without live email | [`epm-hosted-add-operator.sh`](../../../application/scripts/epm-hosted-add-operator.sh) | Interactive Admin **Add Operator** + test-inbox claim flow. |

---

## 1. One-Time Prerequisites & First-Time Host Cutover

Existing hosts (`epm-h07-candidate` and `epm-h02-host`) that were originally deployed with `epm-hosted-redeploy.sh` / `epm-pilot0-rollout.sh` need the one-time setup below before `epm-ctl` can drive them over IAP SSH.

### 1.1 Create GCP Artifact Registry Repositories (Once per GCP Project)

[`build_hosted_release.py`](../../../application/scripts/build_hosted_release.py) pushes Docker images to `gcp.artifact_registry_repo` (defined in `application/deploy/hosts/<target>.json`) and uploads `epm-host-bundle-<tag>.tar.gz` to the companion Generic repository (`<docker-repo>-bundles`):

```bash
export PROJECT_ID="project-47b72bb7-ba90-42c9-910"
export REGION="us-west1"

# 1. Immutable Docker repository for epm-admin and epm-operator images
gcloud artifacts repositories create epm-hosted \
  --project="$PROJECT_ID" \
  --location="$REGION" \
  --repository-format=docker \
  --immutable-tags \
  --description="Immutable hosted EPM Admin & Operator OCI images"

# 2. Companion Generic repository for pre-merged host bundles (epm-host-bundle-<tag>.tar.gz)
gcloud artifacts repositories create epm-hosted-bundles \
  --project="$PROJECT_ID" \
  --location="$REGION" \
  --repository-format=generic \
  --description="Pre-merged hosted EPM host-agent/runtime bundles"
```

### 1.2 Grant IAM Roles & Configure GitHub Actions WIF

1. **CI Release Builder service account** (for [`.github/workflows/build-hosted-release.yml`](../../../.github/workflows/build-hosted-release.yml) with `push=true`):
   - Grant `roles/artifactregistry.writer` on both `epm-hosted` and `epm-hosted-bundles`.
   - Bind Workload Identity Federation to your repository (`principalSet://iam.googleapis.com/.../attribute.repository/<owner>/<repo>`).
   - Set these two GitHub repository secrets (zero static JSON keys):
     - `GCP_WORKLOAD_IDENTITY_PROVIDER` — full WIF provider resource name
     - `GCP_RELEASE_BUILDER_SA` — release builder service account email
2. **Target GCE VM service accounts** (`epm-h07-candidate` and `epm-h02-host`):
   - Grant `roles/artifactregistry.reader` on both `epm-hosted` and `epm-hosted-bundles` so root `docker pull` and `gcloud artifacts generic download` succeed on the VM without static credentials.
   - Verify the VM OAuth scopes allow Artifact Registry reads (either `cloud-platform` or `devstorage.read_only` + Artifact Registry API enabled).

### 1.3 Prepare Each Existing GCE Host (One-Time)

`epm-ctl` executes the host reconciler over IAP SSH as:

```text
sudo env PYTHONPATH=/opt/epm/releases/current /opt/epm/host-agent/bin/python -B -m app.modules.host_agent.infrastructure.reconciler
```

Run these one-time checks on the target VM (`epm-h07-candidate` or `epm-h02-host`):

```bash
export TARGET_VM="epm-h07-candidate"   # or epm-h02-host
export PROJECT_ID="project-47b72bb7-ba90-42c9-910"
export ZONE="us-west1-b"

gcloud compute ssh "$TARGET_VM" --project="$PROJECT_ID" --zone="$ZONE" --tunnel-through-iap --command='
  set -e
  # 1. Configure root Docker auth for Artifact Registry (required for sudo docker pull)
  sudo gcloud auth configure-docker us-west1-docker.pkg.dev --quiet

  # 2. Verify host-agent Python can import pydantic (required by reconciler_contracts)
  sudo /opt/epm/host-agent/bin/python -c "import pydantic; print(\"pydantic:\", pydantic.__version__)"

  # 3. Verify Artifact Registry read access from the VM
  sudo gcloud artifacts repositories describe epm-hosted-bundles \
    --project=project-47b72bb7-ba90-42c9-910 --location=us-west1 --format="value(name)"

  # 4. Ensure /opt/epm/releases and /var/lib/epm exist with strict ownership
  sudo install -d -o root -g root -m 0755 /opt/epm/releases
  sudo install -d -o root -g root -m 0700 /var/lib/epm
'
```

> [!NOTE]
> If `/opt/epm/host-agent/bin/python` lacks `pydantic` on an older host-agent install, upgrade `/opt/epm/host-agent` from the current repo wheel or verify the venv includes the locked host-agent dependencies before proceeding.

### 1.4 Build the First Immutable Release (`release-<tag>.json`)

Choose either GitHub Actions (recommended) or a local workstation build:

**Option A — GitHub Actions (recommended, builds native Linux AMD64):**
1. Open **Actions → Build Hosted Release Artifacts** ([`build-hosted-release.yml`](../../../.github/workflows/build-hosted-release.yml)).
2. Click **Run workflow** with:
   - `release_tag`: e.g. `h07-20261229-r1` (candidate) or `pilot0-20261229-r1` (Pilot 0)
   - `target`: `candidate` or `pilot0`
   - `push`: `true` (Artifact Registry) or `false` (offline break-glass `images-<tag>.tar` + `epm-host-bundle-<tag>.tar.gz`)
3. Download the workflow artifact `release-<tag>` to a local directory (e.g. `~/epm-releases/<tag>/`), which contains `release-<tag>.json` and `epm-host-bundle-<tag>.tar.gz`.

**Option B — Local CLI build (from `application/`):**

```bash
cd application

# Artifact Registry push (requires gcloud auth configure-docker us-west1-docker.pkg.dev)
PYTHONPATH="apps/server:." .venv/bin/python -B scripts/build_hosted_release.py \
  --release-tag "h07-20261229-r1" \
  --target candidate \
  --architecture amd64 \
  --lock /private/tmp/epm-agent-bundle/dependencies.lock \
  --wheelhouse /private/tmp/epm-agent-bundle/wheelhouse \
  --output-dir /private/tmp/epm-release-out \
  --push

# Or offline break-glass archive (emits images-<tag>.tar + epm-host-bundle-<tag>.tar.gz + release-<tag>.json)
PYTHONPATH="apps/server:." .venv/bin/python -B scripts/build_hosted_release.py \
  --release-tag "h07-20261229-r1" \
  --target candidate \
  --architecture amd64 \
  --lock /private/tmp/epm-agent-bundle/dependencies.lock \
  --wheelhouse /private/tmp/epm-agent-bundle/wheelhouse \
  --output-dir /private/tmp/epm-release-out \
  --local-archive
```

### 1.5 Bootstrap `/opt/epm/releases/current` on an Existing Host (One-Time)

Until `/opt/epm/releases/current` exists on the VM, `epm-ctl` cannot import `app.modules.host_agent.infrastructure.reconciler` from `PYTHONPATH=/opt/epm/releases/current`. Seed it **once** without restarting any live containers:

```bash
export TARGET_VM="epm-h07-candidate"       # or epm-h02-host
export TAG="h07-20261229-r1"
export BUNDLE_LOCAL="/private/tmp/epm-release-out/epm-host-bundle-${TAG}.tar.gz"
export BUNDLE_SHA="$(shasum -a 256 "$BUNDLE_LOCAL" | awk '{print $1}')"

# 1. Copy the verified host bundle onto the VM
gcloud compute scp "$BUNDLE_LOCAL" "${TARGET_VM}:/tmp/epm-host-bundle-${TAG}.tar.gz" \
  --project=project-47b72bb7-ba90-42c9-910 --zone=us-west1-b --tunnel-through-iap

# 2. Unpack & activate /opt/epm/releases/current -> <TAG> (zero container restarts)
gcloud compute ssh "$TARGET_VM" --project=project-47b72bb7-ba90-42c9-910 --zone=us-west1-b --tunnel-through-iap --command="
  set -e
  TMP_BOOTSTRAP=\$(mktemp -d /tmp/epm-bootstrap.XXXXXX)
  tar -C \"\$TMP_BOOTSTRAP\" -xzf '/tmp/epm-host-bundle-${TAG}.tar.gz'
  sudo env PYTHONPATH=\"\$TMP_BOOTSTRAP\" /opt/epm/host-agent/bin/python -B \
    -m app.modules.host_agent.infrastructure.release_staging stage \
    --archive '/tmp/epm-host-bundle-${TAG}.tar.gz' \
    --expected-sha256 '${BUNDLE_SHA}' \
    --expected-tag '${TAG}'
  sudo env PYTHONPATH=\"\$TMP_BOOTSTRAP\" /opt/epm/host-agent/bin/python -B \
    -m app.modules.host_agent.infrastructure.release_staging activate \
    --release-tag '${TAG}'
  rm -rf \"\$TMP_BOOTSTRAP\" '/tmp/epm-host-bundle-${TAG}.tar.gz'
  ls -la /opt/epm/releases/current
"
```

If `/etc/epm/current-release.json` does not exist yet on the VM, seed it from the currently running containers (still zero restarts):

```bash
gcloud compute ssh "$TARGET_VM" --project=project-47b72bb7-ba90-42c9-910 --zone=us-west1-b --tunnel-through-iap --command='
  sudo test -f /etc/epm/current-release.json || \
    sudo env PYTHONPATH=/opt/epm/releases/current /opt/epm/host-agent/bin/python -B \
      -m app.modules.host_agent.infrastructure.release_manifest seed-from-live
'
```

### 1.6 Verify Cutover Readiness (Read-Only)

From the repository root:

```bash
application/scripts/epm-ctl inspect --target candidate
application/scripts/epm-ctl plan --target candidate --release /private/tmp/epm-release-out/release-h07-20261229-r1.json
```

Once `inspect` and `plan` return clean structured output, the host is cut over to `epm-ctl`. Always complete the first live `apply` + `verify` + `rollback` drill on `candidate` (`epm-h07-candidate`) before cutting over `pilot0` (`epm-h02-host`).

---

## 2. Day-2 Operations

Run all `epm-ctl` commands from the repository root. Pass `--json` to any verb for machine-readable output.

### 2.1 Inspect Live State & Verify Zero Drift

```bash
# Read-only live host state (pointers, symlinks, containers, unit diffs, backup freshness, disk space)
application/scripts/epm-ctl inspect --target candidate

# Assert zero drift against /etc/epm/current-release.json (exit 0 = converged, exit 2 = drift)
application/scripts/epm-ctl verify --target candidate

# Optional: also run SMOKE-01..05 against the target's canary_slug
application/scripts/epm-ctl verify --target candidate --run-smoke \
  --smoke-storage-state /path/to/canary-storage-state.json
```

### 2.2 Plan & Apply a Standard Rollout (`--mode rollout`)

1. **Compute the read-only plan:**
   ```bash
   application/scripts/epm-ctl plan \
     --target pilot0 \
     --release ~/epm-releases/pilot0-20261229-r1/release-pilot0-20261229-r1.json
   ```
   Review `schema_compat_ok`, `images_to_pull`, `unit_diffs`, `services_to_restart`, `canary_slug`, `cohort_slugs`, and `backup_gates`.

2. **Prepare the canary smoke session state** (required whenever a canary operator is present; `epm-ctl apply` fails closed *before* mutating the host if `--smoke-storage-state` is missing or empty):
   Capture a fresh Playwright `storageState` signed into `https://<canary_slug>.<domain>` per [HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md §2.4](../../active/HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md).

3. **Capture fresh off-host backups if required by the host spec:**
   - For `pilot0` (`require_admin_backup_before_restart: true`), `epm-ctl apply` enforces a verified Admin control recovery point in `admin-recovery.sqlite` newer than **15 minutes** (`900s`) before restarting `epm-h03-identity.service`.
   - Before recreating any Operator container, `epm-ctl apply` automatically runs `/opt/epm/pilot0/operator_backup_runner.py` and refuses to restart the container if off-host backup verification fails.

4. **Apply the release:**
   ```bash
   application/scripts/epm-ctl apply \
     --target pilot0 \
     --release ~/epm-releases/pilot0-20261229-r1/release-pilot0-20261229-r1.json \
     --smoke-storage-state /path/to/demo-a-storage-state.json
   ```
   What happens automatically:
   - Acquires exclusive `/run/epm/reconcile.lock`.
   - Pulls pinned images by digest and stages `/opt/epm/releases/<tag>/`.
   - Atomically renders changed systemd units + `/etc/epm/onboarding.json` (runs `systemctl daemon-reload` only when unit hashes changed).
   - Rotates `/etc/epm/previous-release.json` ← `current-release.json`, writes the new pointer, flips `/opt/epm/releases/current`, and inserts the new Operator release into `admin.sqlite` (`qualified_releases`).
   - Restarts changed host daemons and `epm-h03-identity.service` (waiting for `verify-shared` + Admin health; never runs deny-only `epm-ingress-projection.service` while identity is active).
   - Upgrades **only** `rollout.canary_slug` first, updates `component_deployments` in `admin.sqlite` (`desired_release_id`, `observed_release_id`, `state='applied'`, `observed_at`) after `/health/ready` passes so the Admin portal's **Release** column and detail card reflect the live running release, and executes local `npm run test:smoke` (`SMOKE-01`–`SMOKE-05`).
   - Also catches up `component_deployments` for any already-`in_sync` healthy operators (`plan.catalog_sync_slugs`) without restarting their containers or touching in-flight provisioning jobs.
   - If any smoke check fails, halts immediately with **exit code `5`**, records `outcome="halted_smoke"` in `/var/lib/epm/release-history.jsonl`, leaves the remaining cohort untouched, and prints the exact rollback command.
   - If all 5 smoke checks pass, upgrades the remaining `cohort_slugs` (unless `--skip-cohort` is passed) and runs `verify`.

### 2.3 Offline / Break-Glass Apply (`--local-archive`)

When Artifact Registry is unreachable (or deploying a `build_hosted_release.py --local-archive` build):

```bash
# 1. Copy offline archives onto the target VM
gcloud compute scp \
  /private/tmp/epm-release-out/images-h07-20261229-r1.tar \
  /private/tmp/epm-release-out/epm-host-bundle-h07-20261229-r1.tar.gz \
  epm-h07-candidate:/tmp/ \
  --project=project-47b72bb7-ba90-42c9-910 --zone=us-west1-b --tunnel-through-iap

# 2. Apply referencing the on-host paths
application/scripts/epm-ctl apply \
  --target candidate \
  --release /private/tmp/epm-release-out/release-h07-20261229-r1.json \
  --local-archive /tmp/images-h07-20261229-r1.tar \
  --bundle-archive /tmp/epm-host-bundle-h07-20261229-r1.tar.gz \
  --smoke-storage-state /path/to/demo-a-storage-state.json
```

### 2.4 Zero-Operator Redeploy Convergence (`--mode redeploy-zero-op`)

After wiping operators and emptying R2 via [`epm-hosted-redeploy.sh`](hosted-redeploy.md), you can converge the host to a new release manifest with:

```bash
application/scripts/epm-ctl apply \
  --target candidate \
  --release ~/epm-releases/h07-20261229-r1/release-h07-20261229-r1.json \
  --mode redeploy-zero-op \
  --confirm-zero-op "DELETE CANDIDATE OPERATORS"
```

- Fails closed if `rollout.allow_zero_op_redeploy` is `false`, if `--confirm-zero-op` does not match `DELETE <TARGET> OPERATORS`, or if `admin.sqlite` still has `> 0` live operators.

### 2.5 Roll Back a Release

```bash
# Roll back to /etc/epm/previous-release.json (default)
application/scripts/epm-ctl rollback --target pilot0

# Roll back to a specific staged release tag under /opt/epm/releases/<tag>
application/scripts/epm-ctl rollback --target pilot0 --to pilot0-20261226-r3
```

- Refuses rollback across incompatible `schema_compat` while live operators exist unless `--allow-incompatible-rollback` is explicitly passed.
- Always follow rollback with `application/scripts/epm-ctl verify --target <target> --run-smoke --smoke-storage-state <state.json>`.

### 2.6 Clean Up Obsolete Releases, Images & Venvs

```bash
# Dry-run report (default; deletes nothing)
application/scripts/epm-ctl cleanup --target candidate

# Execute cleanup (always preserves current + previous pins, running containers, and active unit pins)
application/scripts/epm-ctl cleanup --target candidate --apply
```

---

## 3. Exit Codes, Locking & Audit Trail

| Exit Code | Constant | Meaning |
| --- | --- | --- |
| `0` | `EXIT_OK` | Success (and zero drift on `verify`). |
| `1` | `EXIT_ERROR` | Validation, transport, backup-gate, or runtime failure. |
| `2` | `EXIT_DRIFT` | `verify` detected live drift against `/etc/epm/current-release.json`. |
| `3` | `EXIT_IDENTITY_MISMATCH` | GCP VM instance ID or `/srv/epm/data` filesystem UUID did not match `deploy/hosts/<target>.json`. |
| `4` | `EXIT_LOCK_CONTENTION` | Another `epm-ctl` run holds `/run/epm/reconcile.lock`. |
| `5` | `EXIT_SMOKE_FAILED` | Canary `SMOKE-01`–`SMOKE-05` failed; cohort rollout halted automatically. |

- **Concurrency lock:** `/run/epm/reconcile.lock` (non-blocking `flock`).
- **Append-only audit log:** `/var/lib/epm/release-history.jsonl` (`0600 root:root`), recording `timestamp`, `actor` (`$EPM_ACTOR` or local username), `target`, `verb`, `mode`, `from_tag`, `to_tag`, `changed_items`, `smoke_verdict`, `outcome`, and `detail`.

Inspect recent rollout history on a VM:

```bash
gcloud compute ssh "$TARGET_VM" --project=project-47b72bb7-ba90-42c9-910 --zone=us-west1-b --tunnel-through-iap \
  --command='sudo tail -n 10 /var/lib/epm/release-history.jsonl'
```

---

## 4. Troubleshooting

| Symptom | Cause | Resolution |
| --- | --- | --- |
| `ModuleNotFoundError: No module named 'app'` over SSH | Host has not been bootstrapped yet (`/opt/epm/releases/current` is missing). | Complete [§1.5 Bootstrap `/opt/epm/releases/current`](#15-bootstrap-optepmreleasescurrent-on-an-existing-host-one-time). |
| `docker pull ... denied` or `gcloud artifacts generic download` 403 | Missing `roles/artifactregistry.reader` on VM service account or missing root Docker credential helper. | Grant IAM role per [§1.2](#12-grant-iam-roles--configure-github-actions-wif) and run `sudo gcloud auth configure-docker us-west1-docker.pkg.dev --quiet`. |
| `Refusing rollout before mutating host: --smoke-storage-state is required` | Target has a live canary operator and `--smoke-storage-state` was omitted. | Capture a fresh canary Playwright `storageState` and pass `--smoke-storage-state <path>`. |
| Admin backup gate refusal (`admin_control_ok=False` or age `> 900s`) | No verified Admin control recovery point within the last 15 minutes (`pilot0`). | Trigger and verify a fresh control recovery point in `admin-recovery.sqlite` per [backup-restore-and-maintenance.md](backup-restore-and-maintenance.md), then re-run `epm-ctl apply`. |
| Exit code `5` (`halted_smoke`) | Canary failed one or more of `SMOKE-01`–`SMOKE-05`. Remaining operators were not touched. | Inspect Playwright output + canary logs, then run `application/scripts/epm-ctl rollback --target <target>`. |
| Exit code `3` (`EXIT_IDENTITY_MISMATCH`) | Wrong `--target` or VM/disk was recreated with a new ID/UUID. | Stop immediately; verify the live instance ID / disk UUID against `application/deploy/hosts/<target>.json`. |
