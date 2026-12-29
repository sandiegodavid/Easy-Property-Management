# Hosted MVP Design (`HOSTED-001`)

Planned extensions · [Managed AI boundaries](../../active/ai/architecture.md) · [Release gates](../../active/ai/delivery-plan.md) · [Independent recovery](../../active/SUB-011_DESIGN.md). These do not change current hosted rollout status.

For the live Pilot 0 (`H01–H06`) architecture and accepted decisions, see [../ARCHITECTURE.md](../ARCHITECTURE.md). For operational procedures, see [../operations/README.md](../operations/README.md).

This folder holds the **accepted HOSTED-001 specification** governing both live platform invariants and future `H07–H12` slices:

- [HOSTED_MVP_DESIGN.md](HOSTED_MVP_DESIGN.md) — Master navigation index and deep-link anchor map for the focused specification guides under [`mvp/`](mvp/delivery-plan.md).
- [Delivery plan](mvp/delivery-plan.md) and [workspace subscriptions](mvp/workspace-subscriptions.md) — unit pricing, capacity, manual terms, recovery and later billing.
- [mvp/operator-sign-in.md](mvp/operator-sign-in.md) — Hosted Operator sign-in, automatic handoffs, and renewal.
- [Storage and runtime](mvp/subscriptions-storage-and-runtime.md) — physical sizing, later Stripe reconciliation and runtime controls.
- [mvp/releases.md](mvp/releases.md) — Independent component releases, per-operator update scheduling (`H10`), and post-Pilot 0 SQLite schema upgrade principles.
- [SQLite schema upgrade workflow](../research/SQLITE_SCHEMA_UPGRADE_WORKFLOW_2026-10-31.md) — Accepted H10 per-operator SQLite schema upgrade workflow, release-history freezing, transactional DDL rebuilds, and qualification matrix.
- [Kubernetes replacement evaluation](../research/KUBERNETES_REPLACEMENT_EVALUATION_2026-12-25.md) — Effort, cost, and architectural evaluation of replacing the GCE + Docker + systemd hosted stack with Kubernetes (recommendation: defer until multi-host/stateless triggers are met).
- [mvp/implementation-contracts.md](mvp/implementation-contracts.md) — 6-store schema ownership map (`H07–H11` additions) and post-Pilot 0 forward-only schema evolution contract.

## Implementation designs

- [H07 automated Add Operator](mvp/automated-provisioning.md) ([status & pins](mvp/h07-8-checkpoint.md)) — Admin workflow, provisioning, periodic capacity observation (`epm-h07-capacity.service`), invitation delivery, and automatic activation.
- [STORAGE-001 R2 evidence storage & quota retirement](mvp/r2-evidence-storage.md) ([checkpoint](mvp/storage-001-checkpoint.md)) — Implemented & locally verified (`STORAGE-001.1`–`STORAGE-001.5`; live Worker/GCP rollout pending): Cloudflare R2 evidence blobs behind `epm-blob-proxy`, container-side KMS CSE, reference-only backups, true erasure, and retirement of user-facing storage quotas.
- [SEC-002 Multi-user role-based workspace access](../../active/SEC-002_DESIGN.md) — Proposed design for hosted portfolio team roles (`Primary`, `Administrator`, `Editor`, `Reader`), Primary transfer, private-relay login routing, `max_members` policy caps, and restore-safe membership isolation (post-Pilot 0, after `H07`/`SUB-001`–`SUB-004`/`STORAGE-001`; DDL deferred).
- [`epm-ctl` declarative host reconciler](../operations/epm-ctl-runbook.md) — **Live on `candidate` and `pilot0` (2026-12-29):** declarative host inventories (`application/deploy/hosts/{candidate,pilot0}.json`), `/etc/epm/current-release.json`, GCP Artifact Registry builds (`epm-hosted`, `epm-hosted-bundles`), atomic `/opt/epm/releases/current` symlinks, and idempotent `inspect`/`plan`/`apply`/`verify`/`rollback`/`cleanup` with automatic `component_deployments` catalog sync.
