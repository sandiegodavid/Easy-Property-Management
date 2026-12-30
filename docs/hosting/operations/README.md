# Hosted MVP Operations & Deployment Handbook

This directory is the runbook for provisioning, deploying, monitoring and recovering the Pilot 0 environment (`epm-h02-host` / `stedana.com`).

**Isolated H07 candidate.** Keep Pilot 0 release commands pointed at `epm-h02-host`. [epm-h07-candidate](../design/mvp/h07-8-checkpoint.md#isolated-gcp-replacement) is an isolated qualification host (`epmdemo.xyz`) with live email disabled and no Pilot 0 serving role. See [candidate rechecks](pilot0-release-rollout.md#isolated-h07-candidate-rechecks).

## Handbook Index

| Guide | Covers |
| --- | --- |
| [host-provisioning-and-packaging.md](host-provisioning-and-packaging.md) | GCP VM/VPC/disk/`prjquota` setup, Cloud KMS, Cloudflare R2 & Secret Manager, D5 bootstrap authority, offline OCI packaging/builds, zero-checkout 6-store checks, and Pilot 0 host bring-up. |
| [host-services-and-networking.md](host-services-and-networking.md) | `systemd` units, `epm-backup-proxy.service`, `epm-host-guardian.service`, `service_runtime` CLI, Caddy/nftables/egress proxy, live HTTP security headers, and emergency containment. |
| [identity-and-admin-recovery.md](identity-and-admin-recovery.md) | Managed identity (`selection.json` re-pinning, Google OAuth Testing allowlist, mail quotas, 5-min provider outage handling), offline `admin_bootstrap` CLI, and Admin control-plane recovery. |
| [backup-restore-and-maintenance.md](backup-restore-and-maintenance.md) | Host and Operator backup paths, nightly assessment qualification, `recovery-status.sock` relay, Operator restore & Minimal Recovery Mode, Admin `repair_runtime`, whole-host control loss reconstruction, 4-phase announced maintenance windows, and production `workspace_invalid` remediation. |
| [observability-and-budgets.md](observability-and-budgets.md) | Structured redacted JSON logging, negative secret-leak audit, GCP Ops Agent, 3 log-based metrics, 7 Cloud Monitoring alert policies, external uptime check, and `$250/mo` before-credit budget. |
| [pilot0-admission-and-incidents.md](pilot0-admission-and-incidents.md) | H07 Admin Add Operator admission, capacity snapshot refresh, safe retry/seed failure handling, alert triage matrix, runtime repair, audited break-glass policy, and 7-day retirement window. |
| [csv-export-incidents.md](csv-export-incidents.md) | `DATA-004` CSV export incident containment, Admin support-reference lookup, worker drain, artifact invalidation, spool cleanup retry, revocation matrix, backup exclusions, and recovery verification. |
| [epm-ctl-runbook.md](epm-ctl-runbook.md) | One-time Artifact Registry / GitHub WIF / `/opt/epm/releases/current` host cutover and day-2 `epm-ctl` (`inspect`, `plan`, `apply`, `verify`, `rollback`, `cleanup`) operations, exit codes, and troubleshooting for `candidate` and `pilot0`. |
| [pilot0-release-rollout.md](pilot0-release-rollout.md) | Interactive rollout wizard & command-by-command cross-host macOS → VM offline packaging, immutable AMD64 OCI image builds, live Pilot 0 Operator rollout (canary-first + `SMOKE-01`..`05` gate + schema compatibility checks), Admin (`epm-h03-identity.service`) rollout, and release cleanup. |
| [hosted-redeploy.md](hosted-redeploy.md) | Canonical zero-operator hosted redeploy runbook (`epm-hosted-redeploy.sh`) for both `epm-h07-candidate` (`epmdemo.xyz`) and Pilot 0 (`epm-h02-host` / `stedana.com`), including venv/schema sync, fresh `admin.sqlite` seeding, R2 bucket wipe, `EPM_ADMIN_IMAGE_SHA` rollout, and post-redeploy `Add operator` checks. |
| [local-dev-and-qualification.md](local-dev-and-qualification.md) | Local pre-release gates, Mac Docker Desktop lab & interactive local test stack, Lima native Linux qualification, native GCP qualification runners, and post-deploy smoke gate ([HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md](../../active/HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md)). |
| [local-docker-test-stack.md](local-docker-test-stack.md) | Local Docker Compose test stack (`http://localhost:18801` / `18802`), provisioning profile, local fault/state control `curl` recipes, and **Add Operator** Option A & Option B walkthroughs. |
| [google-forms-setup.md](google-forms-setup.md) | Product-owned Google Forms ("Send feedback" and "Request invite") Apps Script deployment and operator workspace URL configuration. |

---

## Live Pilot 0 Host Inventory & Constants

```bash
export PROJECT_ID="project-47b72bb7-ba90-42c9-910"
export PROJECT_NUMBER="732190125040"
export BILLING_ACCOUNT="0129C0-EFF863-71F114"
export ZONE="us-west1-b"
export INSTANCE="epm-h02-host"
export SUPPORT_EMAIL="dctech92130@gmail.com"
export OWNER_NAME="DC Technology"
```

| Resource | Live Value |
| --- | --- |
| **Owner & Support (`EPM_SUPPORT_CONTACT`)** | `DC Technology` · `dctech92130@gmail.com` · GCP credits expire `January 22, 2027` |
| **VM & OS** | `epm-h02-host` (ID `6955052781247608210`), `e2-standard-2` (2 vCPU / 8 GiB RAM), `us-west1-b`, Ubuntu 24.04 AMD64 (`7.0.0-1017-gcp`), Docker `29.9.3`, Python `3.14.10` (`/opt/epm/python/bin/python3`), Caddy `2.11.9`, `cloudflared` `2026.10.7`, Ops Agent `2.73.0~ubuntu24.04` |
| **Disks & Data Mount** | 20 GiB boot + 50 GiB `epm-h02-host-data` (`epm-h02-data`, auto-delete `false`), mounted at `/srv/epm/data` (`ext4`, `rw,prjquota,nodev,nosuid,noexec`, UUID `8d2fd2e0-274b-4535-90d5-da78aa6bd9b6`) |
| **Network & SSH** | VPC `epm-h02-network` / subnet `epm-h02-subnet` (`10.80.0.0/24`); IAP-only TCP/22 (`35.235.240.0/20`) — always pass `--tunnel-through-iap` |
| **Domain & Cloudflare Tunnel** | `stedana.com` (`admin.stedana.com`, `login.stedana.com`, `<slug>.stedana.com`); Tunnel `epm-h02-qualification` (`d87e220e-e2a9-48c5-a67b-318255777bce`), `*.stedana.com` CNAME → `d87e220e-e2a9-48c5-a67b-318255777bce.cfargotunnel.com` |
| **Deployment & Host IDs** | Host ID `5a245678-b983-49d3-ab57-818b6c6bdc67` · Deployment ID `b77f7c7e-c89c-4d44-b337-e8d4f13ee46f` · Realm alias `identity-epmdemo-v1` |
| **Cloud KMS** | Keyring `epm-h05-recovery` (`us-west1`), keys `operator-workspace-kek` and `admin-control-kek` (90-day rotation) |
| **Cloudflare R2 & Secrets** | Bucket `epm-hosted-recovery` (WNAM, account `af47b25f59f829ac1fea7ceee6b2a6e3`), token `epm-h05-backup-proxy`, GCP Secret `epm-h05-r2-credentials`; Tunnel secret `epm-tunnel-d87e220e-e2a9-48c5-a67b-318255777bce` |
| **Monitoring & Budget IDs** | Email channel `10994584444383148615` · Uptime check `epm-pilot0-host-heartbeat-LjGDGoURNUM` · `$250/mo` Budget `7b2ec8a9-1f99-4e31-a74b-040623e8d33a` · 7 alert policies (see [observability-and-budgets.md](observability-and-budgets.md)) |
| **Pinned Policy & Seed** | Pilot v1 policy `181dd8e6-aaf2-52db-a864-13bc8df41c16` (`plan_code='pilot'`, `max_units=None`, `storage_mode='unmetered_fair_use'`, `usable_bytes=None`) · Sample portfolio seed auto-pinned from `demo/dataset.json` + `demo/seed.py` |
| **Artifact Registry & CI** | `us-west1-docker.pkg.dev/project-47b72bb7-ba90-42c9-910/epm-hosted` (immutable Docker) · `epm-hosted-bundles` (Generic) · GitHub Actions WIF (`github-actions`/`github-oidc` → `epm-release-builder`) via [`.github/workflows/build-hosted-release.yml`](../../../.github/workflows/build-hosted-release.yml) |
| **Live Deployment State** | On **2026-12-29**, both `epm-h07-candidate` and `epm-h02-host` completed first-time cutover to **`epm-ctl`** (`/opt/epm/releases/current`, `/etc/epm/current-release.json`, Artifact Registry `roles/artifactregistry.reader`) and verified **zero drift** (`epm-ctl verify`). Admin portal Operators table and detail card display live desired/observed release tags and digests synced from `component_deployments`. |
| **Pilot 0 Capacity (`gcp-amd64-pilot0-onboarding-v1`)** | Live H07 capacity publisher (`epm-h07-capacity.service`) publishes snapshots against `e2-standard-2`. |

Before any change, use [rollout inspection](pilot0-release-rollout.md#choose-the-rollout-path)
to confirm the running pins. The registered admission release can differ from the running release.
On November 29 the active Admin binding was `admin-incarnation-1` and the catalog marked
its point verified at 18:29 UTC. Check the [recovery and maintenance gates](backup-restore-and-maintenance.md#phase-2--enter-maintenance-drain--capture-pre-update-points)
for a fresh verified point on the active binding.

## Interactive tools

Run from the repository root (or `application/` for `npm`):

```bash
# Declarative host release inspection, planning, rollout, rollback, and cleanup (see epm-ctl-runbook.md)
application/scripts/epm-ctl inspect|plan|apply|verify|rollback|cleanup --target candidate|pilot0

# Inspect or run a zero-operator redeploy (candidate or pilot0; greenfield reset)
bash application/scripts/epm-hosted-redeploy.sh --target candidate|pilot0 [inspect]

# Inspect Pilot 0 or run a compatible in-place rollout under the release runbook
bash application/scripts/epm-pilot0-rollout.sh [rollout|inspect|smoke|rollback|cleanup]

# Inspect and reclaim unused release artifacts
bash application/scripts/epm-pilot0-release-cleanup.sh [cleanup|inspect]

# Guided H07 Admin Add Operator wizard (without live email)
bash application/scripts/epm-hosted-add-operator.sh --target pilot0

# Read-only Pilot 0 host preflight check (run on VM with host Python 3.14)
# /opt/epm/python/bin/python3 application/scripts/h07_preflight.py

# Guided Pilot 0 operator email transfer (e.g. onboarding/import Gmail -> real owner's Gmail)
bash application/scripts/epm-pilot0-transfer-email.sh

# Download a consistent SQLite snapshot of a hosted Operator database for consented troubleshooting
bash application/scripts/epm-pilot0-download-db.sh

# Standalone Operator post-deploy workflow smoke suite (local Docker or live canary)
cd application && npm run test:smoke
```

---

## VM Start / Stop & Critical Operational Gotchas

```bash
# Start VM (only when actively running live operations or Pilot 0 is serving)
gcloud compute instances start "$INSTANCE" --project="$PROJECT_ID" --zone="$ZONE"

# SSH / SCP (always via IAP)
gcloud compute ssh "$INSTANCE" --project="$PROJECT_ID" --zone="$ZONE" --tunnel-through-iap

# Stop a qualification-only VM when idle. Keep the live Pilot 0 host running.
gcloud compute instances stop "$QUALIFICATION_INSTANCE" --project="$PROJECT_ID" --zone="$ZONE" --format='value(name,status)'
```

1. **Host Python Version:** Always use `/opt/epm/python/bin/python3` (Python 3.14) or `/opt/epm/host-agent/bin/python` on `epm-h02-host` — never Ubuntu's system `/usr/bin/python3` (3.12).
2. **macOS Tarballs:** Always pass `COPYFILE_DISABLE=1 tar --no-xattrs --exclude='._*'` when packaging from macOS; AppleDouble `._*` files cause `schema_resources.py` and `hosted_package.py` to reject the tree.
3. **macOS Temp Paths:** On macOS, `/tmp` symlinks to `/private/tmp`. Pass `/private/tmp/...` to `hosted_package.py` and resolve `tempfile.TemporaryDirectory` via `Path(td).resolve()` (`chmod(0o700)`) before calling `initialize_store()`.
4. **Caddy GET-Only & Cold JWKS:** `HEAD` (`curl -I`) returns `403` by design. Cold `POST /auth/complete` may hit Caddy's 5s upstream timeout once before JWKS warms in memory.
5. **Atomic Writes & Service Ordering:** Always write `/run/epm/maintenance-notice.json`, `/etc/epm/h0312/provider.json`, and bearer files via temp file + `os.replace`. Service refresh order is `gateway -> egress -> tunnel`.
6. **Operator Container Healthchecks:** Do not pass `--health-cmd` when recreating `epm-op-*` containers; inherit the exec-form `HEALTHCHECK` baked into `Dockerfile.operator` (`127.0.0.1:8081/health/live`).
7. **Immutable `qualified_releases`:** `admin.sqlite` blocks `UPDATE` on `qualified_releases` (`immutable hosted record`); insert a new `release_id` row when registering a newer Operator image for future admissions.
