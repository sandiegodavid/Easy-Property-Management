# `epm-ctl` — Declarative Host Release & Configuration Reconciler Design

- **Status:** PR 1–PR 4 complete & review-verified (`13/13`, `10/10`, `12/12`, `15/15` = `50/50` findings resolved; 2026-12-25)
- **Scope:** Hosted GCE + Docker + systemd operations (`epm-h07-candidate` / `epmdemo.xyz`, Pilot 0 `epm-h02-host` / `stedana.com`, and future multi-host VMs). Standalone local/demo mode is unaffected.
- **Owning & Related Documents:**
  - [Hosted Live Architecture](../hosting/ARCHITECTURE.md)
  - [Kubernetes Replacement Evaluation](../hosting/research/KUBERNETES_REPLACEMENT_EVALUATION_2026-12-25.md)
  - [Hosted Redeploy Runbook](../hosting/operations/hosted-redeploy.md)
  - [Pilot 0 Release Rollout Runbook](../hosting/operations/pilot0-release-rollout.md)
  - [Post-Deploy Canary Smoke Gate (`SMOKE-01`–`SMOKE-05`)](HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md)
  - [H07 Remaining Production Rollout Gates](h07-8-qualification.md)

---

## 1. Problem Statement & Verified Live Drift

EPM's hosted infrastructure stays on **GCE VMs + Docker Engine + systemd** (see [Kubernetes Replacement Evaluation](../hosting/research/KUBERNETES_REPLACEMENT_EVALUATION_2026-12-25.md)), but current deployment and maintenance rely on **~11.3k LOC** of imperative bash/Python scripts (`epm-pilot0-rollout.sh`, `epm-hosted-redeploy.sh`, `epm-hosted-add-operator.sh`, `epm-pilot0-release-cleanup.sh`, `pilot0_release_cleanup.py`) with concrete drift already present in the codebase:

| Confirmed Drift / Risk | Exact Code Location | Concrete Failure Mode |
| --- | --- | --- |
| **3-way split for active Admin image digest** | [`run_identity.py:47-51`](../../application/deploy/hosted-mvp/gcp/run_identity.py#L47-L51) (`EPM_ADMIN_IMAGE_SHA` w/ stale default `fbd748...`), [`epm-hosted-redeploy.sh:383-396`](../../application/scripts/epm-hosted-redeploy.sh#L383-L396) (`sed -i` on systemd unit), [`epm-pilot0-rollout.sh:469,719`](../../application/scripts/epm-pilot0-rollout.sh#L469) (regex on `MANIFEST = "..."`) | `epm-pilot0-rollout.sh` fails on live hosts using `EPM_ADMIN_IMAGE_SHA`; `run_identity.py` silently falls back to a stale digest and hardcodes `"release_ref": "rel-pilot0-h0610"` at line 528. |
| **Release cleanup cannot read live Admin pin** | [`pilot0_release_cleanup.py:53,172,318`](../../application/scripts/pilot0_release_cleanup.py#L53) (`MANIFEST_RE`) | Regex matches only single-line `MANIFEST = "<64-hex>"` in `run_identity.py`. If Admin is stopped during maintenance, cleanup fails to recognize the active `EPM_ADMIN_IMAGE_SHA` as protected. |
| **Duplicated host constants across bash wizards** | [`epm-hosted-redeploy.sh:35-51`](../../application/scripts/epm-hosted-redeploy.sh#L35-L51), [`epm-hosted-add-operator.sh`](../../application/scripts/epm-hosted-add-operator.sh), [`epm-pilot0-rollout.sh`](../../application/scripts/epm-pilot0-rollout.sh) | Copy-pasted VM names, GCP instance IDs, disk UUIDs, domains, R2 buckets, and paths drift whenever a host changes or a second host is added. |
| **In-place host-agent venv mutation** | [`epm-hosted-redeploy.sh:299-315`](../../application/scripts/epm-hosted-redeploy.sh#L299-L315) | Extracts `app` and `database` piecemeal from **both** Admin and Operator images into `/opt/epm/host-agent-onboarding/lib/python3.14/site-packages/` with `app.bak-redeploy`. Partial failure leaves a mixed runtime with no atomic rollback. |
| **Live-VM Docker builds from macOS tarballs** | [`pilot0-release-rollout.md §1–2`](../hosting/operations/pilot0-release-rollout.md#1-package-operator--admin-contexts-locally-macos--linux-amd64-vm) | Requires fetching `dependencies.lock` + `wheelhouse`, macOS `/private/tmp` symlink workarounds, `COPYFILE_DISABLE=1 tar`, `scp`, and running `docker build` on the live production VM. |
| **Hidden service-ordering footguns & no `plan` diff** | [`hosted-redeploy.md §2.7`](../hosting/operations/hosted-redeploy.md#2-verified-end-to-end-redeploy-sequence-epm-hosted-redeploysh) | Restarting `epm-ingress-projection` after `epm-h03-identity` silently restores deny-only tunnel config. Operators have no read-only `plan` diff or idempotent resume after an SSH drop. |

### 1.1 Comprehensive Wizard Audit (`application/scripts/`, 2026-12-25)

All 7 hosted wizards in `application/scripts/` were audited before starting PR 1:

| Wizard | Status | Confirmed Defects / Action |
| --- | --- | --- |
| `epm-pilot0-add-operator.sh` (706L) | **Obsolete — Retire in PR 1** | Superseded by H07 `epm-hosted-add-operator.sh --target pilot0`. Stale `DEMO_DATASET_SHA256` (`e7e28d2f...` vs live `16dc4da2...`), retired `50 MB` wording, removed pre-H07 `Mark delivered` flow, and legacy `ManualProvisioner` missing `STORAGE-001` `recovery.sqlite` tables. |
| `epm-pilot0-rollout.sh` (1,151L) | **P0 bugs — Fix in PR 1, supersede in PR 4** | (1) Regex-edits `MANIFEST` in `run_identity.py` instead of `/etc/epm/current-release.json`; (2) missing `import os` causes `NameError` at `os.chown` when `operator-defaults.json` updates `workspace.json`; (3) omits `--group-add` + `/srv/epm/export-spool` bind mount present in `launch_operator.py` (breaking `STORAGE-001` streamed exports); (4) `/health/ready` check omits `degradedModules == []` assertion; (5) lacks host inventory loading and H07 service checks. |
| `epm-pilot0-release-cleanup.sh` + `pilot0_release_cleanup.py` | **P0 safety gap — Fix in PR 1** | (1) `MANIFEST_RE` misses `EPM_ADMIN_IMAGE_SHA` in `epm-h03-identity.service` and `/etc/epm/{current,previous}-release.json`; (2) `CORE_OPT_PROTECTED` omits `h07-onboarding` and `host-agent-onboarding`; (3) `HOST_SERVICES` omits `epm-h07-*`. |
| `epm-hosted-redeploy.sh` (454L) | **P1 gaps — Patch in PR 1, fold into PR 4** | (1) Clears `operator_principals` only in `/srv/epm/data/host/inventory/inventory.sqlite` (misses `backup-proxy/inventory.sqlite` and `h07-onboarding/inventory.sqlite`); (2) stale rollback message mentions `run_identity.py` instead of `current-release.json`/unit backup; (3) uses `sed -i` on `epm-h03-identity.service` instead of `/etc/epm/current-release.json`; (4) duplicated target constants. |
| `epm-hosted-add-operator.sh` (534L) | **P1 bugs — Fix in PR 1** | (1) `--sync-services` extracts `run_identity.py` into `/opt/epm/h07-onboarding/` without copying it to `/opt/epm/h0312/run_identity.py`; (2) duplicated target constants. |
| `epm-pilot0-transfer-email.sh` (468L) | **P2 stale pre-H07 steps (follow-up)** | Instructs removed pre-H07 `Mark delivered` & manual SQL claim steps and lacks host-inventory fencing; retains valid pre-transfer backup gate. Keep explicitly scoped until Admin reassign/H07 transfer update. |
| `epm-pilot0-download-db.sh` (319L) | **P3 clean break-glass tool (follow-up)** | Sound H06 D10 consent + `sqlite3.Connection.backup()` + `PRAGMA quick_check`. Minor follow-up: load target from `deploy/hosts/<target>.json` with instance-ID/disk-UUID fencing. |

---

## 2. Goals, Non-Goals & Preserved Invariants

### Goals
1. **Single source of truth** for host identity (`deploy/hosts/<target>.json`) and active/previous release pointers (`/etc/epm/current-release.json`, `/etc/epm/previous-release.json`).
2. **Build once, promote identically** via immutable GCP Artifact Registry image digests + one pre-merged host bundle archive (`epm-host-bundle-<tag>.tar.gz`), with a local-archive fallback for offline/break-glass use.
3. **Atomic host-runtime activation & rollback** via versioned `/opt/epm/releases/<tag>/` directories and an atomic `/opt/epm/releases/current` symlink.
4. **Declarative, idempotent convergence (`epm-ctl`)** supporting `inspect`, `plan`, `apply`, `verify`, `rollback`, and `cleanup` with typed JSON contracts — eliminating nested `ssh ... bash -lc '...'` heredocs.
5. **Safety gates enforced in code, not operator memory:** mandatory pre-restart off-host backup verification (`operator_backup_runner.py` / `admin-recovery.sqlite`), strict host instance-ID + disk-UUID fencing, and mandatory post-deploy `SMOKE-01`–`SMOKE-05` canary gating.

### Explicit Non-Goals
- **No Kubernetes, no cluster scheduler, no Ansible requirement on hosts.**
- **No database schema changes** to any of the 6 SQLite stores (`admin`, `admin-recovery`, `host-inventory`, `business`, `hosted-access`, `recovery`).
- **No weakening of host isolation or credentials:** `SO_PEERCRED`, `ext4 prjquota`, `docker restart=no`, `epm-host-guardian`, `LoadCredential`, and zero-secret git manifests remain strictly unchanged.
- **No changes to H07 Admin UI or Operator app logic** — `epm-ctl` governs host deployment, release pointers, systemd/config rendering, rollouts, and cleanup only.
- **No OS base-image provisioning replacement in this slice:** initial Ubuntu VM creation (`install_runtime.sh`, `startup.sh`) remains separate; `epm-ctl` manages already-bootstrapped hosts.

---

## 3. Architecture & Contracts

```text
Developer / CI (macOS or Linux)                         Target GCE Host (epm-h02-host / epm-h07-candidate)
───────────────────────────────                         ──────────────────────────────────────────────────
1. CI builds once (Linux AMD64)                         /etc/epm/
   ├── epm-admin@sha256:<A>      ──► Artifact Registry    ├── current-release.json   (atomic pointer, 0644)
   ├── epm-operator@sha256:<O>   ──► Artifact Registry    ├── previous-release.json  (rollback pointer, 0644)
   ├── epm-host-bundle-<tag>.tgz ──► Artifact Registry    ├── host-services.json     (rendered, 0600)
   └── release-<tag>.json        (immutable manifest)     ├── onboarding.json        (rendered, 0640)
                                                          └── secrets/               (untouched, LoadCredential)
2. Local CLI driver: epm-ctl
   Reads deploy/hosts/<target>.json                     /opt/epm/releases/
   Verifies GCP instance ID + disk UUID                   ├── <prev-tag>/            (immutable bundle)
   Invokes host agent over IAP SSH ─────────────────────► ├── <curr-tag>/            (immutable bundle)
   (typed JSON stdin/stdout; flock)                       └── current -> <curr-tag>  (atomic symlink)

                                                        Host Reconciler: epm-ctl-host
                                                          ├── flock /run/epm/reconcile.lock
                                                          ├── backup gate (admin-recovery + operator_backup_runner)
                                                          ├── atomic unit/config render + conditional daemon-reload
                                                          ├── ordered restart (never runs deny-only over identity)
                                                          └── canary rollout + SMOKE-01..05 gate + drift verify
```

### 3.1 Per-Host Inventory (`application/deploy/hosts/<target>.json`)

Checked into git (`candidate.json`, `pilot0.json`, and any future `host-02.json`). Validated by strict Pydantic model `TargetHostSpec` (`extra="forbid"`). **Never contains secrets, credentials, or PII.**

```json
{
  "schema_version": 1,
  "target": "pilot0",
  "environment": "production",
  "gcp": {
    "project": "project-47b72bb7-ba90-42c9-910",
    "zone": "us-west1-b",
    "vm": "epm-h02-host",
    "instance_id": "6955052781247608210",
    "artifact_registry_repo": "us-west1-docker.pkg.dev/project-47b72bb7-ba90-42c9-910/epm-hosted"
  },
  "host": {
    "data_mount": "/srv/epm/data",
    "data_disk_uuid": "8d2fd2e0-274b-4535-90d5-da78aa6bd9b6",
    "domain": "stedana.com",
    "image_prefix": "epm-pilot0",
    "admin_db": "/srv/epm/data/host/h0312-identity/admin.sqlite",
    "admin_recovery_db": "/srv/epm/data/host/admin-recovery/admin-recovery.sqlite",
    "onboarding_config": "/etc/epm/onboarding.json",
    "local_claim_inbox": "/srv/epm/data/host/h07-manual-inbox/invitations.json"
  },
  "storage": {
    "r2_recovery_bucket": "epm-hosted-recovery",
    "r2_evidence_bucket": "epm-evidence",
    "r2_endpoint": "https://af47b25f59f829ac1fea7ceee6b2a6e3.r2.cloudflarestorage.com"
  },
  "rollout": {
    "canary_slug": "demo-a",
    "allow_zero_op_redeploy": true,
    "retained_releases": 2
  },
  "components": {
    "h03_identity": true,
    "h07_onboarding": true,
    "storage_001": false
  }
}
```

- **Fail-closed target fencing:** Every remote command compares `gcloud compute instances describe` against `gcp.instance_id` AND host `findmnt -no UUID /srv/epm/data` against `host.data_disk_uuid` before reading or mutating anything. Mismatch aborts with exit code `3`.

### 3.2 Immutable Release Manifest & Host Pointer (`/etc/epm/current-release.json`)

Validated by strict Pydantic model `ReleaseManifest` (`extra="forbid"`). Written atomically (`mkstemp` in `/etc/epm` → write → `fsync` → `chmod 0644` → `os.replace` → directory `fsync`). Mode `0644 root:root` because it contains **zero secrets** and must be readable by unprivileged inspect/cleanup/observability helpers.

```json
{
  "schema_version": 1,
  "release_tag": "pilot0-20261225-r1",
  "release_ref": "rel:pilot0-20261225-r1",
  "created_at": "2026-12-25T16:30:00Z",
  "git_commit": "dadd2a3f...",
  "schema_compat": "greenfield-v1",
  "admin_image": {
    "ref": "us-west1-docker.pkg.dev/project-47b72bb7-ba90-42c9-910/epm-hosted/epm-admin@sha256:<64-hex>",
    "digest": "sha256:<64-hex>"
  },
  "operator_image": {
    "ref": "us-west1-docker.pkg.dev/project-47b72bb7-ba90-42c9-910/epm-hosted/epm-operator@sha256:<64-hex>",
    "digest": "sha256:<64-hex>"
  },
  "host_bundle": {
    "ref": "us-west1-docker.pkg.dev/project-47b72bb7-ba90-42c9-910/epm-hosted/epm-host-bundle:pilot0-20261225-r1",
    "sha256": "<64-hex>",
    "python_lock_sha256": "<64-hex>"
  },
  "seed_dataset_sha256": "<64-hex>"
}
```

#### Authoritative Resolution Order (Eliminates All Pin Drift)

Every host component (`run_identity.py`, `candidate_onboarding.py`, `pilot0_release_cleanup.py`, `epm-ctl-host`) resolves the active Admin image and `release_ref` through one shared helper `resolve_active_release()` in `app.modules.host_agent.infrastructure.release_manifest`:

1. **`/etc/epm/current-release.json` (Primary authority):** If present, parse and validate strictly (`ReleaseManifest`). If malformed or missing required 64-hex digests, **fail closed** (never silently fall back to an older/hardcoded digest!).
2. **`EPM_ADMIN_IMAGE_SHA` environment variable (Transitional fallback during PR 1 cutover only):** Used **only** if `/etc/epm/current-release.json` does not exist yet; logs a structured deprecation warning (`event: "legacy_env_release_pin_used"`).
3. **No hardcoded digest fallback:** Remove the stale `fbd748d8c3ff...` default from `run_identity.py:49` and remove hardcoded `"rel-pilot0-h0610"` from `run_identity.py:528` (populate `release_ref` from `current-release.json.release_ref`, or `EPM_ADMIN_RELEASE_REF` during fallback). If neither `current-release.json` nor `EPM_ADMIN_IMAGE_SHA` is set, fail closed at startup with an explicit error.

For **`pilot0_release_cleanup.py`** (which protects images from pruning):
- Protect **every** digest found in:
  1. `/etc/epm/current-release.json` (`admin_image.digest` + `operator_image.digest`),
  2. `/etc/epm/previous-release.json` (`admin_image.digest` + `operator_image.digest`),
  3. Any `Environment="EPM_ADMIN_IMAGE_SHA=..."` in `/etc/systemd/system/epm-h03-identity.service` or its `.d/*.conf` drop-ins,
  4. Legacy `MANIFEST = "<64-hex>"` in `/opt/epm/h0312/run_identity.py` (backward-compatible),
  5. Running containers + `qualified_releases` in `admin.sqlite` + explicitly requested `--keep-image` pins.
- Taking the union guarantees cleanup can **never** prune an active or rollback image during or after migration.

### 3.3 Pre-Merged Host Bundle & Artifact Registry (PR 2)

To remove live-VM Docker builds and the fragile "extract `app` and `database` from both Admin and Operator images" workaround:

- Build three immutable Linux AMD64 artifacts in CI (GitHub Actions or GCP Cloud Build; also runnable locally via `--local-build` on Linux/Docker Buildx for break-glass):
  1. `epm-admin` OCI image (pinned by `sha256` digest).
  2. `epm-operator` OCI image (pinned by `sha256` digest).
  3. `epm-host-bundle-<tag>.tar.gz` containing:
     - `app/` (server Python package),
     - `database/` (**all 6 store migration trees** merged cleanly at build time + `alembic.ini`),
     - `deploy/hosted-mvp/gcp/` (`run_identity.py`, `candidate_onboarding.py`, `candidate_protection.py`, `launch_operator.py`, `operator_backup_runner.py`, `capacity_observer.py`),
     - `demo/` (pinned `dataset.json` + `seed.py`),
     - `bundle-manifest.json` (file hashes, `python_lock_sha256`, `seed_dataset_sha256`).
- Push images (and OCI-wrapped or GCS/Artifact Registry generic-repo `epm-host-bundle-<tag>.tar.gz`) to GCP Artifact Registry (`us-west1`). VM pulls using its existing GCP service account with read-only `roles/artifactregistry.reader` (no long-lived registry passwords on disk).
- **Cost impact:** `~$0.50–$1.00/month` for retaining the last 3–5 releases (`$0.10/GiB-month`), with zero impact on Pilot 0's `$250/month` budget.

### 3.4 Atomic Versioned Host Releases (PR 3)

Replace in-place writes to `/opt/epm/host-agent-onboarding/lib/python3.14/site-packages/app` with immutable release directories:

```text
/opt/epm/
  ├── venvs/
  │   └── <python_lock_sha256[:12]>/   (Python 3.14 venv built from dependencies.lock; shared across releases with identical lock)
  └── releases/
      ├── <prev-tag>/
      │   ├── app/
      │   ├── database/
      │   ├── alembic.ini
      │   ├── gcp/
      │   ├── demo/
      │   └── bundle-manifest.json
      ├── <curr-tag>/
      ├── current  -> <curr-tag>       (atomic symlink swap via temp symlink + os.replace)
      └── previous -> <prev-tag>
```

- Systemd units set `PYTHONPATH=/opt/epm/releases/current` and execute `/opt/epm/venvs/<lock>/bin/python -B /opt/epm/releases/current/gcp/<script>.py ...`.
- **Zero partial upgrades:** A release directory is unpacked into `/opt/epm/releases/.staging-<tag>`, checksum-verified against `host_bundle.sha256`, `fsync`ed, renamed to `/opt/epm/releases/<tag>`, and activated only by atomically replacing `/opt/epm/releases/current`.
- `pilot0_release_cleanup.py` adds `releases` and `venvs` to its protected layout and prunes only release directories referenced by neither `current`, `previous`, nor any running process.

### 3.5 `epm-ctl` Reconciler Architecture & Safe Ordering (PR 4)

Split cleanly into two thin layers sharing the same Python package (`app.modules.host_agent.infrastructure.reconciler`):

1. **Operator CLI (`epm-ctl`, runs on macOS/Linux workstation or CI):**
   - Loads `application/deploy/hosts/<target>.json` and `--release <release.json>`.
   - Verifies GCP VM instance ID via `gcloud compute instances describe`.
   - Streams the typed command JSON over IAP SSH to `sudo /opt/epm/releases/current/bin/epm-ctl-host` (or bootstraps via the staged release) and displays structured plan diffs, progress, and exit codes.
2. **Host Reconciler (`epm-ctl-host`, runs as root on the target VM):**
   - Acquires non-blocking exclusive `flock` on `/run/epm/reconcile.lock` (refuses concurrent rollouts/redeploys with exit code `4`).
   - Verifies `/srv/epm/data` filesystem UUID against `host.data_disk_uuid`.
   - Executes deterministic, idempotent verbs:

| Verb | Mode | Behavior & Safety Guarantees |
| --- | --- | --- |
| `inspect` | Read-only | Reports active/previous `release.json`, running Admin & Operator containers vs. desired digests, systemd unit health, disk/inode headroom, and backup freshness age. |
| `plan --release <file>` | Read-only | Computes exact diff of: (a) image pulls needed, (b) `/opt/epm/releases/<tag>` staging, (c) SHA-256 diff of every rendered systemd unit & `/etc/epm/*.json`, (d) services requiring restart, (e) backup gates that will be enforced, and (f) whether `schema_compat` allows in-place rollout. Prints human diff or `--json`. |
| `apply --release <file>` | Mutating (idempotent) | Converges live host to `release.json` in fixed order (see below). Re-running `apply` with the same manifest is a verified no-op (`changed: 0`). |
| `verify` | Read-only | Asserts zero drift: `current-release.json` matches running Admin + Operator digests, rendered unit hashes match `/etc/systemd/system/`, `service_runtime verify` passes, `/health/ready` returns `200`, and optionally triggers `SMOKE-01`–`SMOKE-05` against `rollout.canary_slug`. Exits non-zero on any drift. |
| `rollback [--to <tag>]` | Mutating | Reads `/etc/epm/previous-release.json` (or `--to` archived manifest), verifies `schema_compat` allows safe rollback (refuses across incompatible schema upgrades unless explicitly overridden on a zero-operator host), enforces the backup gate, swaps pointers/symlinks back, restarts in safe order, and runs `verify`. |
| `cleanup [--apply]` | Read-only default | Invokes unified `pilot0_release_cleanup.py` protecting `current-release.json`, `previous-release.json`, `current`/`previous` release dirs, active containers, and `qualified_releases`. |

#### Deterministic Service Convergence Order (Eliminates Ingress/Tunnel Footguns)

Every `apply` executes these exact phases in order, aborting fail-closed before mutating state if any preflight fails:

1. **Identity & Lock Fence:** Acquire `/run/epm/reconcile.lock`, verify VM instance ID + `/srv/epm/data` UUID.
2. **Pre-Restart Backup Gate (Mandatory per `AGENTS.md`):**
   - If Admin will restart: verify a fresh verified control recovery point exists in `admin-recovery.sqlite` (captured within the configured freshness window, default `<= 15 min`, or trigger fresh capture and wait for verification before proceeding).
   - If any Operator container will restart: run `/opt/epm/releases/current/gcp/operator_backup_runner.py` for every affected slug and confirm verified off-host R2 protection before stopping that container (preventing `Degraded` / `unprotected_changes_after_restart`).
3. **Stage Immutable Artifacts (Non-Disruptive):** `docker pull` pinned Admin & Operator images by digest (or load local offline archive if `--local-archive` is passed); unpack & verify `/opt/epm/releases/<tag>/`.
4. **Render Configs & Units Atomically:** Write changed systemd units (generated from `host_services.py` templates) and `/etc/epm/onboarding.json` via `tmp -> fsync -> os.replace`. Call `systemctl daemon-reload` **only** if one or more unit files changed hash.
5. **Atomic Pointer Activation:** Save existing `/etc/epm/current-release.json` → `/etc/epm/previous-release.json` (only when `release_tag` changes), write new `/etc/epm/current-release.json`, flip `/opt/epm/releases/current` symlink, and register the new Operator release in `admin.sqlite` `qualified_releases` (insert-only).
6. **Ordered Control-Plane Restart:**
   - Restart host daemons whose release/unit changed (`epm-h07-{capacity,controller,worker,test-sender}`, and `STORAGE-001` units if enabled in `components`).
   - If Admin digest/unit changed: restart `epm-h03-identity.service` and wait for `verify-shared` + `https://admin.<domain>/health/ready` (`200`).
   - **Explicit ingress invariant:** `epm-ctl-host` **never** runs deny-only `epm-ingress-projection.service` while `epm-h03-identity.service` is active; `epm-h03-identity` remains the sole publisher of active tunnel routes.
7. **Canary Operator Rollout & Mandatory Smoke Gate:**
   - Upgrade only `rollout.canary_slug` first (if present on host), wait for `/health/ready` (`200`), and execute `SMOKE-01`–`SMOKE-05` ([HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md](HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md)).
   - **Fail-closed rollout halt:** If any of `SMOKE-01`–`SMOKE-05` fails, halt immediately before touching remaining operator containers and print the exact `epm-ctl rollback --target <target>` command.
   - Only after 5/5 smoke checks pass, proceed with remaining operator containers (respecting announced maintenance window for Pilot 0).
8. **Audit Trail:** Append one structured JSON event (`timestamp`, `actor`, `target`, `verb`, `from_tag`, `to_tag`, `changed_items`, `smoke_verdict`, `outcome`) to `/var/lib/epm/release-history.jsonl` (`0600 root:root`).

---

## 4. Incremental 4-PR Delivery Plan

Each PR is independently valuable, reversible, and tested before moving to the next:

### PR 1 — Single Host Inventory, `/etc/epm/current-release.json` Authority & Wizard P0/P1 Fixes *(**Done — 2026-12-25**)*

**Goal:** Eliminate the active `MANIFEST` vs `EPM_ADMIN_IMAGE_SHA` vs `onboarding.json` drift, close the `pilot0_release_cleanup.py` protection gap, fix P0/P1 wizard bugs from §1.1, and retire obsolete `epm-pilot0-add-operator.sh` **with zero host downtime**.

- **Files to add:**
  - `application/deploy/hosts/candidate.json` & `application/deploy/hosts/pilot0.json` (canonical host inventories matching [hosted-redeploy.md §1](../hosting/operations/hosted-redeploy.md#1-host-constants-verify-before-every-destructive-step)).
  - `application/apps/server/app/modules/host_agent/infrastructure/release_manifest.py` — strict Pydantic `TargetHostSpec`, `ReleaseManifest`, atomic `write_release_manifest()`, `load_release_manifest()`, `resolve_admin_release()` (with transitional `EPM_ADMIN_IMAGE_SHA` fallback and fail-closed refusal when neither is set), `collect_protected_release_digests()`, and CLI subcommands (`print-target-env`, `seed-from-live`, `write-pointer`).
  - `application/apps/server/app/modules/host_agent/tests/test_release_manifest.py` — focused tests for schema validation, atomic write, precedence, fail-closed errors, and symlink rejection.
- **Files to update:**
  - [`application/deploy/hosted-mvp/gcp/run_identity.py`](../../application/deploy/hosted-mvp/gcp/run_identity.py): Replace hardcoded `MANIFEST` fallback (`fbd748...`) and `"release_ref": "rel-pilot0-h0610"` with `resolve_admin_release()` reading `/etc/epm/current-release.json` (fallback `EPM_ADMIN_IMAGE_SHA`, fail closed if absent).
  - [`application/scripts/pilot0_release_cleanup.py`](../../application/scripts/pilot0_release_cleanup.py) & [`application/scripts/epm-pilot0-release-cleanup.sh`](../../application/scripts/epm-pilot0-release-cleanup.sh): Protect digests from `/etc/epm/current-release.json`, `/etc/epm/previous-release.json`, systemd `EPM_ADMIN_IMAGE_SHA`, and legacy `MANIFEST` (union of all sources); add `h07-onboarding` & `host-agent-onboarding` to `CORE_OPT_PROTECTED`; add `epm-h07-*` to service verification. Update `application/scripts/tests/test_pilot0_release_cleanup_wizard.py`.
  - [`application/scripts/epm-pilot0-rollout.sh`](../../application/scripts/epm-pilot0-rollout.sh): Load Pilot 0 defaults from `deploy/hosts/pilot0.json`, fix missing `import os`, add `--group-add` + `/srv/epm/export-spool` bind mount matching `launch_operator.py`, assert `degradedModules == []` on `/health/ready`, and read/write `/etc/epm/current-release.json` + `/etc/epm/previous-release.json` instead of regex-patching `run_identity.py`. Update `application/scripts/tests/test_pilot0_rollout_wizard.py`.
  - [`application/scripts/epm-hosted-redeploy.sh`](../../application/scripts/epm-hosted-redeploy.sh): Load target constants from `deploy/hosts/<target>.json`, write `/etc/epm/current-release.json` + `/etc/epm/previous-release.json` (keeping systemd unit in sync during transition), also clear `backup-proxy/inventory.sqlite` and `h07-onboarding/inventory.sqlite`, and fix stale rollback message.
  - [`application/scripts/epm-hosted-add-operator.sh`](../../application/scripts/epm-hosted-add-operator.sh): Load target constants from `deploy/hosts/<target>.json` and move `run_identity.py` to `/opt/epm/h0312/run_identity.py` during `--sync-services`.
- **Files to retire:**
  - Delete obsolete `application/scripts/epm-pilot0-add-operator.sh` and `application/scripts/tests/test_pilot0_add_operator_wizard.py`, updating docs referencing it (`docs/development/scripts.md`, `docs/hosting/operations/`).
- **Zero-downtime live host cutover for PR 1:** Run a one-shot helper (`python -m app.modules.host_agent.infrastructure.release_manifest seed-from-live`) on `epm-h07-candidate` and `epm-h02-host` that inspects the currently running Admin & Operator containers and writes `/etc/epm/current-release.json` without restarting any container.
- **PR 1 Checkpoint (2026-12-25):** Implemented `application/deploy/hosts/{candidate,pilot0}.json`, `app.modules.host_agent.infrastructure.release_manifest`, fail-closed `run_identity.py` release resolution, `pilot0_release_cleanup.py` multi-source digest & H07 `/opt/epm` protections, P0/P1 fixes across `epm-pilot0-rollout.sh`, `epm-pilot0-release-cleanup.sh`, `epm-hosted-redeploy.sh`, and `epm-hosted-add-operator.sh`, and retirement of obsolete `epm-pilot0-add-operator.sh`. Verified: `93/93` focused tests passed (`test_release_manifest.py`, `test_pilot0_release_cleanup_wizard.py`, `test_pilot0_rollout_wizard.py`, `test_operator_backup_runner.py`), `ruff check` & `ruff format --check` clean, `check_module_complexity.py` `{}` (0 findings), and `bash -n` clean on all 4 shell wizards. Zero SQLite schema changes (`app.workspace_audit` unaffected).

### PR 2 — Artifact Registry & Pre-Merged Host Bundle Pipeline *(**Done & Review-Verified — 2026-12-25**)*

- Added [`host_bundle.py`](../../application/apps/server/app/modules/host_agent/infrastructure/host_bundle.py) (`BundleManifest`, `build_host_bundle()`, `verify_host_bundle_archive()`, `verify_host_bundle_archive_members()`): deterministic reproducible `.tar.gz` packaging of `app/`, all 6 store migration trees + `alembic.ini` + `hosted_ddl.py`, allowlisted `gcp/` scripts, `demo/{dataset.json,seed.py}`, `dependencies.lock`, and `bundle-manifest.json`, with fail-closed checksum, decompression-bomb, symlink, mode, private-key, and inventory verification.
- Added [`build_hosted_release.py`](../../application/scripts/build_hosted_release.py) supporting both Artifact Registry push (`--push` for Docker images via `--metadata-file` config+manifest digests + idempotent post-image Generic repo host bundle upload) and offline break-glass archive (`--local-archive` + `--host-bundle-only`), emitting validated `release-<tag>.json`.
- Added [`.github/workflows/build-hosted-release.yml`](../../.github/workflows/build-hosted-release.yml) using Workload Identity Federation (zero static JSON keys, SHA-pinned actions, split jobs) on Linux AMD64.
- **PR 2 Checkpoint (2026-12-25):** Review-verified (`10/10` findings resolved in `30deca7b` / `41c4db8c`; see `EPM_CTL_PR2_d87ec9d4_REVIEW_COMMENTS.txt`). Verified `44/44` focused tests, `ruff check` & `ruff format --check` clean, `check_module_complexity.py` `{}` (0 findings), and YAML workflow parse clean. Zero SQLite schema changes (`app.workspace_audit` unaffected).

### PR 3 — Versioned `/opt/epm/releases/<tag>` + Atomic `current` Symlink *(**Done & Review-Verified — 2026-12-25**)*

- Added [`release_staging.py`](../../application/apps/server/app/modules/host_agent/infrastructure/release_staging.py) (`stage_host_bundle()`, `verify_staged_release_dir()`, `activate_staged_release()`, `rollback_staged_release()`, `venv_dir_for_lock()`, `prune_staged_releases()`, CLI `stage`/`activate`/`rollback`): single-read verified staging with umask-safe `0o755` directory creation, reserved `"current"`/`"previous"` tag rejection, single-FD `O_NOFOLLOW` `fstat` verification of file/directory modes & checksums, atomic `current`/`previous` symlink swaps with failure recovery, and safe mountpoint/permission-checked pruning.
- Updated [`config.py`](../../application/apps/server/app/platform/config.py) (`application_root()` resolving canonical `/opt/epm/releases/<tag>` under `PYTHONPATH=/opt/epm/releases/current`), [`host_services.py`](../../application/apps/server/app/modules/host_agent/infrastructure/host_services.py) (`identity_service_unit()` defaulting to `/etc/epm/auth`, `onboarding_service_unit()`, `ONBOARDING_SERVICE_ROLES` with strict canonical path validation), and [`epm-h03-identity.service`](../../application/deploy/hosted-mvp/gcp/epm-h03-identity.service); removed stale `epm-h03-identity.service.d/95-source-inspector.conf`.
- Updated [`pilot0_release_cleanup.py`](../../application/scripts/pilot0_release_cleanup.py) with `HostState`, `classify_staged_releases()`, `classify_venvs()`, `remove-releases`, `remove-venvs`, `.staging-*` & `/proc/<pid>/environ` process protection, and fail-closed pointer/symlink/manifest checks (pure Python stdlib, zero `# type: ignore`).
- **PR 3 Checkpoint (2026-12-25):** Review-verified (`12/12` findings resolved in `f89091e3`; see `EPM_CTL_PR3_adfd8150_REVIEW_COMMENTS.txt`). Verified `58/58` focused tests (including live subprocess `PYTHONPATH=<releases>/current` `application_root()` + 5-store `resource_config()` check), `ruff check` & `ruff format --check` clean, `check_module_complexity.py` `{}` (0 findings), and `python3 -I` stdlib check clean. Zero SQLite schema changes (`app.workspace_audit` unaffected).

### PR 4 — `epm-ctl` Reconciler (`inspect` / `plan` / `apply` / `verify` / `rollback` / `cleanup`) *(**Done & Review-Verified — 2026-12-25**)*

- Added [`reconciler_contracts.py`](../../application/apps/server/app/modules/host_agent/infrastructure/reconciler_contracts.py) (strict Pydantic `HostReconcileRequest`, `HostInspectReport`, `ReconcilePlan`, `ReconcileResult`, `AuditHistoryEvent`, exit codes `0`–`5`), [`reconciler_ops.py`](../../application/apps/server/app/modules/host_agent/infrastructure/reconciler_ops.py) (`HostOperations` protocol, `SystemHostOperations` matching live `launch_operator.py` / `operator_backup_runner.py` / `run_identity.py` / `service_runtime.py` / `admin.sqlite` / `admin-recovery.sqlite` contracts: `epm-op-<slug>`, no `/run/epm-backup-proxy` mount in Operator containers, loopback `127.0.0.1:8081/health/ready` via `docker exec`, `verify-shared` against `/run/epm-h0312-identity/host/services.json`, O(1) batched container inspect recognizing unnamed Admin containers via `registration.json`, `ar-generic://` bundle downloads with SHA-256 cache self-healing, `BEGIN IMMEDIATE` + UID `65532` catalog writes, exclusive non-blocking `ReconcileLock`, `0600` `append_audit_event`, and `epm-ingress-projection.service` active-identity refusal), and [`reconciler.py`](../../application/apps/server/app/modules/host_agent/infrastructure/reconciler.py) (`HostReconciler` + `epm-ctl-host` stdin/stdout JSON CLI with bounded `Type=simple` Admin restart readiness polling, `/etc/epm/onboarding.json` sync, rollback preflight/split-brain recovery, and complete failure/refusal/smoke audit trail).
- Added [`epm_ctl_cli.py`](../../application/apps/server/app/modules/host_agent/infrastructure/epm_ctl_cli.py), thin launcher [`epm_ctl.py`](../../application/scripts/epm_ctl.py), and executable wrapper [`epm-ctl`](../../application/scripts/epm-ctl) implementing workstation GCP VM instance-ID fencing, `sudo env PYTHONPATH=...` IAP SSH typed JSON RPC, upfront `--smoke-storage-state` validation, local Playwright `SMOKE-01`–`SMOKE-05` canary gating (halting cohort rollout fail-closed with exit code `5`, recording `halted_smoke`, and printing the exact rollback command), and `inspect`/`plan`/`apply`/`verify`/`rollback`/`cleanup`.
- Packaged `scripts/pilot0_release_cleanup.py` into `host_bundle.py` so `/opt/epm/releases/current/scripts/pilot0_release_cleanup.py` is version-pinned with every host release.
- Updated [`hosted-redeploy.md`](../hosting/operations/hosted-redeploy.md), [`pilot0-release-rollout.md`](../hosting/operations/pilot0-release-rollout.md), and [`scripts.md`](../development/scripts.md) to document `epm-ctl`.
- **PR 4 Checkpoint (2026-12-25):** Review-verified (`15/15` findings resolved across `a4f9a9ee` and `0db553f5`; see `EPM_CTL_PR4_8accc1d6_REVIEW_COMMENTS.txt`). Verified `52/52` focused tests (including real `admin_0001_initial` & `admin_recovery_0001_initial` schema suites), `ruff check` & `ruff format --check` clean (0 lint/type suppressions), `check_module_complexity.py` `{}` (0 findings), and `./scripts/epm-ctl --help` clean. Zero SQLite schema changes (`app.workspace_audit` unaffected).

---

## 5. Required Validation Test Matrix

| Validation Area | Focused Tests Required Across PR 1–PR 4 |
| --- | --- |
| **Happy paths** | Valid `candidate.json`/`pilot0.json` load; atomic write & read of `current-release.json`; `plan` detects image/unit/bundle diffs; `apply` converges host cleanly, flips symlink, passes `SMOKE-01`–`05`, and writes `release-history.jsonl`; `rollback` restores previous release and passes `verify`. |
| **Invalid combinations & fail-closed boundaries** | Instance ID mismatch or `/srv/epm/data` UUID mismatch aborts with exit code `3` before any write; malformed JSON, non-64-hex digest, unknown extra fields (`extra="forbid"`), or missing both `current-release.json` and `EPM_ADMIN_IMAGE_SHA` fail closed; symlinked parent path under `/etc/epm` or `/opt/epm/releases` rejected; `rollback` across incompatible `schema_compat` refused when live operators exist. |
| **Idempotency & retry behavior** | Re-running `apply` with the active `release.json` produces `0` file writes, `0` `daemon-reload`s, and `0` restarts; interrupted mid-stage `apply` (killed after pull or unpack, before symlink flip) resumes cleanly on retry without corrupting `previous-release.json` or leaving orphan temp files; concurrent invocation blocked by `/run/epm/reconcile.lock` (exit code `4`). |
| **Atomic rollback & partial-failure handling** | Simulated checksum mismatch during host-bundle unpack aborts before touching `/opt/epm/releases/current` or `/etc/epm/current-release.json`; simulated canary `SMOKE-01`–`05` failure halts rollout before upgrading remaining operators and leaves `previous-release.json` intact for instant rollback; `epm-ingress-projection` is never triggered while `epm-h03-identity` is active. |
| **Persistence, permissions & secret hygiene** | Verify `current-release.json` / `previous-release.json` are `0644 root:root` and contain zero secrets/tokens; `host-services.json` remains `0600 root:root`; `release-history.jsonl` is `0600 root:root`; `TargetHostSpec` rejects secret-like keys; `workspace_audit` unaffected (zero SQLite schema changes — confirm existing `workspace_audit` tests stay green). |
| **Backup & restore gate enforcement** | `apply` refuses to restart Admin when `admin-recovery.sqlite` lacks a fresh verified control recovery point; `apply` refuses to restart any Operator container when off-host R2 backup verification fails or is stale; `pilot0_release_cleanup.py` proves active + previous Admin & Operator digests from `current-release.json` / `previous-release.json` / `EPM_ADMIN_IMAGE_SHA` are never pruned even when containers are stopped. |
| **Performance & churn budget** | No-op `plan` and `verify` complete in `<= 5s` over SSH with `O(1)` file/docker inspections; `apply` runs `systemctl daemon-reload` only when unit hashes change (0 reloads on image-only pointer update once PR 3 lands). |

---

## 6. Operator Workspace Data Auditing Impact

`epm-ctl` introduces **zero changes** to any SQLite database schema or business validation rule across the 6 stores (`admin`, `admin-recovery`, `host-inventory`, `business`, `hosted-access`, `recovery`). Therefore no `app.workspace_audit` validator changes are required; existing `host_agent` and `pilot0_release_cleanup` test suites will be expanded to cover the new manifest/pointer invariants.

---

## 7. Open Decisions for Review Before Starting PR 1

1. **Host bundle distribution channel for PR 2:** Store `epm-host-bundle-<tag>.tar.gz` as a **GCP Artifact Registry Generic package** (same repo/IAM as Docker images, single GCP service) vs. a small **GCS bucket**? *(Recommendation: Artifact Registry Generic repo — keeps all release artifacts under one IAM role `roles/artifactregistry.reader`.)*
2. **Canary smoke execution location in PR 4:** Keep Playwright `SMOKE-01`–`SMOKE-05` running from the **operator workstation / CI runner** (invoked automatically by the local `epm-ctl` driver right after canary restart, using the manual `storageState` captured per [HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md §2.4](HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md)) so production VMs never need Chromium/Node installed? *(Recommendation: Yes — run Playwright from the local `epm-ctl` driver, keeping the production VM minimal and headless.)*
