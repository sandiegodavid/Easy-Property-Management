# Hosted MVP Documentation (`HOSTED-001`)

**Status:** Pilot 0 (`H01–H06`) **LIVE / GO** (6/6 live GCP launch-day gates complete, 2026-11-24) · **H07–H12** gated on the 4-week Pilot 0 repeat-use evaluation.

Easy Property Management runs as a single-operator hosted workspace per customer: one isolated Operator container and private SQLite + file tree per operator on an Ubuntu 24.04 GCE host (`epm-h02-host`, `epmdemo.xyz`), fronted by Cloudflare Tunnel + Caddy and protected by off-host encrypted Cloudflare R2 + GCP Cloud KMS recovery.

## Documentation Map

| Area | Start Here | What It Covers |
| --- | --- | --- |
| **Live Architecture & Decisions** | [ARCHITECTURE.md](ARCHITECTURE.md) | Production topology, 6-store ownership, security & isolation boundaries, identity/session contracts, logical storage formula, off-host recovery architecture, and accepted decisions (`H01–H06`). |
| **Operations & Deployment Handbook** | [operations/README.md](operations/README.md) | Live Pilot 0 host inventory, interactive rollout/admission wizards, GCP provisioning & packaging, host services & networking, identity & Admin recovery, backup/restore & maintenance windows, observability & `$250/mo` budget, admission & incidents, post-deploy canary smoke gate, and local/Lima/GCP qualification. |
| **Future Specification (`H07–H12`)** | [design/HOSTED_MVP_DESIGN.md](design/HOSTED_MVP_DESIGN.md) | Accepted MVP specification ([`design/mvp/`](design/README.md)): [H07 automated provisioning design](design/mvp/automated-provisioning.md), [STORAGE-001 R2 evidence storage design](design/mvp/r2-evidence-storage.md), [H08 unit subscriptions](design/mvp/workspace-subscriptions.md), H09 Stripe billing, H10 per-operator release scheduling & [SQLite schema upgrade workflow](research/SQLITE_SCHEMA_UPGRADE_WORKFLOW_2026-10-31.md), H11 trial idle suspension/wake, H12 100-operator qualification, and [Pilot 0 capacity refresh proposal](design/pilot0-capacity-refresh.md). |
| **Qualification & Live Evidence** | [qualification/README.md](qualification/README.md) | [Acceptance register](qualification/HOSTED_MVP_ACCEPTANCE.md), machine-checked proof specifications (`specifications/`), UI contract fixtures (`fixtures/`), and live Pilot 0 GO evidence + 4-week worksheet (`reports/`). |
| **Database Dictionaries** | [../database/overview.md](../database/overview.md) | Executable DDL dictionaries for all hosted SQLite stores (`admin`, `admin-recovery`, `host-inventory`, `hosted-access`, `recovery`, and `business`). |

## Pilot 0 boundaries

Pilot 0 is invitation-only and Free. Admissions are based on measured capacity.
The pilot uses manual Admin-lite provisioning, encrypted verified off-host backups,
operator-authorized restore and a shared announced maintenance window. Billing,
paid enrollment, individual update scheduling and idle wake are planned for
[H07–H12](design/mvp/delivery-plan.md#implementation-slices). Tenant and Owner
portals follow separately.

Use the [delivery plan](design/mvp/delivery-plan.md) for expansion criteria and the
[operations handbook](operations/README.md) for current host settings. The
[rollout runbook](operations/pilot0-release-rollout.md) owns maintenance, canary
verification and cleanup. The [backup runbook](operations/backup-restore-and-maintenance.md)
distinguishes the live host schedule from the nightly late-fee integration that
still needs live qualification.
