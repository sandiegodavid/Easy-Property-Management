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
| [pilot0-admission-and-incidents.md](pilot0-admission-and-incidents.md) | Interactive add-operator wizard & manual admission flow, capacity snapshot refresh, safe retry/seed failure handling, alert triage matrix, runtime repair, audited break-glass policy, and 7-day retirement window. |
| [pilot0-release-rollout.md](pilot0-release-rollout.md) | Interactive rollout wizard & command-by-command cross-host macOS → VM offline packaging, immutable AMD64 OCI image builds, live Pilot 0 Operator rollout (canary-first + `SMOKE-01`..`05` gate + schema compatibility checks), Admin (`epm-h03-identity.service`) rollout, and the [December 2 host cleanup record](pilot0-release-rollout.md#7-december-2-2026-host-cleanup-record). |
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
| **Observed Operator image (2026-11-29)** | `epm-pilot0-operator:pilot0-20261129-stepup` (`sha256:62470cc61d591b4722fbae7a6255c93c2bae01597f329790b4f6e22a00f49f80`) running on `epm-op-demo-a`, `epm-op-wwjdf`, and `epm-op-demo-c` |
| **Observed Admin image (2026-11-29)** | `epm-pilot0-admin:pilot0-20261129-stepup` (`sha256:7b46f33b26a6e0e36e18bcf95fb2c96d498cba4149e6b8ba5ea1a4858a845475`) with source-inspection identity relay (`/opt/epm/host-agent-source-inspector-20261125`)  |
| **Latest Registered Catalog Release** | `epm-pilot0-operator:pilot0-20261125-tasks` (`sha256:7ffcc9c01986883c7b741f5a1a7ba4d75335313ecf08a5309e31cf0baaad2a18`) · Release ID `00000000-0000-4000-8000-000020261125` (check Admin for the current qualified assignment before each admission) |
| **Pinned Policy & Seed** | Free v1 policy `05038762-822b-5aa1-8906-99c94decabbc` · Synthetic demo seed `synthetic-demo-v1:e7e28d2fb84d7c9ec8a7309061b7d191b51d08e783f3d50bc837e9ec6f34e8c5` |
| **Pilot 0 Capacity (`pilot0-free-v1` rev 2)** | Snapshot 4 reserves: 3 GiB RAM, 500 millicores, 1,000 processes, 20 GiB data / 15 GiB boot disk, 32,768 data / 524,288 boot inodes. Three active operators (`demo-a`, `wwjdf`, `demo-c`) currently fill the 2,000 millicore reservation budget; recheck the live ledger before admitting another operator ([capacity runbook](pilot0-admission-and-incidents.md#11-refresh-or-revise-host-capacity)). |

Before any change, use [rollout inspection](pilot0-release-rollout.md#choose-the-rollout-path)
to confirm the running pins. The registered admission release can differ from the running release.
On November 29 the active Admin binding was `admin-incarnation-1` and the catalog marked
its point verified at 18:29 UTC. Check the [recovery and maintenance gates](backup-restore-and-maintenance.md#phase-2--enter-maintenance-drain--capture-pre-update-points)
for a fresh verified point on the active binding.

## Interactive tools

Run from the repository root (or `application/` for `npm`):

```bash
# Inspect Pilot 0 or run a compatible rollout under the release runbook
bash application/scripts/epm-pilot0-rollout.sh [rollout|inspect|smoke|rollback|cleanup]

# Inspect and reclaim unused release artifacts
bash application/scripts/epm-pilot0-release-cleanup.sh [cleanup|inspect]

# Guided Pilot 0 manual operator admission (Steps 1–4 with resumable state)
bash application/scripts/epm-pilot0-add-operator.sh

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
