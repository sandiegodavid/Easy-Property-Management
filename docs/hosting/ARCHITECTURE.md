# Hosted MVP Live Architecture & Accepted Decisions

This document is the authoritative architectural reference for the hosted platform (`H01–H07` deployed on Pilot 0 `stedana.com` and candidate `epmdemo.xyz`, plus `STORAGE-001` R2 evidence storage and `SUB-001`–`SUB-003` unit-based subscriptions implemented and locally verified pending live rollout). For future `H08–H12` specifications, see [design/HOSTED_MVP_DESIGN.md](design/HOSTED_MVP_DESIGN.md). For step-by-step operational procedures and live host constants, see [operations/README.md](operations/README.md).

---

## 1. Production Topology

```text
Internet -> Cloudflare Edge -> Cloudflare Tunnel (epm-tunnel.service, LoadCredential)
              -> Caddy Gateway (epm-gateway.service, Unix admin socket, exact-host/method allowlists)
                  ├── admin.stedana.com   -> Shared Admin/Central container (epm-pilot0-admin:<release>)
                  │                            ├── Admin UI & API (Google + TOTP MFA, H07 Add Operator, SUB-001–003 policies, operator release visibility)
                  │                            ├── AdminControlBackupScheduler (24h jittered + hourly watchdog)
                  │                            ├── Admin Recovery Mode (D5 fallback via /run/epm/admin-recovery-authority.json)
                  │                            ├── Source inspection via UID-authenticated Host Agent identity relay
                  │                            ├── POST /internal/recovery-status (SO_PEERCRED + Ed25519)
                  │                            └── Loopback /health/live & /health/ready (:8081)
                  ├── login.stedana.com   -> Shared Admin/Central container (central login + Firebase helpers)
                  └── <slug>.stedana.com  -> Isolated Operator container (epm-pilot0-operator:<release>)
                                               ├── Private bridge (10.248.<slot>.0/30), dedicated UID/GID
                                               ├── ext4 prjquota trees (workspace / control / scratch)
                                               ├── WorkspaceBackupScheduler (hourly protection watchdog on Pilot 0)
                                               ├── Minimal Recovery Mode (503 recovery_mode_active on corrupt DB)
                                               ├── RO mount: /run/epm/maintenance-notice.json
                                               └── Loopback /health/live & /health/ready (:8081)

Host Services (systemd, Ubuntu 24.04 AMD64, single lifecycle owner, docker restart=no):
  ├── Live Pilot 0 / H07 units:
  │   ├── epm-operator-backup.timer (isolated per-workspace capture via backup proxy)
  │   ├── epm-backup-proxy.service   (uid=940, LoadCredential r2.json, SO_PEERCRED UID -> R2 prefix + Cloud KMS)
  │   ├── epm-host-guardian.service  (live HostAgent supervision, stop-only containment via StopRegistry)
  │   ├── epm-h03-identity.service   (shared Admin/Central lifecycle & ingress projection via /opt/epm/releases/current + /etc/epm/current-release.json)
  │   ├── epm-h07-{capacity,controller,worker,test-sender}.service (H07 onboarding & capacity publisher)
  │   ├── epm-gateway.service        (Caddy v2.11.9, fail-closed exact allowlists)
  │   ├── epm-tunnel.service         (cloudflared 2026.10.7, scoped tunnel credential)
  │   └── google-cloud-ops-agent     (metrics + redacted structured JSON logs -> Cloud Monitoring/Logging)
  └── Implemented STORAGE-001 units (pending Cloudflare Worker & GCP live rollout):
      ├── epm-r2-cred-issuer.service (isolated per-operator short-lived R2 temp cred & Ed25519 token issuer)
      ├── epm-blob-proxy.service     (SO_PEERCRED zero-plaintext streaming proxy -> Create-Only Worker / R2 / KMS)
      ├── epm-evidence-gc-reader.service & epm-evidence-gc.{service,timer} (fenced 7-day-grace orphan sweep)
      └── epm-storage-alerts.{service,timer} (internal R2 100/500 GB & combined GCP+CF budget alerts)
```

---

## 2. State & Store Ownership (6 SQLite Stores)

Executable DDL and table-level dictionaries live in [../database/overview.md](../database/overview.md). No runtime DDL or automatic schema recreation is permitted; schema resources are packaged explicitly per component under `application/database/`.

| Store (`HostedStore`) | Owner | Host Path (`epm-h02-host`) | Responsibility |
| --- | --- | --- | --- |
| `admin` | Admin / Central (`epm-pilot0-admin`) | `/srv/epm/data/host/h0312-identity/admin.sqlite` | Deployment metadata, approved `admin_principals`, `admin_sessions`, `operators`, `workspace_policies`, `workspace_subscriptions`, H07 provisioning/outbox tables, `invitations`, `operations`, `capacity_profiles`/`snapshots`/`commitments`, `qualified_releases`, `workspace_recovery_status`, `operator_source_observations`, `managed_identity_sessions`, `admin_audit`. |
| `admin-recovery` | Admin (`epm-pilot0-admin`) | `/srv/epm/data/host/admin-recovery/admin-recovery.sqlite` | Isolated Admin control-plane backup catalog and restore state (independent of `admin.sqlite`). |
| `host-inventory` | Host Agent (`epm-host-guardian` / `service_runtime` / `epm-ingress-projection`; projected read-only for `epm-backup-proxy`) | `/srv/epm/data/host/inventory/inventory.sqlite` (root `0600`) & `/run/epm-projections/backup-proxy/inventory.sqlite` (`0640 root:epm-backup-proxy`) | Host/filesystem binding, `operator_principals` (`host_uid`/`host_gid`), `ingress_bindings`, `host_receipts`, quota project reservations, and `cleanup_verified_at`. |
| `business` | Operator (`epm-pilot0-operator`) | `/srv/epm/data/workspace/<operator_id>/active/database/property-management.sqlite` | Core property management business data (identical schema to local standalone app). |
| `hosted-access` | Operator (`epm-pilot0-operator`) | `/srv/epm/data/control/<operator_id>/access.sqlite` | `access_meta` (`effective_access`, `access_epoch`, `effective_policy_id`, `plan_code`, `policy_version`, `max_units`, `storage_mode`, `subscription_lifecycle`, `subject`), `usage_state` (including restore overage tracking), operator browser sessions, CSRF, and revocation freshness cache. |
| `recovery` | Operator (`epm-pilot0-operator`) | `/srv/epm/data/control/<operator_id>/recovery.sqlite` | `recovery_meta` (`source_generation`, `restore_generation`, `active_business_ref`, KMS key ref, R2 namespace prefix), `backup_state`, `evidence_keys` (KMS-wrapped R2 CSE KEKs), and `evidence_ref_publication_state` (signed `evidence-refs.json` tracking). |

**Future schema evolution:** The project remains greenfield through AI triage delivery. Reassess migration requirements before admitting pilot users. See [implementation contracts](design/mvp/implementation-contracts.md) and the [schema upgrade research](research/SQLITE_SCHEMA_UPGRADE_WORKFLOW_2026-10-31.md).

---

## 3. Core Architectural Invariants & Accepted Decisions (`H01–H06`)

### Control Plane, Commands & Host Runtime (`H01–H02`)
- **Command & Effect Identity:** Every mutating Admin/Host command carries an explicit `idempotency_key` and canonical `semantic_hash`. Identical retries converge on the original identity; changed payloads on the same key fail closed (`409 Conflict`). Unknown completion stays `unknown` until verified from the owning source.
- **Single Lifecycle Owner:** The qualified host-agent launch path uses `docker restart=no` under systemd supervision (`epm-host-guardian.service`, `epm-h03-identity.service`). On policy drift, firewall loss, or quota/inventory uncertainty, guardian stops containers (`StopRegistry`) and fails closed.
- **Sandbox & Storage Isolation:** Each operator runs with a dedicated non-root UID/GID, read-only rootfs, dropped capabilities, `no-new-privileges`, pinned AppArmor/seccomp profiles, a dedicated private Docker bridge (`10.248.<slot>.0/30`), and three `ext4 prjquota` trees (`workspace`, `control`, `scratch`) mounted `rw,prjquota,nodev,nosuid,noexec` under `/srv/epm/data`. Stable `writer.lock` files prevent concurrent writers. The Pilot 0 manual launcher serves Operator containers with UID/GID `65532:65532`. Its isolated backup worker uses the registered per-operator host UID for proxy authentication.
- **External Containment:** Business ingress requires both Admin `desired_access = 'enabled'` (`setup_state IN ('ready_for_claim', 'active')`, exact `access_epoch`, verified `protection_state IN ('healthy', 'unchanged')`) and independent gateway/host projection (`WorkspaceRouteManifest`, `desired_state = 'eligible'`). Caddy enforces exact host/method allowlists (`separate_exact_host_method_allowlists_v3`), denies WebSocket `Upgrade` and `/admin`, `/__/auth`, `/internal`, `/debug`, `/metrics` on operator origins, and refuses `HEAD` (`403`).
- **Admin Source Inspection:** Admin reads live effective access and logical storage usage from a bound Operator through the UID-authenticated Host Agent identity relay. Admin verifies workspace ID and `access_epoch` before dispatch, the Operator verifies its active binding before responding, and unreachable or mismatched readings surface as unavailable without blocking normal workspace traffic.

### Managed Identity & Session Security (`H03`, updated in `H06.1`)
- **Origins & Providers:** `admin.stedana.com` (Admin: Google + TOTP MFA required), `login.stedana.com` (Central sign-in & one-use handoff), and `<slug>.stedana.com` (Operator origin; candidate host uses `epmdemo.xyz`). Opaque realm alias (`identity-epmdemo-v1`); Google OAuth runs in **Testing** mode (allowlist up to 100 test users) for Pilot 0.
- **Email-Link Quota (H06.1 Re-Pin):** Provider allowance is `100/day` (`provider_sends_per_day: 100`); application ceiling is `90/rolling-24h` (`deployment_sends_per_day: 90`), with 60s resend cooldown, 5/hr per-destination, and 20/hr per-network caps. In Pilot 0, Operator sign-in uses **Continue with Google** (the email-link send route is omitted; invitations are emailed manually by the operational owner).
- **Session & Freshness Bounds:** 30-day session ceiling, `<= 14`-day provider proof freshness, **5-minute (`300000 ms`) revocation freshness window** (fail closed `503` on provider outage without falsely revoking sessions), 32-session cap with atomic replacement, `__Host-` cookies, CSRF protection, and strict security headers (`HSTS`, `Permissions-Policy`, `nosniff`, `no-referrer`, `Cache-Control: no-store`, strict `CSP` on all routes except Firebase's `/__/auth/handler` and `/__/auth/iframe` which omit `CSP` so Google/TOTP popups function).
- **Redacted Structured Logging:** All hosted services emit single-line JSON logs via `app.platform.hosted_logging`, redacting `__Host-*` cookies, `Bearer` tokens, JWTs, DEKs, and R2/provider secrets.

### Storage, R2 Evidence & Unit Subscriptions (`STORAGE-001`, `SUB-001`–`SUB-003`)
- **Unmetered Fair-Use Evidence Storage (`STORAGE-001`, implemented & locally verified, pending live Worker/GCP rollout):** Legacy `50 MB` logical storage byte caps (`usable_bytes`) are retired (`storage_mode = "unmetered_fair_use"`, `usable_bytes = NULL`). Hosted uploaded photos, attachments, and evidence blobs are encrypted container-side (`epm-evidence-cse-v1`, chunked `AES-256-GCM` with KMS-wrapped workspace KEKs in `evidence_keys`) and stored in Cloudflare R2 (`epm-evidence`) via `epm-blob-proxy` (`SO_PEERCRED`) + `epm-r2-cred-issuer` + the Cloudflare Create-Only Evidence Worker, with category upload limits (25 MB email, 50 MB images/documents/audio, 100 MB video), `Range` media playback, reference-only backups (`epm-hosted-recovery-v2-r2-refs`), and fenced 7-day-grace GC / verified true erasure. See [r2-evidence-storage.md](design/mvp/r2-evidence-storage.md).
- **Physical Host Disk Safety (`r2-sqlite-v1`):** Host `ext4 prjquota` enforces a flat SQLite-only physical ceiling (`1 GiB` workspace / `64 MiB` control / `1.25 GiB` scratch with reserved restore headroom), replacing legacy byte-tier sizing profiles.
- **Unit-Based Workspace Policies (`SUB-001`–`SUB-003`, implemented & locally verified, pending hosted qualification):** `workspace_policies` and `workspace_subscriptions` govern workspace entitlements by active Spaces (`plan_code = 'pilot'` unlimited `max_units = NULL`, commercial tiers `10/25/50/100/Custom`). Portfolio counts active Spaces under active parents transactionally and enforces `unit_limit_exceeded` pre-commit under the shared workspace guard.
- **Capacity-Based Admission (No Arbitrary Cap):** New admissions require a fresh complete `capacity_snapshot` (published by `epm-h07-capacity.service`) and verified disk/inode/RAM headroom; unknown or exhausted headroom holds requests as `Capacity review required`.
- **Seeding:** Real Pilot 0 operators default to **Empty workspace**; optional **Sample portfolio** requires the pinned `demo/dataset.json` + `demo/seed.py` seed digest. Interrupted seeding stays `disabled` / `needs_attention` and never auto-replays over live data.

### Off-Host Encrypted Recovery & Maintenance (`H05–H06`)
- **Encryption & Proxy Isolation (H05 D1–D3):** Chunked `AES-256-GCM` backups with per-point DEKs wrapped by GCP Cloud KMS (`operator-workspace-kek` for workspaces, `admin-control-kek` for Admin control). `epm-backup-proxy.service` (`uid=940`) holds R2 credentials via systemd `LoadCredential` and fences every caller to its exact R2 prefix via kernel `SO_PEERCRED` UID → `operator_principals` in `inventory.sqlite`. Containers never see R2 credentials or cross-operator prefixes.
- **Operator-Authorized Restore Only (H05 D1/D10):** There is **no** Admin offline decrypt or customer workspace restore bypass. Workspace restore requires Operator authentication + strong step-up (10-min step-up, 10-min preview, 5-min confirm TTLs), stages into a fresh `incarnation-N` (preserving `prior-N` for 7 days), fences the old writer, and switches atomically.
- **Minimal Recovery Mode & Clean-Runtime Repair:** If `property-management.sqlite` is corrupt or missing, the Operator container boots into Minimal Recovery Mode (`503 recovery_mode_active`) and never initializes an empty DB. Admin's `repair_runtime` rebuilds the container while preserving `operator_id`, `workspace_id`, UID/GID, and data trees.
- **Admin Control Recovery (H05 D5):** If `admin.sqlite` is unreadable, `shared_identity_entry.py` automatically falls back to `create_admin_recovery_app()`, authenticating against `/run/epm/admin-recovery-authority.json` (persisted at `/etc/epm/admin-recovery-authority.json`) + Google + TOTP MFA + live Firebase revocation, while returning `503 admin_recovery_mode_active` on `login.stedana.com` (candidate: `login.epmdemo.xyz`).
- **Backup ownership and relay:** Pilot 0 Operator capture runs through a host timer. The Operator retains its hourly protection watchdog (28-hour overdue threshold). Admin control capture runs independently in the shared Admin/Central container. Operator capture does not require Admin availability. Signed protection summaries travel asynchronously through `recovery-status.sock` (`POST /internal/recovery-status`, `SO_PEERCRED` + Ed25519). See the [backup runbook](operations/backup-restore-and-maintenance.md#capture-ownership) for the live schedule and [recovery design](design/mvp/recovery.md#capture-verification-and-retention) for retention.
- **Shared Maintenance Window (H06 D5):** `/run/epm/maintenance-notice.json` (`0644`, `<= 8 KiB`, mounted read-only into Operator containers) drives `announced` banners and `in_progress` (`Updating your workspace`) UX while preserving unfinished client drafts.
- **Audited Break-Glass & 7-Day Retirement (H06 D10):** Support defaults to metadata-only; any broader troubleshooting requires written operator consent and audited time-boxed `admin_audit` entries. Retired workspaces are disabled with a final verified backup on Day 0, held 7 full days, and explicitly retired (`retire_resources` + `cleanup_verified_at`) on Day 7+.
