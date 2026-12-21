# Hosted R2 Evidence Storage & Storage-Quota Retirement (`STORAGE-001`)

[Hosted MVP design index](../HOSTED_MVP_DESIGN.md) · [Delivery plan](delivery-plan.md) · [Feature backlog](../../../FEATURE_BACKLOG.md) · [Files module](../../../modules/files.md) · [Live Architecture](../../ARCHITECTURE.md)

**Status:** Proposed design for review (2026-12-21) — **Design only**: no code, schema changes, or data migration are authorized or implemented by this document.

---

## 1. Context, Goals, and Non-Negotiable Constraints

Today, hosted Operator workspaces store both SQLite business data and managed evidence blobs (`files/managed/<sha256>`) on local host disk inside per-operator `ext4 prjquota` trees (`50 MB` logical storage cap on Free Pilot 0, with planned `200 MB` / `1 GB` paid tiers in `H08`). That couples photo, document, email, audio, and video growth directly to scarce GCE host disk and ties pricing to storage tiers that do not match the planned unit-count-based commercial model.

This design (`STORAGE-001`) specifies:
1. Moving hosted operator photo, attachment, and evidence blobs off container disk to **Cloudflare R2** while keeping **local/demo filesystem mode (`files/managed/<sha256>`) first-class permanently** behind the existing `FileContentStore` port.
2. Retiring user-facing logical storage quotas (`50 MB / 200 MB / 1 GB`) and Settings storage-quota bars in the same change, replacing them with a config-driven internal SQLite-only host disk safety cap, internal per-operator R2 usage/operation metrics with ops threshold alerts (`100 GB` / `500 GB`), and a fair-use clause — leaving `access_meta` clean for future unit-count-based tiers.

### Current Baseline Preserved
- **One container & one business SQLite per operator workspace**, with per-operator UID/GID fencing, read-only rootfs, private Docker bridge (`10.248.<slot>.0/30`), and `ext4 prjquota` trees.
- **Zero cloud credentials and zero direct R2 egress inside Operator containers** (established by `H05` `epm-backup-proxy.service`).
- **No-Admin-offline-decrypt invariant:** Admin never holds workspace decryption keys and cannot read or decrypt operator files offline.
- **No AI side channel:** Future AI triage proposals execute through the exact same `FILE-001` and owning-domain command/audit path as human operators.
- **No premature commercial features:** Pricing tiers, multi-user staff collaboration, and payment processing do not exist yet and remain out of scope here.
- **Mandatory record ownership:** Every stored file must belong to an owning domain record (property, space/unit, lease, inspection observation, maintenance issue/journal, expense, deposit, owner-reported rent, or intake source) via `FileLinkPolicyRegistry`. Generic unlinked file hosting is forbidden.

---

## 2. Architecture Overview

```text
Browser (Operator / future Portal)
   │  HTTPS · Cache-Control: no-store · Range support
   │  In-memory SPA blob-URL cache (tab lifetime, cleared on logout/unload)
   ▼
Caddy Gateway -> Isolated Operator Container (dedicated host UID/GID, private bridge)
   ├── FILE-001 API + Upload Verifier (MIME allowlist, magic bytes, OOXML check, size caps)
   ├── Content-Addressed Deduplication (SHA-256) + FileLinkPolicyRegistry
   ├── Container-Side Chunked AES-256-GCM CSE (workspace DEK + HKDF per-blob key)
   ├── Business SQLite (local disk; references R2 blobs by content_sha256)
   └── Local/Demo Mode: FilesystemContentStore (files/managed/<sha256>, permanent)
         │  (Hosted Mode only) AF_UNIX + SO_PEERCRED UID
         ▼
Host: epm-blob-proxy.service (dedicated system UID, LoadCredential R2 token & KMS)
   ├── Resolves kernel SO_PEERCRED UID -> operator_id prefix via RO inventory.sqlite
   ├── Enforces config-driven per-operator rate limits & concurrency caps
   ├── Wraps/unwraps per-workspace evidence DEK via GCP Cloud KMS (no plaintext blobs)
   ├── Narrow R2 token: PutObject / GetObject / HeadObject ONLY (zero DeleteObject)
   └── Emits per-operator dedup_bytes, object_count, Class A/B ops metrics
         │
         ▼
Cloudflare R2: shared `epm-evidence` bucket (separate from `epm-backups`)
   └── operators/<operator_id>/blobs/<sha256>   (immutable ciphertext envelopes)

Host-Only Privileged Job (epm-evidence-gc / retirement-erasure, separate R2 delete token):
   ├── 7-day-grace uncommitted orphan sweep (cross-checked against live DB + all backups)
   └── True physical + cryptographic erasure on explicit operator erasure / Day-7+ retirement
```

---

## 3. Design Decisions & Alternatives Considered

### Decision 1 — Bucket Topology: Shared Evidence Bucket with Per-Operator Prefixes

**Decision:** Use one dedicated **shared R2 evidence bucket (`epm-evidence`)**, separate from `epm-backups`, with strict per-operator prefixes:
`operators/<operator_id>/blobs/<content_sha256>`.

- **Token granularity & blast radius:**
  - The hot-path `epm-blob-proxy` R2 token is scoped exclusively to `epm-evidence` with **`PutObject`, `GetObject`, and `HeadObject` permissions only** (zero `DeleteObject`, zero `ListBucket` on hot path, zero access to `epm-backups`).
  - Operator containers never hold this token; `epm-blob-proxy` binds every request to `operators/<operator_id>/blobs/` via kernel `SO_PEERCRED` UID → `inventory.sqlite`.
  - If the hot-path proxy R2 token leaks externally, the attacker still receives only **ciphertext** (Decision 3 — per-workspace KMS-wrapped encryption) and **cannot delete** any evidence or access `epm-backups`.
  - On operator retirement or an explicit data-erasure request, the host-only privileged erasure job deletes every object under `operators/<operator_id>/blobs/`, destroys the workspace's wrapped evidence DEK, and verifies zero remaining keys under that prefix.

**Alternatives considered and rejected:**
1. **One R2 bucket per operator (`epm-ev-<operator_id>`):**
   - *Cost at 100 operators:* Cloudflare R2 does not charge per bucket ($0 direct cost difference vs shared bucket; default limit is 1,000 buckets/account).
   - *Why rejected:* Requires an **account-level Cloudflare bucket-admin API token** in the provisioning plane (far higher blast radius if compromised — can create/delete any bucket in the account), adds bucket creation/configuration/deletion failure states to `H07` provisioning and retirement, complicates uniform lifecycle/monitoring configuration, and hits Cloudflare R2's 1,000-bucket default ceiling if growth exceeds 1,000 operators. Combined with `SO_PEERCRED` prefix confinement (Decision 2) and per-workspace cryptographic keys (Decision 3), a shared bucket achieves equivalent isolation without bucket-admin credentials or a 1,000-operator scaling wall.
2. **Reusing `epm-backups` for live evidence blobs:**
   - *Why rejected:* Couples live hot-path traffic/tokens with off-host disaster-recovery storage and widens blast radius if either credential is rotated or exposed.

---

### Decision 2 — Credential Path & Container Isolation: Host-Side `epm-blob-proxy` over `AF_UNIX`

**Decision:** Introduce a dedicated host-side systemd service **`epm-blob-proxy.service`** (separate system user/UID from `epm-backup-proxy`), holding R2 credentials via systemd `LoadCredential` and listening on a host-managed `AF_UNIX` socket mounted into each Operator container.

- **Preserves zero-credentials-in-container invariant:** Operator containers continue to hold **zero R2 credentials** and retain **zero direct outbound internet egress** to `*.r2.cloudflarestorage.com` on their private bridges.
- **Authentication & confinement:** Every connection is authenticated by kernel `SO_PEERCRED` (UID/GID) against the read-only `host-inventory` projection (`operator_principals`), mapping the caller deterministically to its exact `operator_id` prefix. Cross-operator prefix access is rejected fail-closed (`403` / `BlobProxyDenied`).
- **Narrow verb surface:** Exposes only `put_blob(sha256, stream)`, `get_blob(sha256, byte_range?)`, `head_blob(sha256)`, and `wrap_dek` / `unwrap_dek` (KMS). No `delete_blob` or `list_blobs` verb exists on the container-facing socket.
- **Rotation & revocation:** Rotating the R2 API token is a single host-side `LoadCredential` update + reload of `epm-blob-proxy.service` (zero per-container secret distribution). Revoking an operator's access stops/fences the container and removes its principal binding from the proxy projection immediately.
- **Compromised-container blast radius:** A fully compromised Operator container can only `put`/`get`/`head` blobs within its own `operators/<operator_id>/blobs/` prefix, subject to proxy-enforced rate limits and daily volume ceilings. It cannot delete existing blobs, cannot reach any other operator's prefix, cannot obtain R2 credentials, and cannot access `epm-backups`.

**Alternatives considered and rejected:**
1. **Temporary prefix-scoped credentials minted into containers (Cloudflare R2 STS):**
   - *Why rejected:* Violates the zero-credentials-in-container invariant (stolen credentials work directly against R2 from anywhere until TTL expiry), requires opening container outbound internet egress to R2, and moves rate limiting/metrics out of the trusted host boundary.
2. **Scoped long-lived R2 tokens mounted into containers:**
   - *Why rejected:* Largest blast radius, requires container egress to R2, and creates per-operator token rotation/revocation operational toil.

---

### Decision 3 — Encryption Model, Key Custody, Performance & Pilot 0 Disclosure

**Decision:** **Per-workspace client-side encryption (CSE) executed inside the Operator container**, using a per-workspace 256-bit evidence KEK wrapped by GCP Cloud KMS (`operator-workspace-kek`) and **HKDF-SHA256** to derive a unique per-blob encryption key, encrypting blobs as chunked **`AES-256-GCM`** streams (e.g., 1 MiB chunks) with AAD binding `operator_id || workspace_id || content_sha256 || chunk_index || format_version`.

- **Where encryption executes:** Inside the **Operator container** (mirroring `hosted_recovery` backup crypto).
  - Plaintext evidence never leaves the operator's UID-isolated container process; `epm-blob-proxy` remains a **zero-plaintext ciphertext pipe**.
  - Crypto CPU and chunk buffers are charged to the operator container's own cgroup rather than starving a shared host proxy.
- **Key custody & no-Admin-offline-decrypt invariant:**
  - Each workspace stores its KMS-wrapped `evidence_kek_ciphertext` inside its private control store (`recovery.sqlite` or `access.sqlite`, outside portable business SQLite) and its backup manifest header.
  - Only the Operator container's UID can ask `epm-blob-proxy` to unwrap its workspace KEK via Cloud KMS during active operator execution or operator-authorized restore. **Admin never holds the workspace KEK, has no unwrap RPC, and cannot decrypt operator files offline.**
  - Note: Like `H05` backups, a fully compromised root host/GCP IAM administrator with access to Cloud KMS could technically unwrap keys — hence the platform uses **platform-managed encryption keys (not zero-knowledge)**, disclosed explicitly below.
- **Hot-path latency & compute cost:**
  - **Cloud KMS:** ~15–40 ms **only on workspace KEK cache miss** (once at container warm-up or periodic TTL refresh, e.g., 30 minutes). Steady-state uploads/downloads incur **0 ms KMS latency**; in-memory HKDF key derivation takes `< 0.05 ms`.
  - **AES-256-GCM (AES-NI on GCP x86-64, ~1–3 GB/s per core):** ~2–5 ms CPU for a 5 MB photo, ~20–40 ms for 50 MB doc/audio, ~40–80 ms for 100 MB video (< 5% of network transfer time). Chunked streaming bounds peak RAM to **~2–4 MiB per active transfer**.
- **Restore:** On operator-authorized restore, the restored workspace unwraps its KMS-wrapped `evidence_kek_ciphertext` via `epm-blob-proxy` and can immediately decrypt every referenced R2 blob.

**Alternatives considered and rejected:**
1. **R2 server-side encryption at rest only (Cloudflare-managed AES-256):**
   - *Why rejected:* R2 stores plaintext under Cloudflare-managed keys, weakening cross-tenant cryptographic separation if an R2 credential leaks, and forces weakening the disclosure to admit that live evidence is not encrypted with Stedana KMS keys.
2. **Per-blob KMS-wrapped DEK:**
   - *Why rejected:* Adds a Cloud KMS RPC (`15–40 ms` + KMS API cost) on every uncached upload/download without meaningful security gain over a KMS-wrapped workspace KEK + HKDF per-blob key with strict `operator_id || content_sha256` AAD.
3. **Executing CSE inside `epm-blob-proxy` on the host:**
   - *Why rejected:* Exposes every operator's plaintext inside a single shared host daemon and puts all video/photo crypto CPU/RAM on the host proxy instead of per-operator cgroups.

#### Pilot 0 Disclosure — Exact Word-by-Word Audit

- **Previous Pilot 0 disclosure:**
  > *"Free, invitation-only, best-effort, 24-hour nightly backup objective, platform-managed encryption keys (not zero-knowledge), no SLA."*
- **Permitted wording by encryption option:**
  - *R2 at-rest only (rejected):* Could **not** claim uniform platform-managed encryption keys across backups and live files; would have to state *"platform-managed keys for backups and Cloudflare-managed encryption at rest for uploaded files."*
  - *Per-workspace CSE with KMS-wrapped KEK (selected):* Preserves **every single existing claim verbatim** while accurately clarifying how evidence blobs are stored and subject to fair use.
- **Approved updated Pilot 0 disclosure (word for word):**
  > *"Free, invitation-only, best-effort service with a 24-hour nightly database backup objective, durable encrypted cloud object storage for uploaded evidence, platform-managed encryption keys (not zero-knowledge), fair-use limits for property-management records only, and no SLA."*
- **Fair-use clause (terms & Settings notice):**
  > *"Attachment storage is provided for bona fide property-management records (leases, inspections, receipts, maintenance evidence, and related communications) linked to your portfolio. Using Stedana as general cloud storage, archival bulk media hosting, or non-property-record file storage is not permitted and may result in rate limiting or account review."*

---

### Decision 4 — Backup, Restore & Portable Export Semantics

- **Reference-only nightly hosted backups (no blob duplication):**
  - Nightly hosted backup points capture consistent SQLite snapshots (`property-management.sqlite` + workspace manifest + `evidence_kek_ciphertext` reference) and a **referenced blob digest list** (`blob_refs`: sorted list of `(content_sha256, size_bytes)` from `file_content_locations`).
  - Backup archives **do not duplicate R2 evidence blob bytes**, keeping backup size, capture duration, and R2 storage costs small and predictable.
  - Because backup points rely on R2 blobs remaining intact, committed R2 blobs are **immutable (`If-None-Match: *`)** and **never physically deleted** while active or while any retained backup point references them (Decision 5).
- **How the 24-hour backup objective applies:**
  - **Structured database state (SQLite):** Protected by the **24-hour nightly backup objective** (up to 24 hours of SQLite changes at risk between nightly points on Free; future paid cadence unchanged for SQLite).
  - **Uploaded evidence blobs:** Durable in R2 immediately upon upload commit (before SQLite metadata is marked `available`), encrypted client-side, and protected against hot-path deletion across all backup retention windows.
- **Operator-authorized restore & missing-blob behavior (never silent evidence loss):**
  - Restore continues to require Operator authentication + strong step-up (preserving `H05 D1/D10`, zero Admin bypass).
  - After staging and validating the restored SQLite database, the restore engine reconciles every distinct `content_sha256` referenced by `file_content_locations` against R2 via bounded `epm-blob-proxy` `head_blob` checks (confirming existence and ciphertext integrity metadata).
  - **If any referenced blob is missing or fails integrity:** Restore **completes** for all SQLite business records (so one lost photo never locks an operator out of their rent roll, leases, or financial ledger), transitions only the affected `file_content_locations` rows to `storage_state = 'missing'` (or `'quarantined'` on integrity failure), writes a correlated system audit event (`storage_verified` / `restore_missing_evidence`), and displays a prominent persistent recovery warning banner in the UI/Settings listing affected records. **Alternative rejected:** Aborting the entire restore on a single missing attachment (unacceptable disaster-recovery blast radius).
- **Portable operator exports (`export`):**
  - Self-service/CLI portable exports remain **self-contained and lock-in-free**: unlike nightly hosted backups, an explicit portable export streams, decrypts, hash-verifies, and embeds referenced R2 blobs into the passphrase-encrypted portable archive (rewriting `file_content_locations` in the exported snapshot to `storage_provider = 'local'`, `local_relative_path = 'managed/<sha256>'`), so an exported archive can always be opened in local/demo mode without R2.

---

### Decision 5 — Deletion, Garbage Collection, Bucket Lock & True Erasure

- **Active workspace (no physical delete):**
  - Preserves `FILE-001` semantics: logical file records and R2 blobs have no physical-delete lifecycle in day-to-day operation. Operators can archive incorrect `file_links` (irreversible, audited, revision `1 → 2`); the underlying blob stays immutable so historical audit trails and retained backup points remain intact.
- **Unsubscribing, cancellation, or downgrade:**
  - **Never deletes files or blobs.** Consistent with `PRODUCT_BRIEF.md`, subscription cancellation, access disablement, and workspace retirement are strictly separate operations.
- **Split-token privilege (hot path vs privileged GC/erasure):**
  - `epm-blob-proxy` holds a restricted R2 token with **`PutObject`, `GetObject`, `HeadObject` ONLY** (zero `DeleteObject`).
  - A separate, host-only privileged service/job (`epm-evidence-gc` / retirement runner, never reachable from any container) holds a separate R2 token with `ListBucket` + `DeleteObject` scoped to `epm-evidence`.
- **Uncommitted orphan sweep (7-day grace period):**
  - If an upload publishes a ciphertext object to R2 but crashes before SQLite commits (and inline rollback fails or never runs), that blob becomes an uncommitted orphan.
  - `epm-evidence-gc` sweeps an object under `operators/<operator_id>/blobs/<sha256>` **only if ALL three conditions hold:**
    1. Object age in R2 exceeds the configured **grace period** (default **7 days**);
    2. Digest is **absent from the operator's live SQLite** `file_records` / `file_content_locations` (checked on a consistent read-only snapshot);
    3. Digest is **absent from every retained backup manifest** `blob_refs` for that operator.
  - Because blobs are content-addressed and deduplicated within a workspace, an uncommitted upload failure on an *already-existing* digest must **never** delete the shared blob.
- **True operator data-erasure / Day-7+ retirement cleanup:**
  - When an operator explicitly requests **data cleanup / erasure** (or completes explicit Day-7+ workspace retirement):
    1. Disable access and fence the container so no new writes can occur;
    2. Delete every R2 object under `operators/<operator_id>/blobs/` in `epm-evidence` and every backup object under `operators/<operator_id>/` in `epm-backups`;
    3. Purge host `workspace`, `control`, and `scratch` trees (including `evidence_kek_ciphertext`, SQLite DB, and `recovery.sqlite`);
    4. Re-list both R2 prefixes and assert **0 remaining objects**;
    5. Record a tamper-evident metadata-only erasure receipt (`cleanup_verified_at` / `erasure_verified_at` in `host-inventory` and `admin_audit`, containing zero PII or file contents).
- **Bucket Lock tradeoff (explicitly decided):**
  - **No hard Compliance-mode R2 Bucket Lock (WORM).** Compliance-mode WORM cannot be overridden even by the platform owner and would legally prevent honoring immediate operator erasure requests. Instead, accidental/compromised deletion on the hot path is prevented by **split-token privilege** (zero `DeleteObject` in `epm-blob-proxy`) + strict 3-way GC verification. *(Optional future hardening: R2 Governance-mode lock with privileged override only if later enterprise compliance demands it.)*

---

### Decision 6 — Accounting, Admission & Removal of Storage-Based Quotas

- **Retire user-facing storage quotas in this design (`Q1: Option B`):**
  - Remove `50 MB / 200 MB / 1 GB` logical storage quota enforcement, logical storage quota refusal errors on uploads/writes, and the Settings storage-quota usage bar (`50 MB` meter).
  - Update `access_meta` / `storage_policies` semantics: deprecate `usable_bytes` as a user-facing billing limit and keep `effective_policy_id` / policy metadata extensible for future **unit-count-based pricing tiers** (not implemented here).
- **Internal SQLite-only host disk safety cap (`ext4 prjquota`):**
  - Retain per-operator `ext4 prjquota` strictly as an **internal kernel-enforced infrastructure safety ceiling** for SQLite + WAL + temporary upload staging (`scratch`) so a single container can never exhaust the shared GCE host disk.
  - Simplifies `H04` / `H08` physical capacity qualification: host disk sizing only needs to qualify one flat SQLite + scratch profile per host generation rather than separate `50 MB / 200 MB / 1 GB` tier profiles (and eliminates `prjquota` resizing on plan changes).
  - **Baseline per-tree `ext4 prjquota` comparison (flat across all tiers after `STORAGE-001`):**

    | `ext4 prjquota` tree | Before (Pilot 0 `H05.9`, 50 MB incl. blobs) | After `STORAGE-001` (blobs in R2, flat profile) | Contents |
    | --- | --- | --- | --- |
    | **`workspace`** | 185 MiB (`193,986,560` B) · `6,400` inodes | **512 MiB** (`536,870,912` B) · `2,048` inodes | `property-management.sqlite`, WAL/SHM, `workspace.json`, 7-day `prior-N` restore copy (zero blob files) |
    | **`control`** | 17 MiB (`17,825,792` B) · `768` inodes | **32 MiB** (`33,554,432` B) · `768` inodes | `access.sqlite`, `recovery.sqlite` (incl. wrapped workspace KEK), writer locks |
    | **`scratch`** | 109 MiB (`114,294,784` B) · `3,328` inodes | **512 MiB** (`536,870,912` B) · `1,024` inodes | Temp upload staging (sized for up to 4 concurrent uploads / 100 MB video verification) + SQLite backup/restore staging |
    | **Total / operator** | ~311 MiB · `10,496` inodes *(~3–4 GB on old 1 GB tier)* | **~1.03 GiB (~1 GB)** · `3,840` inodes | Flat for all tiers regardless of R2 blob volume (~100 GB host disk for 100 operators) |

  - **Where each limit is stored & configurability:**
    - **`ext4 prjquota` byte/inode ceilings (configurable via versioned profiles, NOT an unguarded flat file):**
      1. **Cluster/default definition:** Stored as an immutable versioned row in `admin.sqlite` → `capacity_profiles` (e.g., `r2-sqlite-v1`, replacing `pilot0-free-v1`) so Admin capacity-headroom math (`capacity_commitments`) always reconciles against exact qualified ceilings. To change defaults for future operators, register a new profile version (`r2-sqlite-v2`) rather than mutating old rows in place.
      2. **Per-operator live enforcement:** Stored in `host-inventory` (`inventory.sqlite`) → `resource_bindings` (`workspace_byte_ceiling`, `control_byte_ceiling`, `scratch_byte_ceiling` and matching inode ceilings), applied to the kernel via `ext4 prjquota` and drift-checked by `epm-host-guardian`. Individual operators with unusually large SQLite portfolios can be bumped explicitly via an audited Host Agent `resource_bindings` update without changing the global profile.
      3. *Why not a plain reloadable JSON file for `prjquota`?* Letting a flat config file silently change kernel disk ceilings would drift from `admin.sqlite` capacity commitments and break `epm-host-guardian`'s fail-closed drift detection.
    - **R2 hot-path policies (configurable via reloadable host config file):**
      - Stored in a root-owned host config file (e.g., `/etc/epm/blob-proxy-policy.json`, with optional per-operator override map): upload/download rate limits, concurrency cap, category max file sizes (`50 MB` / `25 MB` / `100 MB`), orphan grace window (`7 days`), and internal R2 alert thresholds (`100 GB` / `500 GB`). These do not affect host disk capacity math and should be tunable via config reload without a code deploy or schema change.
- **Internal per-operator R2 storage & operation metrics + alerts (config-file driven):**
  - `epm-blob-proxy` and a periodic host-side metrics job track per-operator:
    - `dedup_bytes` (sum of distinct `content_sha256` bytes in `epm-evidence`),
    - `object_count`,
    - `class_a_ops` (`PutObject`), `class_b_ops` (`GetObject`, `HeadObject`),
    - `upload_bytes_24h` and `download_bytes_24h`.
  - Metrics are exported to GCP Cloud Monitoring / Admin internal diagnostics (never surfaced as a user-facing billing meter).
  - **Alert thresholds (configured in host config file, default `100 GB` and `500 GB`):**
    - `>= 100 GB`: **Soft ops warning** (investigate portfolio size vs fair-use pattern; writes continue normally).
    - `>= 500 GB`: **High-priority ops alert** (manual fair-use review / operator outreach; never silently deletes data).
- **Settings & Admin reporting:**
  - **Operator Settings:** Displays plan status (e.g., `Free pilot`), updated Pilot 0 disclosure + fair-use notice, backup protection freshness, and self-service restore/export controls — **no** `50 MB` storage quota bar.
  - **Admin portal:** Retains internal per-operator diagnostics (SQLite bytes + R2 deduplicated blob bytes/object count + alert state) for capacity and fair-use monitoring.

---

### Decision 7 — Availability, Degraded-Evidence State, Upload Failure & Idempotency

- **Degraded-evidence state when R2 or `epm-blob-proxy` is unreachable:**
  - Business records (Home, Properties, Spaces, Leases, Inspections, Money, Maintenance, Tasks, Intake metadata) remain **100% readable and writable**.
  - Attachment lists continue to render from SQLite metadata (`originalName`, `mediaType`, `sizeBytes`, `createdAt`, owning link).
  - Attempting to download or preview an R2-backed file while R2/proxy is unreachable returns **`503 Service Unavailable`** with `code: "file_provider_unavailable"` and renders an inline **"Evidence temporarily unavailable — retry later"** notice on the attachment control (never triggering the workspace gate, never showing an empty list, and **never mutating `storage_state` to `missing`** — an outage is not evidence loss).
- **Upload failure semantics:**
  - Uploads stream through validation → SHA-256 hashing → chunked encryption → `epm-blob-proxy` `put_blob` **before** opening the SQLite write transaction.
  - If R2/proxy is unreachable or times out, upload fails closed with **`503 file_provider_unavailable`** and zero SQLite rows are written.
  - Under `OPS-001` recoverable forms, unfinished form fields remain preserved and the failed attachment prompts for reselection/retry without duplicating an already-committed parent record (e.g., a payment or inspection observation).
- **Retry & idempotency under `file_command_operations`:**
  - Preserves exact `FILE-001` command idempotency (`idempotency_key` + `request_fingerprint` over normalized metadata, verified `content_sha256`, and owning link target).
  - On **same-key replay** after a lost HTTP response: `file_command_operations` returns the exact original receipt without republishing bytes (or, if a race staged bytes for a new digest, cleans up only unreferenced newly staged local temp files — never deleting a deduplicated R2 blob).
  - On **same-key payload mismatch:** fails closed (`409 file_command_conflict`).
  - On **SQLite commit failure after R2 `put_blob`:** because the hot-path proxy has no `DeleteObject`, any newly published uncommitted R2 object is safely handled by the 7-day-grace orphan sweep (Decision 5) and logged/surfaced via `file_publication_cleanup_attentions` if needed, with zero risk of deleting an existing deduplicated blob.
- **AI triage parity:**
  - Any future AI triage workflow that attaches or references evidence must invoke the exact same `FileService` / `file_command_operations` / `FileLinkPolicyRegistry` path (with `actor_kind` and audit attribution), never talking to `epm-blob-proxy` directly.

---

### Decision 8 — Serving Path, Caching & Future Portal Access

- **App-proxied streaming downloads (presigned URLs rejected):**
  - All hosted downloads go through `GET /api/files/{file_id}/content` on the Operator app:
    1. Authenticate caller session & verify authorization against the owning record;
    2. Look up `file_records` + `file_content_locations` in SQLite; reject `storage_state != 'available'` with `409 file_content_unavailable`;
    3. Fetch encrypted chunks from `epm-blob-proxy` (supporting HTTP **`Range`** requests for audio/video playback by mapping byte ranges to chunk boundaries);
    4. Decrypt & authenticate each `AES-256-GCM` chunk in memory inside the Operator container, verifying integrity;
    5. Stream response with `Content-Disposition: attachment` (or safe inline for allowlisted image/PDF/audio/video preview endpoints if explicitly requested, never HTML/SVG), `X-Content-Type-Options: nosniff`, and `Cache-Control: no-store`.
  - **Why presigned R2 URLs are rejected:** (1) Incompatible with client-side encryption (R2 only stores ciphertext); (2) A leaked presigned URL grants bearer access until TTL expiry even after operator session revocation or portal grant revocation; (3) Requires exposing an R2 public/custom domain outside Caddy/Tunnel allowlists.
- **Caching policy (`Q12: Option A`):**
  - **HTTP responses:** Always send **`Cache-Control: no-store`** so decrypted leases, IDs, and receipts are never written to browser HTTP disk cache (protecting shared devices and ensuring immediate effect on logout/revocation).
  - **Client SPA in-memory cache:** Bounded in-memory LRU cache (`Map<fileId, BlobURL>`, e.g., max 25 items / 50 MiB, thumbnails/images only) scoped strictly to the current browser tab lifetime, revoking all `BlobURL`s on logout, session expiry, workspace switch, or page unload.
  - **Optional container-side cache:** If host metrics later show hot-read pressure on repeated photo views, an optional bounded in-memory LRU cache inside the Operator container (never persisted across container restarts) can cache verified chunks within the operator's cgroup.
- **Future Tenant & Owner Portals (`PORTAL-001` / `PORTAL-002`):**
  - Portal downloads follow the exact same app-proxied path: the Operator container enforces the caller's lease/owner grant against the file's active `file_links` before requesting ciphertext from `epm-blob-proxy`. Revoking a tenant/owner grant takes effect on the very next request with zero presigned-URL lag.

---

### Decision 9 — Attachment Blob Management & Rate Limiting

- **Workspace-scoped content-addressed deduplication:**
  - Key format: `operators/<operator_id>/blobs/<content_sha256>`.
  - Before calling `put_blob`, the container checks `head_blob(sha256)` via `epm-blob-proxy` (or checks an existing `available` `file_content_locations` row with the same `content_sha256`). If the encrypted object already exists in R2 for this workspace and its integrity metadata matches, upload skips re-uploading duplicate bytes while still creating a distinct logical `file_records` + `file_links` row with its own filename, upload timestamp, and audit trail.
  - **Cross-operator deduplication is explicitly rejected** (would leak existence of another operator's files via side-channel timing/existence and break per-workspace encryption/erasure).
- **Local/demo mode stays first-class permanently:**
  - `FileContentStore` remains the storage abstraction:
    - Local/demo mode uses `FilesystemContentStore` (`files/managed/<sha256>`), `storage_provider = 'local'`.
    - Hosted mode uses `R2ProxyContentStore` (`epm-blob-proxy`), `storage_provider = 'r2'`, `r2_object_key = 'operators/<operator_id>/blobs/<sha256>'` (and `encryption_format` / envelope metadata).
  - `file_content_locations` schema evolution (deferred to implementation) will cleanly support `'local'` and `'r2'` without ever reintroducing `'s3'`.
- **Per-operator rate limiting (config-file driven):**
  - Enforced at both the Operator API boundary (per-operator token bucket) and `epm-blob-proxy` (authoritative host defense-in-depth, keyed by `SO_PEERCRED` UID), returning `429 Too Many Requests` with `Retry-After` and structured `code: "file_rate_limited"`.
  - **Initial configurable defaults** (stored in host config file, e.g., `/etc/epm/blob-proxy-policy.json`, reloadable without code changes):
    - Uploads: **30 / minute**, **300 / day**, **2 GB / day** ingress volume burst (tunable per operator override).
    - Downloads: **120 / minute**.
    - Concurrency: **4 concurrent active blob transfers** per operator.
    - General file metadata/API calls: bounded per-operator request rate consistent with existing gateway/app limits.

---

### Decision 10 — Allowed File Types, Category Size Limits & Upload Verification

Uploads are verified **server-side** before encryption or R2 publication (never trusting client-supplied extensions or `Content-Type` headers alone):

| Category | Max Size (decimal MB, config-driven) | Allowed Formats (allowlist) | Verification Method |
| --- | ---: | --- | --- |
| **Images** | **50 MB** | JPEG (`image/jpeg`), PNG (`image/png`), WebP (`image/webp`), HEIC/HEIF (`image/heic`, `image/heif`), TIFF (`image/tiff`) | Magic-byte signature check; reject SVG (`image/svg+xml`) |
| **Documents** | **50 MB** | PDF (`application/pdf`), plain text (`text/plain`), CSV (`text/csv`), OOXML Word/Excel/PowerPoint (`.docx`, `.xlsx`, `.pptx`), legacy Office (`.doc`, `.xls` only if required) | Magic bytes; for OOXML, inspect ZIP central directory for required `[Content_Types].xml` + OOXML part paths and bounded entry count/uncompressed ratio (zip-bomb defense) |
| **Email** | **25 MB** | RFC 5322 `.eml` (`message/rfc822`), Outlook `.msg` (`application/vnd.ms-outlook`) | Header/OLE2 signature check |
| **Audio** | **50 MB** | MP3 (`audio/mpeg`), M4A/AAC (`audio/mp4`, `audio/aac`), WAV (`audio/wav`), OGG/Opus (`audio/ogg`), WebM audio (`audio/webm`) | Container/frame magic-byte signature check |
| **Video** | **100 MB** | MP4 (`video/mp4`), QuickTime MOV (`video/quicktime`), WebM (`video/webm`) | Container `ftyp` / EBML magic-byte check |

- **Explicitly rejected (HTTP `415 Unsupported Media Type` / `422`):**
  - **All raw archives:** `.zip`, `.tar`, `.gz`, `.bz2`, `.xz`, `.7z`, `.rar`, `.iso`, `.dmg` (eliminates bulk non-evidence archival abuse and nested archive bombs).
  - **Executables, scripts & active web content:** `.exe`, `.dll`, `.sh`, `.bat`, `.ps1`, `.js`, `.mjs`, `.html`, `.htm`, `.xhtml`, `.svg`, `.xml` (prevents stored XSS and malware distribution).
  - **MIME/content mismatch:** Any upload whose declared extension/MIME category disagrees with its detected magic bytes fails closed (`422 file_type_mismatch`).
- **Oversized uploads:** Streamed with hard byte counter; abort immediately upon exceeding the detected category limit with `413 Payload Too Large` and structured `code: "file_too_large"` naming the category limit.
- **Malware / AV scanning:** Explicitly deferred from initial `STORAGE-001` rollout (operator-only uploads); must be revisited as a gate before opening untrusted tenant/external uploads in `PORTAL-001`.

---

## 4. UI Scope & End-to-End Acceptance Criteria

Per the operator experience and frontend architecture contracts, `STORAGE-001` is only complete when the full end-to-end operator and Admin UI workflows are delivered and verified:

1. **Settings — Disclosure, Fair Use & Removal of Storage Quota Bar:**
   - Remove the `50 MB` logical storage usage/quota bar and over-quota lock messaging from Operator Settings (`hosted-settings.tsx`).
   - Display the approved word-by-word Pilot 0 disclosure and fair-use summary cleanly in Light and Dark themes (WCAG 2.2 AA).
   - Retain backup protection freshness, restore controls, and portable export controls.
2. **Upload Validation & Rate-Limit Feedback:**
   - Reject disallowed file types (e.g., `.zip`, `.svg`, `.exe`) and oversized files per category (50 MB / 25 MB / 100 MB) with inline field-level error messages naming the allowed types or category limit (`415`/`422`/`413`) while preserving all other form fields.
   - Surface `429 file_rate_limited` cleanly with retry guidance (`Retry-After`) without losing unfinished form input.
3. **Degraded-Evidence & Missing-Blob UX:**
   - When R2/`epm-blob-proxy` is unavailable (`503 file_provider_unavailable`), keep all business screens usable and display an explicit inline **"Evidence temporarily unavailable"** status + retry button on affected attachments (never triggering the workspace gate, never rendering an empty attachment list).
   - After an operator-authorized restore where one or more blobs are marked `storage_state = 'missing'`, display a persistent, accessible warning banner in Settings and on the affected records identifying the missing evidence (never silent loss).
4. **In-Memory Preview Cache & Video/Audio Playback:**
   - Verify HTTP downloads carry `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.
   - Verify in-memory SPA image/thumbnail `BlobURL` cache reuses previews within a tab session and revokes/clears completely on logout or workspace switch.
   - Verify `Range`-backed audio/video playback works through the app-proxied endpoint.
5. **Admin Internal Diagnostics:**
   - Update Admin operator detail/list internal projections to display internal SQLite disk usage + internal R2 deduplicated blob bytes/object count and `100 GB` / `500 GB` fair-use alert badges (internal ops visibility only; no user-facing quota enforcement).

---

## 5. Implementation Slices (Planned Order — Not Started)

1. **`STORAGE-001.1` — Host Blob Proxy & Config:** `epm-blob-proxy.service` (`SO_PEERCRED`, `LoadCredential`, split-token no-delete R2 client, Cloud KMS wrap/unwrap, config-file rate limits & metrics emitter) + local-test mock proxy.
2. **`STORAGE-001.2` — Container CSE Store, Upload Verifier & Schema:** `R2ProxyContentStore` (chunked `AES-256-GCM` + HKDF), magic-byte + OOXML allowlist verifier + category limits, `file_content_locations` `'r2'` schema & `workspace_audit` updates, keeping `FilesystemContentStore` unchanged for local/demo mode.
3. **`STORAGE-001.3` — Reference-Only Backups, Restore Reconciliation & Portable Export:** Update hosted backup capture to record `blob_refs` without duplicating blobs; update restore to `HEAD`-reconcile R2 blobs and flag missing evidence explicitly; update portable export to materialize R2 blobs into self-contained archives.
4. **`STORAGE-001.4` — GC, True Erasure & Storage-Quota Retirement:** Implement `epm-evidence-gc` (7-day orphan sweep with 3-way check) and verified true-erasure workflow; remove user-facing `50 MB / 200 MB / 1 GB` logical storage quotas, switch `ext4 prjquota` to internal SQLite-only safety ceiling, and wire 100 GB / 500 GB internal alerts.
5. **`STORAGE-001.5` — Operator/Admin UI, Disclosure & Live Qualification:** Settings disclosure/fair-use update, quota-bar removal, degraded/missing-blob UX, in-memory SPA preview cache, Admin internal R2 metrics, and end-to-end Playwright + live GCP/R2 qualification.

---

## 6. Required Validation Test Matrix

| Area | Required Executable Proof |
| --- | --- |
| **Happy paths** | Local/demo filesystem upload/download/dedup unchanged; hosted upload of every allowed category (image, PDF, OOXML `.docx`/`.xlsx`, `.eml`, audio, 100 MB video) encrypts chunked `AES-256-GCM` in container, stores ciphertext in `epm-evidence` via `epm-blob-proxy`, deduplicates identical SHA-256 within workspace, streams decrypted download with `Range` + `Cache-Control: no-store` + `nosniff`; AI-attributed upload flows through identical `file_command_operations` path. |
| **Invalid combinations** | Cross-operator `SO_PEERCRED` prefix access denied (`BlobProxyDenied`); raw `.zip`/`.tar`/`.7z`/`.svg`/`.html`/`.exe` rejected (`415`/`422`); spoofed MIME (e.g., `.zip` renamed `.jpg` or `.pdf`) rejected by magic bytes; OOXML zip-bomb rejected; oversized upload per category (>50 MB img/doc/audio, >25 MB email, >100 MB video) rejected (`413`) before R2 write; unlinked upload without valid owning record rejected by `FileLinkPolicyRegistry`; `DeleteObject` rejected by hot-path proxy token; rate-limit breach returns `429` + `Retry-After`; tampered ciphertext or swapped `operator_id`/`content_sha256` AAD fails GCM authentication (`file_integrity_failed`). |
| **Idempotency & retry** | Same `idempotency_key` + identical payload replays original `file_command_operations` receipt without duplicating R2 upload or SQLite rows; same key + altered payload fails closed (`409`); retry after transient R2 `503` succeeds cleanly; concurrent uploads of identical bytes within one workspace converge cleanly without corrupting or deleting shared blob. |
| **Transaction rollback** | SQLite write failure after R2 `put_blob` leaves zero committed SQLite metadata, never deletes an already-referenced deduplicated blob, preserves unfinished `OPS-001` draft with file reselection prompt, and leaves uncommitted new blob for 7-day-grace orphan sweep; failed upload before R2 commit cleans up local temp scratch files. |
| **Persistence & schema validation** | `file_content_locations` CHECK constraints accept only `'local'` (with `local_relative_path`) or `'r2'` (with `r2_object_key` + envelope metadata) and reject `'s3'` or mixed/null locators; `python -m app.workspace_audit` validates both local-mode and hosted-R2 SQLite snapshots (explicitly reporting offline R2 blob checks as skipped on standalone DB-only runs); Admin cannot unwrap workspace KEK offline. |
| **Backup, restore & true erasure** | Nightly hosted backup archive excludes R2 blob bytes and records `blob_refs`; restore reconciles all `blob_refs` via `HEAD`, completes business restore when a blob is missing, marks affected row `storage_state = 'missing'`, writes audit event, and displays UI warning; portable `export` materializes and verifies R2 blobs into a self-contained local-restorable archive; unsubscribe/cancel deletes zero blobs; 7-day orphan sweep never deletes blobs referenced by live DB OR any retained backup point; explicit operator erasure deletes all R2 evidence + backups, destroys wrapped DEK, verifies 0 remaining objects, and records tamper-evident receipt. |
| **Query-budget & N+1 constraints** | Attachment list reads remain bounded single-query joins (zero per-file R2 `HEAD` calls on list views); restore-time `HEAD` reconciliation batches distinct `content_sha256` digests (never per-link N+1); chunked streaming keeps peak container & proxy RAM `<= 8 MiB` per active 100 MB video transfer; `epm-blob-proxy` KMS unwrap hits memory cache (zero KMS RPCs on steady-state transfers). |
