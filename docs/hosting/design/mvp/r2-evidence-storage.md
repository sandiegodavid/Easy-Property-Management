# Hosted R2 Evidence Storage & Storage-Quota Retirement (`STORAGE-001`)

[Hosted MVP design index](../HOSTED_MVP_DESIGN.md) · [Delivery plan](delivery-plan.md) · [Feature backlog](../../../FEATURE_BACKLOG.md) · [Files module](../../../modules/files.md) · [Live Architecture](../../ARCHITECTURE.md)

**Status:** Proposed design for review (revised 2026-12-21 after design review) — **Design only**: no code, schema changes, or data migration are authorized or implemented by this document.

---

## 1. Context, Goals, and Non-Negotiable Constraints

Today, hosted Operator workspaces store both SQLite business data and managed evidence blobs (`files/managed/<sha256>`) on local host disk inside per-operator `ext4 prjquota` trees (`50 MB` logical storage cap on Free Pilot 0, with planned `200 MB` / `1 GB` paid tiers in `H08`). That couples photo, document, email, audio, and video growth directly to scarce GCE host disk and ties pricing to storage tiers that do not match the planned unit-count-based commercial model.

This design (`STORAGE-001`) specifies:
1. Moving hosted operator photo, attachment, and evidence blobs off container disk to **Cloudflare R2** while keeping **local/demo filesystem mode (`files/managed/<sha256>`) first-class permanently** behind the existing `FileContentStore` port.
2. Retiring user-facing logical storage quotas (`50 MB / 200 MB / 1 GB`) and Settings storage-quota bars in the same change via one consistent hosted policy contract (`quota_mode = "unmetered_fair_use"`, `usable_bytes = NULL`), replacing them with a versioned SQLite-only host disk safety cap, internal per-operator R2 usage/operation metrics with ops threshold alerts (`100 GB` / `500 GB`), and a fair-use clause — leaving `access_meta` clean for future unit-count-based tiers.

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
Cloudflare Tunnel + Caddy Gateway (upload-route budget: 100 MB + 256 KiB; SMALL_BODY elsewhere)
   ▼
Isolated Operator Container (dedicated host UID/GID, private bridge, zero cloud creds)
   ├── FILE-001 API + Upload Verifier (MIME allowlist, magic bytes, OOXML check, category caps)
   ├── Pre-I/O Idempotency Lookup (file_command_operations) + In-TX Recheck
   ├── Content-Addressed Deduplication (verified) + FileLinkPolicyRegistry
   ├── Container-Side Chunked AES-256-GCM CSE (epm-evidence-cse-v1, workspace KEK + HKDF)
   ├── Business SQLite (local disk; references R2 blobs by content_sha256)
   └── Local/Demo Mode: FilesystemContentStore (files/managed/<sha256>, permanent)
         │  (Hosted Mode only) AF_UNIX + SO_PEERCRED UID
         ▼
Host: epm-blob-proxy.service (dedicated system UID, zero parent R2 secret)
   ├── Resolves kernel SO_PEERCRED UID -> (deployment_id, operator_id) via RO inventory.sqlite
   ├── Coordinates shared per-(operator_id, content_sha256) reservation leases with GC
   ├── Enforces config-driven per-operator rate limits & concurrency caps
   ├── Wraps/unwraps per-workspace evidence KEK via GCP Cloud KMS (zero plaintext blobs)
   ├── Reads: short-lived R2 temp creds from epm-r2-cred-issuer (GetObject, HeadObject ONLY)
   └── Writes: short-lived token to Cloudflare Create-Only Evidence Worker (enforces If-None-Match: *)
         │
         ├──► Cloudflare Create-Only Worker ──► R2 `epm-evidence` (create-only PutObject / CompleteMultipartUpload)
         └──► Direct R2 S3 API (read-only)  ──► R2 `epm-evidence` (GetObject / HeadObject)
                                                Key: deployments/<deployment_id>/operators/<operator_id>/blobs/<sha256>

Host: epm-r2-cred-issuer.service (isolated UID, sole holder of parent R2 token via LoadCredential)
   ├── Issues 15-min action-scoped R2 temp creds + Worker write tokens via SO_PEERCRED UID
   ├── Proxy creds: GetObject + HeadObject ONLY (zero PutObject, zero DeleteObject, zero List)
   └── GC/Erasure creds: ListObjectsV2 + HeadObject + DeleteObject + DeleteObjects ONLY (zero Put/Get)

Host-Only Privileged Jobs (epm-evidence-gc & retirement/erasure runner, never container-reachable):
   ├── 7-day-grace orphan sweep (fenced per digest; checks live DB + signed recovery ref inventory + prior-N)
   └── True physical + cryptographic erasure across exact deployment-scoped evidence + backup prefixes
```

---

## 3. Design Decisions & Alternatives Considered

### Decision 1 — Bucket Topology & Deployment-Scoped Namespace

**Decision:** Use one dedicated **shared R2 evidence bucket (`epm-evidence`)**, separate from `epm-backups`, with strict **deployment- and operator-scoped prefixes** matching the existing `host_agent` namespace convention (`host_agent/application/assignment_contracts.py:40` and `host_agent/infrastructure/backup_proxy.py:195`):

- **Evidence bucket (`epm-evidence`):** `deployments/<deployment_id>/operators/<operator_id>/blobs/<content_sha256>`
- **Backup bucket (`epm-backups`):** `deployments/<deployment_id>/operators/<operator_id>/...` (existing `H05` namespace, preserved unchanged)

- **Why deployment-scoped prefixes are mandatory:** Multiple deployments (e.g., staging/candidate and production) can share an R2 account or bucket topology; scoping every prefix by `deployment_id` prevents cross-deployment collisions and guarantees erasure in one deployment can never touch a neighboring deployment.
- **Token granularity & blast radius:**
  - Operator containers hold zero R2 credentials; `epm-blob-proxy` derives `deployments/<deployment_id>/operators/<operator_id>/blobs/` solely from `host_identity.deployment_id` and `operator_principals` via kernel `SO_PEERCRED` UID.
  - `epm-blob-proxy` receives only **read-only** short-lived R2 credentials (`GetObject`, `HeadObject`) and a short-lived **create-only** write token for the Cloudflare Evidence Gateway Worker (Decision 2 & Decision 5). It can neither delete nor overwrite existing objects, nor list buckets, nor access `epm-backups`.
  - Even if read-only credentials leaked, an attacker receives only **ciphertext** encrypted with per-workspace KMS-wrapped keys (Decision 3).

**Alternatives considered and rejected:**
1. **One R2 bucket per operator (`epm-ev-<operator_id>`):**
   - *Cost at 100 operators:* Cloudflare R2 does not charge per bucket ($0 direct cost difference vs shared bucket; default limit is 1,000 buckets/account).
   - *Why rejected:* Requires an **account-level Cloudflare bucket-admin API token** in the provisioning plane (far higher blast radius if compromised — can create/delete any bucket in the account), adds bucket creation/configuration/deletion failure states to `H07` provisioning and retirement, complicates uniform lifecycle/monitoring configuration, and hits Cloudflare R2's 1,000-bucket default ceiling if growth exceeds 1,000 operators.
2. **Unscoped `operators/<operator_id>/` prefix (omitting `deployment_id`):**
   - *Why rejected:* Mismatches the existing `deployments/<deployment_id>/operators/<operator_id>/` backup namespace, risking false-empty erasure checks or cross-deployment collisions.
3. **Reusing `epm-backups` for live evidence blobs:**
   - *Why rejected:* Couples live hot-path traffic/tokens with off-host disaster-recovery storage and widens blast radius if either credential is rotated or exposed.

---

### Decision 2 — Credential Issuance, Proxy Isolation & Create-Only Write Enforcement

#### 2.1 Trusted Host Credential Issuer (`epm-r2-cred-issuer.service`)

Ordinary Cloudflare R2 API tokens only offer broad presets (`Object Read & Write` includes `PutObject`, `DeleteObject`, `DeleteObjects`, and `ListObjects`), and handing a parent R2 token to `epm-blob-proxy` or `epm-evidence-gc` would allow a compromised consumer to mint broader credentials.

**Decision:** Keep the parent bucket-scoped R2 API token **strictly outside both `epm-blob-proxy` and `epm-evidence-gc`** inside a minimal, dedicated host service **`epm-r2-cred-issuer.service`** (isolated system UID, systemd `LoadCredential`, zero network exposure outside local `AF_UNIX` socket).

- **Caller authentication:** `epm-r2-cred-issuer` authenticates local callers strictly by kernel `SO_PEERCRED` UID against an explicit allowlist of pinned host system UIDs (`epm-blob-proxy`, `epm-evidence-gc`, and the privileged erasure runner). Operator container UIDs are unconditionally denied.
- **Credential minting via Cloudflare R2 Temporary Credentials (local signing with explicit `actions` array):**
  - Per Cloudflare R2's temporary-credentials local signing specification (`developers.cloudflare.com/r2/api/s3/temporary-credentials/`), `epm-r2-cred-issuer` signs short-lived credentials (**15-minute TTL**, renewed proactively at **50% TTL = 7.5 minutes**, **fail-closed on expiry or issuer unavailability** — consumers never cache past expiry and never fall back to a long-lived secret):
    1. **`epm-blob-proxy` R2 read credential:** Bucket `epm-evidence`, prefix `deployments/<deployment_id>/operators/`, explicit `actions`: `["GetObject", "HeadObject"]` ONLY (zero `PutObject`, zero `DeleteObject`, zero `ListObjectsV1`/`ListObjectsV2`).
    2. **`epm-blob-proxy` create-only write token:** Short-lived HMAC/Ed25519 bearer token (15-min TTL, bound to `deployment_id` and `scope="evidence_create_only"`) accepted only by the **Cloudflare Create-Only Evidence Worker** (Section 2.2 below).
    3. **`epm-evidence-gc` credential:** Bucket `epm-evidence`, prefix `deployments/<deployment_id>/operators/`, explicit `actions`: `["ListObjectsV2", "HeadObject", "DeleteObject", "DeleteObjects"]` ONLY (zero `PutObject`, zero `GetObject`, zero multipart upload actions).
    4. **Privileged erasure runner credentials (per erasure request):** Short-lived credentials scoped specifically to the resolved `deployments/<deployment_id>/operators/<operator_id>/` prefix on `epm-evidence` and `epm-backups`, with `actions`: `["ListObjectsV2", "HeadObject", "DeleteObject", "DeleteObjects"]` ONLY.
- **Rotation & revocation:** Rotating the parent R2 token or Worker signing key updates only `epm-r2-cred-issuer`'s systemd `LoadCredential` (zero per-container or per-consumer secret rollout). All outstanding short-lived tokens expire within 15 minutes (or immediately if the parent token is revoked in Cloudflare).

#### 2.2 Independently Enforced Create-Only Write Path (Preventing Unconditional Overwrites)

With reference-only nightly backups, every retained backup point depends on committed R2 evidence blobs remaining intact. Even if `epm-blob-proxy` lacks `DeleteObject`, granting it direct `PutObject` on `epm-evidence` would still allow a compromised proxy to issue an **unconditional `PutObject`** (omitting `If-None-Match: *`) and silently overwrite an existing committed blob with garbage, breaking every backup point simultaneously.

**Decision:** Enforce create-only semantics **independently of `epm-blob-proxy`** via a minimal **Cloudflare Create-Only Evidence Worker** fronting writes to `epm-evidence`:
- The Worker authenticates `epm-blob-proxy` using the short-lived `epm-r2-cred-issuer` write token, validates the key matches `deployments/<deployment_id>/operators/<operator_id>/blobs/<64-hex-sha256>`, and exposes **only create-only upload routes** (zero `DELETE`, zero `LIST`, zero overwrite):
  - **Single-shot upload (`<= 50 MiB`):** Calls R2 with unconditional `If-None-Match: *` (`onlyIf: { etagDoesNotMatch: "*" }`). If the key already exists, R2 atomically rejects with **`412 Precondition Failed`**.
  - **Multipart upload (`> 50 MiB`, e.g., 100 MB video in 10 MiB uniform parts — well within Cloudflare Worker per-request body limits):** Exposes `create`, `uploadPart`, `abort`, and `complete`. On `complete`, the Worker signs and issues R2 S3 `CompleteMultipartUpload` with **`If-None-Match: *`** unconditionally enforced (R2 evaluates `If-None-Match: *` atomically at completion, returning `412 Precondition Failed` and automatically aborting/discarding the loser's parts if the key already exists).
- **Resulting blast radius of a compromised Operator container or compromised `epm-blob-proxy`:**
  - A compromised **Operator container** holds zero cloud credentials and zero direct R2 egress; it can only invoke `epm-blob-proxy` over `AF_UNIX` (`SO_PEERCRED`) within its own `(deployment_id, operator_id)` prefix under proxy rate limits.
  - Even a compromised **`epm-blob-proxy`** holds only `GetObject`/`HeadObject` on `epm-evidence` plus a create-only Worker token: it **cannot delete** any blob, **cannot overwrite** any existing committed blob, **cannot list** operators, and **cannot access `epm-backups`**.

**Alternatives considered and rejected:**
1. **Direct S3 `PutObject` from `epm-blob-proxy` relying on client-supplied `If-None-Match: *`:**
   - *Why rejected:* Conditional headers are client-voluntary; a compromised proxy or client bug omitting `If-None-Match: *` could overwrite the only recoverable copy of a committed blob.
2. **Duplicating every blob into a separate backup-sealed R2 bucket:**
   - *Why rejected:* Violates the requirement not to duplicate every blob across backups and doubles R2 storage cost.
3. **Temporary prefix-scoped credentials or long-lived R2 tokens mounted inside containers:**
   - *Why rejected:* Violates the zero-credentials-in-container invariant, requires opening container outbound internet egress to R2, and bypasses centralized host rate limiting and reservation fencing.

---

### Decision 3 — Encryption Model, Durable Format, Key Custody & Pilot 0 Disclosure

**Decision:** **Per-workspace client-side encryption (CSE) executed inside the Operator container**, using a per-workspace 256-bit `evidence_kek` wrapped by GCP Cloud KMS (`operator-workspace-kek`), **HKDF-SHA256** per-publication key derivation, and chunked **`AES-256-GCM`** streams.

- **Where encryption executes:** Inside the **Operator container** (mirroring `hosted_recovery` backup crypto). Plaintext evidence never leaves the operator's UID-isolated container process; `epm-blob-proxy` and the Create-Only Worker remain **zero-plaintext ciphertext pipes**, and crypto CPU/RAM are bounded by the operator container's cgroup.
- **Key custody & no-Admin-offline-decrypt invariant:**
  - Only the Operator container's UID (or operator-authorized restore) can ask `epm-blob-proxy` to unwrap its workspace's KMS-wrapped `evidence_kek` via Cloud KMS. **Admin never holds the workspace KEK, has no unwrap RPC, and cannot decrypt operator files offline.**
  - As with `H05` backups, a fully compromised root host/GCP IAM administrator with Cloud KMS access could unwrap keys; therefore the platform uses **platform-managed encryption keys (not zero-knowledge)**.
- **Hot-path latency & compute cost:**
  - **Cloud KMS:** ~15–40 ms only on workspace KEK cache miss (at container warm-up or 30-minute TTL refresh). Steady-state uploads/downloads incur **0 ms KMS latency**; HKDF derivation takes `< 0.05 ms`.
  - **AES-256-GCM (AES-NI on GCP x86-64, ~1–3 GB/s per core):** ~2–5 ms CPU for a 5 MB photo, ~20–40 ms for 50 MB doc/audio, ~40–80 ms for 100 MB video (< 5% of network transfer time), with peak streaming RAM `<= 4 MiB` per active transfer.

#### 3.1 Durable Blob Encryption Format (`epm-evidence-cse-v1`)

To guarantee that independent readers, HTTP `Range` requests, concurrent conditional-write losers, and fresh-container restores can deterministically locate, authenticate, and decrypt every blob using only the retained recovery point and authorized KMS service, the ciphertext format is strictly specified before implementation:

1. **Durable workspace KEK creation before first publication:**
   - Before any R2 blob may be published for a workspace (during provisioning or R2 enablement), the operator runtime generates a 256-bit CSPRNG `evidence_kek`, wraps it via Cloud KMS (`operator-workspace-kek`), and **durably commits** a row in `recovery.sqlite` → `evidence_keys` (`kek_id` UUID, `kms_key_ref`, `kms_key_version_uri`, `wrapped_kek_ciphertext`, `created_at`, `state IN ('active', 'retired')`) **before** any upload proceeds.
   - All `evidence_keys` rows (active and retired) are embedded inside every hosted backup manifest header so a fresh container restore can unwrap any historical `kek_id` via Cloud KMS without external state. Key rotation adds a new `active` `kek_id` row without deleting prior wrapped KEKs (until true erasure).
2. **Self-describing fixed-header binary envelope (`144-byte` header + fixed-stride authenticated chunks):**
   - **Header (`144 bytes`, big-endian):**
     - `magic` (`8 B`): `b"EPMEV01\x00"`
     - `format_version` (`2 B`, `uint16`): `1`
     - `chunk_plaintext_bytes` (`4 B`, `uint32`): `1_048_576` (1 MiB)
     - `total_plaintext_bytes` (`8 B`, `uint64`): exact plaintext byte length
     - `total_chunks` (`4 B`, `uint32`): `max(1, ceil(total_plaintext_bytes / chunk_plaintext_bytes))` (0-byte files emit 1 empty authenticated chunk)
     - `kek_id` (`16 B`): raw UUID bytes selecting the wrapped workspace KEK row
     - `envelope_salt` (`32 B`): fresh CSPRNG per-publication salt (guarantees unique derived keys and nonces across retries and concurrent uploads)
     - `content_sha256` (`32 B`): raw SHA-256 of the plaintext
     - `reserved` (`6 B`): zeroed (`0x00 * 6`; non-zero rejected fail-closed)
     - `header_mac` (`32 B`): `HMAC-SHA256(header_mac_key, header_bytes[0:112] || context_binding)` where `context_binding = deployment_id || operator_id || workspace_id` and `header_mac_key = HKDF-SHA256(ikm=workspace_kek, salt=envelope_salt, info=b"epm-ev-v1:hdr" || context_binding || content_sha256)`.
   - **Chunks (`i = 0 .. total_chunks - 1`):**
     - Per-envelope DEK: `blob_key = HKDF-SHA256(ikm=workspace_kek, salt=envelope_salt, info=b"epm-ev-v1:dek" || context_binding || content_sha256)` (`32 B`).
     - Deterministic per-chunk 96-bit nonce (strictly unique because `blob_key` is unique per `envelope_salt` and `i` is unique per chunk): `nonce_i = HKDF-SHA256(ikm=blob_key, salt=b"", info=b"epm-ev-v1:nonce" || uint32_be(i))[:12]`.
     - Per-chunk AAD: `b"epm-ev-v1:chunk" || uint16_be(format_version) || kek_id || context_binding || content_sha256 || uint64_be(total_plaintext_bytes) || uint32_be(total_chunks) || uint32_be(i) || uint8(1 if i == total_chunks - 1 else 0)`.
     - Wire chunk `i`: `AES-256-GCM(blob_key, nonce_i, plaintext_i, aad_i)` → `len(plaintext_i) + 16` bytes (ciphertext + 16-byte GCM tag).
     - Exact expected total object size: `144 + total_plaintext_bytes + 16 * total_chunks`.
3. **`O(1)` authenticated `Range` decryption:**
   - Reader fetches the `144-byte` header via `get_blob(sha256, range=(0, 143))`, looks up `kek_id` in `evidence_keys`, verifies `header_mac`, asserts `header.content_sha256 == expected_sha256` and `header.total_plaintext_bytes == expected_size_bytes`.
   - For plaintext byte range `[start, end]`, reader computes `start_chunk = start // P`, `end_chunk = end // P` (`P = chunk_plaintext_bytes`), fetches ciphertext bytes `[144 + start_chunk * (P + 16), min(object_size - 1, 144 + (end_chunk + 1) * (P + 16) - 1)]`, decrypts and authenticates every touched chunk (checking `aad_i` including `total_plaintext_bytes`, `total_chunks`, `i`, and `is_final_chunk`), and slices `[start % P : ...]` to the HTTP stream.
4. **Concurrent conditional-write loser recovery (`412 Precondition Failed`):**
   - If two concurrent uploads of the same `content_sha256` race, each uses its own random `envelope_salt`. Exactly one wins the create-only write.
   - The loser receives `412 Precondition Failed`, discards its local `envelope_salt`, **reads the winning R2 object**, unwraps the winner's `kek_id` from the winning header, authenticates the header and **every chunk** of the winning ciphertext, verifies the decrypted plaintext SHA-256 and `total_plaintext_bytes` match the loser's uploaded file, and only then commits its `file_records` + `file_content_locations` row! If the existing object fails cryptographic verification, the loser fails closed (`file_integrity_failed`) and never silently commits a broken pointer.

**Alternatives considered and rejected:**
1. **R2 server-side encryption at rest only (Cloudflare-managed AES-256):**
   - *Why rejected:* R2 stores plaintext under Cloudflare-managed keys, weakening cross-tenant cryptographic separation if a read credential leaks, and prevents claiming uniform platform-managed encryption keys across backups and live files.
2. **Per-blob KMS-wrapped DEK:**
   - *Why rejected:* Adds a Cloud KMS RPC (`15–40 ms` + KMS cost) on every uncached upload/download without meaningful security gain over a KMS-wrapped workspace KEK + per-publication `envelope_salt` HKDF derivation.
3. **Executing CSE inside `epm-blob-proxy` on the host:**
   - *Why rejected:* Exposes every operator's plaintext inside a single shared host daemon and places crypto CPU/RAM on the host proxy rather than per-operator cgroups.

#### 3.2 Pilot 0 Disclosure — Exact Word-by-Word Audit

- **Previous Pilot 0 disclosure:**
  > *"Free, invitation-only, best-effort, 24-hour nightly backup objective, platform-managed encryption keys (not zero-knowledge), no SLA."*
- **Permitted wording by encryption option:**
  - *R2 at-rest only (rejected):* Could **not** claim uniform platform-managed encryption keys across backups and live files; would have to disclose separate Cloudflare-managed encryption at rest for live files.
  - *Per-workspace CSE with KMS-wrapped KEK (selected):* Preserves **every existing claim verbatim** while accurately describing R2 evidence storage and fair use.
- **Approved updated Pilot 0 disclosure (word for word):**
  > *"Free, invitation-only, best-effort service with a 24-hour nightly database backup objective, durable encrypted cloud object storage for uploaded evidence, platform-managed encryption keys (not zero-knowledge), fair-use limits for property-management records only, and no SLA."*
- **Fair-use clause (terms & Settings notice):**
  > *"Attachment storage is provided for bona fide property-management records (leases, inspections, receipts, maintenance evidence, and related communications) linked to your portfolio. Using Stedana as general cloud storage, archival bulk media hosting, or non-property-record file storage is not permitted and may result in rate limiting or account review."*

---

### Decision 4 — Backup, Cutover Gate, Restore Verification & Portable Export

#### 4.1 Complete-R2 Activation Gate (Preventing Silent Local-File Omission)

Enabling reference-only backups on a hosted workspace that still contains local managed files (`storage_provider = 'local'`) would omit those local bytes from new backups without any R2 object to recover them.

**Decision:**
- Reference-only hosted backups (`epm-hosted-recovery-v2-r2-refs`) may be enabled **only** on:
  1. Freshly provisioned workspaces initialized with R2 evidence storage from Day 0; or
  2. Existing workspaces that have completed a separately approved, verified local-to-R2 migration cutover.
- **Fail-closed preflight on every reference-only capture:** Before writing a reference-only backup point, the backup runner checks the consistent SQLite snapshot and `files/managed/`:
  - If `SELECT count(*) FROM file_content_locations WHERE storage_provider != 'r2'` is non-zero **or** any retained file exists under `files/managed/`, the reference-only runner **refuses to run** (leaving the last usable backup intact and alerting ops). Existing workspaces remain on full-file `H05` backups until verified cutover completes.

#### 4.2 Reference-Only Nightly Hosted Backups & Signed Reference Inventory

- Nightly hosted backup points capture a consistent SQLite snapshot (`property-management.sqlite`), `workspace.json`, all wrapped `evidence_keys` rows, and a canonical sorted list of referenced blob digests (`blob_refs`: `[(content_sha256, size_bytes)]`). Backup archives **do not duplicate R2 evidence blob bytes**.
- **24-hour backup objective semantics:**
  - **SQLite business database:** Protected by the **24-hour nightly backup objective**.
  - **Uploaded evidence blobs:** Durable in R2 immediately upon upload commit (before SQLite metadata commits `available`), encrypted client-side, protected by the create-only Worker against hot-path overwrite/deletion, and pinned against GC by the signed reference inventory below.
- **Authenticated Recovery Reference Inventory (for fail-closed GC):**
  - The authorized backup/restore engine maintains a signed, plaintext-free host-local inventory per operator (persisted in `recovery.sqlite` and exported as a signed JSON snapshot `evidence-refs.json` in `control/`, signed with the host recovery Ed25519 key and bound to `(deployment_id, operator_id, workspace_id, inventory_generation, published_at)`).
  - Updated atomically on **every** recovery lifecycle event:
    1. Backup capture start (`pending_capture_refs` recorded *before* snapshot upload);
    2. Backup capture commit (`retained_point_refs[point_id]` added, `pending_capture_refs` cleared);
    3. Backup retention expiry (`retained_point_refs[expired_point_id]` removed only *after* backup point deletion);
    4. Restore start (`in_flight_restore_refs` recorded before staging);
    5. Restore completion (`prior_incarnation_refs[prior_N]` recorded from the displaced DB and retained until `prior-N` is explicitly purged after Day 7).
  - `epm-evidence-gc` consumes this signed inventory without ever needing access to `epm-backups` or workspace decryption keys.

#### 4.3 Operator-Authorized Restore & Distinction Between Existence, Verification Pending, Corruption, and Outage

`HEAD` alone cannot prove cryptographic integrity (it succeeds on same-length damaged ciphertext or ciphertext encrypted under a different key), and transient R2 errors (`403`, `429`, `5xx`, timeouts) must never trigger mass `storage_state = 'missing'` updates.

**Decision:**
- Restore continues to require Operator authentication + strong step-up (preserving `H05 D1/D10`, zero Admin bypass) and **preflights disk headroom before displacing live data** (Decision 6).
- After staging and validating the restored SQLite DB and unwrapping `evidence_keys`, the restore engine separates **four explicit states**:
  1. **Confirmed absence (`404 NoSuchKey`):** Transitions affected `file_content_locations` rows to `storage_state = 'missing'` with a correlated audit event (`restore_missing_evidence`).
  2. **Verification pending (`integrity_check_state = 'pending'`):** Restore **completes** for all SQLite business records without blocking on full multi-GB download; all restored R2 files whose existence check succeeded (or was deferred by outage) are marked **`verification_pending`** (not falsely claimed verified by `HEAD`), and a resumable background/explicit **authenticated verification pass** streams, decrypts (checking header MAC + every GCM chunk + AAD), and SHA-256-hashes each distinct `content_sha256` to promote rows to `verified` (`verified_at` updated). On-demand download of a `verification_pending` file also verifies and promotes it immediately on success.
  3. **Authenticated corruption (`storage_state = 'quarantined'`):** If header MAC, any GCM tag/AAD, or decrypted plaintext SHA-256/length fails, the affected rows transition to `storage_state = 'quarantined'` with a correlated audit event and persistent UI warning.
  4. **Temporary unavailability (`403`, `429`, `503`, timeout):** Leaves `storage_state` **unchanged** (never mass-marks files `missing`), keeps `integrity_check_state = 'pending'`, surfaces a transient retryable status banner, and resumes verification once R2 recovers.
- **Business continuity:** Restore always finishes for intact SQLite business records (never aborting the entire restore over one missing/corrupt attachment), while surfacing a prominent persistent banner in Settings and on affected records listing any `missing`, `quarantined`, or `verification_pending` evidence (**never silent evidence loss**).

#### 4.4 Detached Portable Operator Exports (`export`)

Portable exports must produce a self-contained, locally restorable archive with **zero R2/KMS dependencies** while leaving the live hosted database untouched:
1. Acquire the operator scratch maintenance lock and verify reserved export staging headroom in `scratch`.
2. Create a **detached consistent SQLite snapshot** (`sqlite3.backup`) in `scratch` (never modifying live `property-management.sqlite`).
3. Query `file_records r JOIN file_content_locations l ON l.file_id = r.id` in the detached snapshot for every retained file (`file_id`, `storage_provider`, `storage_state`, `r2_object_key`, `content_sha256`, `size_bytes`).
4. **Fail closed (abort export)** if any retained file has `storage_state != 'available'`, or if any R2 object is missing, fails `epm-evidence-cse-v1` authenticated decryption, fails plaintext SHA-256/`size_bytes` verification, or `epm-blob-proxy`/KMS is unreachable.
5. For each distinct `content_sha256`, stream-decrypt via `epm-blob-proxy` + workspace KEK, verify plaintext SHA-256 + `size_bytes`, and write once to `<export_staging>/files/managed/<content_sha256>` (`0600`).
6. Inside the **detached export SQLite snapshot only**, rewrite every `'r2'` row in `file_content_locations` to local format:
   `storage_provider = 'local'`, `local_relative_path = 'managed/<content_sha256>'`, `r2_object_key = NULL`, `encryption_format = NULL`, `kek_id = NULL`, `storage_state = 'available'`, `verified_at = <export_verified_at>`.
7. Validate the detached export directory against local `validate_file_structure` + `validate_file_data` + `WorkspaceArchiveService` before writing the passphrase-encrypted portable archive.

---

### Decision 5 — Deletion, Fenced Garbage Collection & Verified True Erasure

- **Active workspace (no physical delete):** Preserves `FILE-001` semantics (only owning `file_links` can be archived, revision `1 → 2`; blobs remain immutable).
- **Unsubscribing, cancellation, or downgrade:** **Never deletes files or blobs.** Subscription cancellation, access disablement, and workspace retirement/erasure remain strictly separate operations.
- **Fenced 7-day-grace uncommitted orphan sweep (`epm-evidence-gc`):**
  - Uses short-lived GC credentials (`ListObjectsV2`, `HeadObject`, `DeleteObject`, `DeleteObjects` ONLY) from `epm-r2-cred-issuer`.
  - **Race-free coordination with publishers (eliminates >7-day orphan reuse-vs-delete TOCTOU):**
    - `epm-blob-proxy` and `epm-evidence-gc` share a host-local **per-`(deployment_id, operator_id, content_sha256)` reservation lock table** (e.g., locked SQLite/flock coordination directory owned by host services).
    - Every publisher (`epm-blob-proxy` `put_blob` or verified reuse check) holds a short-lived **shared publication lease** on `(operator_id, content_sha256)` until the Operator container commits SQLite (or aborts/times out).
    - Before deleting any candidate orphan whose R2 `LastModified` age exceeds the configured grace period (default **7 days**), `epm-evidence-gc` **must**:
      1. Validate the operator's signed `evidence-refs.json` inventory (signature, `deployment_id`/`operator_id` match, freshness `<= max_inventory_age`, no unfinalized in-flight capture/restore). **If missing, unreadable, invalid, or stale: skip deletion for this operator completely and alert ops.**
      2. Acquire the **exclusive deletion fence** on `(deployment_id, operator_id, content_sha256)` (blocking or causing concurrent `epm-blob-proxy` publication/reuse on that digest to wait or retry cleanly).
      3. **Under the exclusive deletion fence**, recheck ALL three authoritative sources:
         - Absent from live SQLite `file_records` / `file_content_locations` (consistent read-only snapshot);
         - Absent from the freshly re-validated signed recovery reference inventory (`retained_point_refs ∪ pending_capture_refs ∪ in_flight_restore_refs ∪ prior_incarnation_refs`);
         - Absent from any on-disk `prior-N` SQLite snapshot if present under `workspace/`.
      4. **Hold the exclusive deletion fence through `DeleteObject` completion**, then release it. Any waiting retry then sees `404` and performs a fresh create-only upload.
- **True operator data-erasure / Day-7+ retirement cleanup:**
  - When an operator explicitly requests **data cleanup / erasure** (or completes explicit Day-7+ workspace retirement):
    1. **Resolve exact namespaces BEFORE modifying inventory or removing the assignment:** Read and persist `(deployment_id, operator_id, workspace_id, backup_prefix, evidence_prefix)` from `host-inventory` (`deployments/<deployment_id>/operators/<operator_id>/` for `epm-backups` and `deployments/<deployment_id>/operators/<operator_id>/blobs/` for `epm-evidence`). Refuse to proceed if any prefix is unresolved or fails strict deployment/operator validation.
    2. **Fence and drain:** Disable access, stop/fence the Operator container, remove its `epm-blob-proxy` / `epm-backup-proxy` principal binding, and drain all accepted writes, in-flight uploads, pending backup captures, and restores.
    3. **Request prefix-scoped erasure credentials** from `epm-r2-cred-issuer` for the exact resolved deployment-scoped prefixes on `epm-evidence` and `epm-backups`.
    4. **Delete all R2 objects** across full paginated listings under BOTH `deployments/<deployment_id>/operators/<operator_id>/blobs/` in `epm-evidence` AND `deployments/<deployment_id>/operators/<operator_id>/` in `epm-backups`.
    5. **Purge host storage:** Delete host `workspace` (including all `prior-N` incarnations), `control` (including `recovery.sqlite` / `evidence_keys` wrapped KEKs and `evidence-refs.json`), and `scratch` trees.
    6. **Post-delete verification:** Perform a fresh paginated `ListObjectsV2` on BOTH exact deployment-scoped prefixes (and verify local host trees are absent) and assert **0 remaining objects** before issuing any receipt.
    7. **Record tamper-evident erasure receipt:** Persist `cleanup_verified_at` / `erasure_verified_at` (with verified prefix names and `0` object counts, zero PII or file contents) in `host-inventory` and `admin_audit`.
- **Bucket Lock tradeoff (explicitly decided):**
  - **No hard Compliance-mode R2 Bucket Lock (WORM).** Compliance-mode locks prevent honoring immediate operator erasure requests. Instead, hot-path immutability is independently enforced by the **Create-Only Worker** + **read-only proxy R2 credentials** (`epm-r2-cred-issuer`), while deletion is restricted exclusively to the privileged fenced GC and erasure runners.

---

### Decision 6 — Replacement Hosted Policy Contract, Disk Headroom & Internal R2 Metrics

#### 6.1 Replacement Hosted Policy Contract (Retiring `50,000,000` Usable Bytes Cleanly)

Currently, `hosted_access/application/source_contracts.py:39` (`AdmittedFreePolicy.usable_bytes: Literal[50_000_000]`), `hosted_access/infrastructure/schema_store.py:31` (`DisabledAccessMetadata.usable_bytes: Literal[50_000_000]`), `hosted_access/infrastructure/source_lifecycle.py:46` (`FREE_V1_USABLE_BYTES = 50_000_000`), `admin.sqlite` (`storage_policies`, `operator_source_observations`), and `access.sqlite` (`access_meta`) require `usable_bytes = 50_000_000`. Hiding the UI meter without updating this contract leaves the 50 MB gate active, while merely dropping the field breaks schema validation.

**Decision:** Replace `AdmittedFreePolicy` across provisioning, `admin.sqlite`, `access.sqlite`, source admission, and recovery with one consistent **`AdmittedWorkspacePolicy`** contract:
- Introduce explicit **`quota_mode`**: `Literal["unmetered_fair_use", "unit_limited"]` (Pilot 0 / `STORAGE-001` uses `"unmetered_fair_use"`; `"unit_limited"` is reserved for future unit-count pricing tiers).
- Change `usable_bytes` to nullable `Positive | None = None` across `storage_policies`, `access_meta`, `operator_source_observations`, `AdmittedWorkspacePolicy`, `DisabledAccessMetadata`, and `ApplyPolicy`:
  - Enforce via strict SQLite `CHECK` constraints in `admin.sqlite` and `access.sqlite`:
    `(quota_mode = 'unmetered_fair_use' AND usable_bytes IS NULL)` (eliminates any zombie `50_000_000` value).
  - When `quota_mode == "unmetered_fair_use"`, `hosted_access` skips logical-byte quota blocking on uploads and DB writes, relying instead on the host `ext4 prjquota` + SQLite safety ceiling and per-operator R2 rate limits.
  - `operator_source_observations` continues reporting internal `sqlite_usage_bytes` (even when `usable_bytes IS NULL`), paired with host-relayed R2 `dedup_bytes` / `object_count` for Admin diagnostics.
  - Provisioning (`bootstrap_free_v1_policy` → `bootstrap_free_unmetered_policy`), container startup (`source_lifecycle.py`), and `verify_restore_binding` all validate against `quota_mode = "unmetered_fair_use"` and `usable_bytes = None`.

#### 6.2 Internal SQLite-Only `ext4 prjquota` Ceilings, Reservations & Recovery Headroom

To guarantee that a large active SQLite DB + its 7-day `prior-N` copy + WAL growth never exhaust `workspace`, and that concurrent 100 MB video uploads never starve backup/restore staging in `scratch`:

- **Single-copy upload streaming:** Eliminate redundant on-disk upload spooling (`bounded_body()` + Starlette `UploadFile` + router temp file) so an in-flight upload holds **at most 1× payload size on disk in `scratch`** (plus `<= 4 MiB` in-memory crypto chunk buffers).
- **Right-sized flat `ext4 prjquota` profile (`r2-sqlite-v1`) with explicit headroom reserves:**

  | `ext4 prjquota` tree | Before (Pilot 0 `H05.9`, 50 MB incl. blobs) | After `STORAGE-001` (`r2-sqlite-v1`, flat across all tiers) | Reserved Allocation & Invariant |
  | --- | --- | --- | --- |
  | **`workspace`** | 185 MiB (`193,986,560` B) · `6,400` inodes | **1,024 MiB (1 GiB)** (`1,073,741,824` B) · `2,048` inodes | Soft SQLite alert at `300 MiB`, hard app SQLite write cap at `384 MiB` active DB → guarantees `live (<= 384 MiB) + 7-day prior-N (<= 384 MiB) + WAL/incarnation headroom (256 MiB) <= 1,024 MiB`. Zero blob files. |
  | **`control`** | 17 MiB (`17,825,792` B) · `768` inodes | **64 MiB** (`67,108,864` B) · `768` inodes | `access.sqlite`, `recovery.sqlite` (incl. `evidence_keys` + signed `evidence-refs.json`), WAL, writer locks. |
  | **`scratch`** | 109 MiB (`114,294,784` B) · `3,328` inodes | **1,024 MiB (1 GiB)** (`1,073,741,824` B) · `1,024` inodes | Partitioned by in-process + host admission reservations: **`512 MiB` non-evictable reserve** exclusively for backup snapshots, restore staging, and portable export staging + **`512 MiB` upload staging pool** (max `4` concurrent uploads, max `2` concurrent 100 MB videos, reserved before accepting body bytes; excess fails fast with `429`/`503 Retry-After`). |
  | **Total / operator** | ~311 MiB · `10,496` inodes *(~3–4 GB on old 1 GB tier)* | **~2.06 GiB** · `3,840` inodes | Flat for all tiers regardless of R2 volume (`~206 GB` host disk for 100 operators). |

- **Operation serialization & restore preflight:**
  - Backup capture, restore, and portable export serialize on a per-operator maintenance lock so only one uses the `512 MiB` recovery scratch lane at a time; uploads remain strictly capped inside their separate `512 MiB` upload pool and pause during the atomic restore incarnation switch.
  - **Restore preflight:** Before displacing live data or unpacking a restore into `incarnation-N`, the restore engine checks actual free `workspace` and `scratch` quota bytes against `restored_db_size + current_live_db_size + wal_margin`. If insufficient headroom exists (e.g., an existing unpurged `prior-N` still occupies space), restore fails closed **before touching live data** and instructs cleanup of the expired `prior-N` (only after verifying an off-host recovery point exists).
- **Where each limit is stored & configurability:**
  - **`ext4 prjquota` byte/inode ceilings (versioned profiles, NOT an unguarded flat file):**
    1. **Defaults:** Immutable versioned row in `admin.sqlite` → `capacity_profiles` (`r2-sqlite-v1`); new defaults register `r2-sqlite-v2` so `capacity_commitments` never drifts.
    2. **Per-operator enforcement:** `host-inventory` (`inventory.sqlite`) → `resource_bindings` (`*_byte_ceiling`, `*_inode_ceiling`), enforced in the kernel and drift-checked by `epm-host-guardian`. Individual SQLite-heavy operators can be raised via an audited Host Agent `resource_bindings` update.
  - **R2 hot-path policies (reloadable host config file `/etc/epm/blob-proxy-policy.json`):**
    - Stores upload/download rate limits, concurrency cap, category max file sizes (`50 MB` / `25 MB` / `100 MB`), orphan grace window (`7 days`), and internal R2 alert thresholds (`100 GB` / `500 GB`), with optional per-operator overrides. Reloadable without code deploys or schema changes.

#### 6.3 Internal Per-Operator R2 Storage & Operation Metrics + Alerts

- `epm-blob-proxy` and a periodic host-side metrics job track per-operator: `dedup_bytes`, `object_count`, `class_a_ops`, `class_b_ops`, `upload_bytes_24h`, and `download_bytes_24h`, exported to GCP Cloud Monitoring / Admin internal diagnostics (never a user-facing billing meter).
- **Alert thresholds (config-file driven, defaults `100 GB` and `500 GB`):**
  - `>= 100 GB`: Soft ops warning (writes continue normally).
  - `>= 500 GB`: High-priority ops alert (manual fair-use review / operator outreach; never silently deletes data).
- **Settings & Admin reporting:**
  - **Operator Settings:** Displays plan status (`Free pilot`), approved Pilot 0 disclosure + fair-use notice, backup protection freshness, and restore/export controls — **no** `50 MB` storage quota bar.
  - **Admin portal:** Displays internal SQLite bytes + R2 deduplicated blob bytes/object count + alert badges.

---

### Decision 7 — Availability, Pre-I/O Idempotency, Upload Failure & AI Parity

- **Degraded-evidence state when R2 or `epm-blob-proxy` is unreachable:**
  - All SQLite business records remain **100% readable and writable**; attachment lists continue rendering from SQLite metadata.
  - Downloads/previews return **`503 Service Unavailable`** (`code: "file_provider_unavailable"`) with an inline **"Evidence temporarily unavailable — retry later"** notice (never triggering the workspace gate, never showing an empty list, and **never mutating `storage_state` to `missing`**).
- **Pre-I/O idempotency & retry order (`file_command_operations`):**
  1. Authenticate caller, enforce rate limits & upload scratch reservation, validate owning record via `FileLinkPolicyRegistry`, stream-validate (MIME/magic bytes/OOXML/category cap), and compute plaintext SHA-256 + canonical `request_fingerprint` locally.
  2. **Pre-I/O receipt check (BEFORE any `epm-blob-proxy`, Worker, R2, or KMS call):** Query `file_command_operations` by `idempotency_key`:
     - Exact `request_fingerprint` match → **immediately return the original stored receipt** (succeeds even while R2/`epm-blob-proxy`/KMS is completely offline).
     - Different `request_fingerprint` → **immediately fail closed with `409 file_command_conflict`** (even while R2 is offline).
  3. Only if no committed receipt exists: acquire the shared per-`(operator_id, content_sha256)` reservation lease, perform encrypted create-only upload (or cryptographically verified reuse on existing blob / `412`), then open the SQLite `IMMEDIATE` transaction.
  4. **In-transaction receipt recheck:** Recheck `file_command_operations` by `idempotency_key` inside the SQLite `IMMEDIATE` transaction to resolve concurrent races cleanly (returning the winning receipt on identical race, `409` on mismatch, discarding only local temp scratch, never deleting an R2 object).
  5. Release the per-digest reservation lease after commit or abort.
- **Upload failure semantics:**
  - If R2/Worker/proxy/KMS is unreachable or times out for a *new* uncommitted upload, fail closed with **`503 file_provider_unavailable`**, write zero SQLite rows, clean up local scratch temp file, and preserve unfinished `OPS-001` form fields for retry without duplicating an already-committed parent record.
  - If SQLite commit fails after a new create-only R2 upload succeeded, the uncommitted object is left safely for the fenced 7-day-grace orphan sweep (Decision 5) with zero risk of deleting an existing deduplicated blob.
- **AI triage parity:** Any future AI triage workflow attaching or referencing evidence must execute through the exact same `FileService` / `file_command_operations` / `FileLinkPolicyRegistry` path (with `actor_kind` and audit attribution), never calling `epm-blob-proxy` directly.

---

### Decision 8 — Serving Path, Caching & Future Portal Access

- **App-proxied streaming downloads (presigned URLs rejected):**
  - All hosted downloads go through `GET /api/files/{file_id}/content`:
    1. Authenticate session and verify authorization against the owning record;
    2. Look up `file_records` + `file_content_locations`; reject `storage_state IN ('missing', 'quarantined')` with `409 file_content_unavailable` / `file_integrity_failed`;
    3. Fetch the `144-byte` `epm-evidence-cse-v1` header + required chunks from `epm-blob-proxy` (supporting HTTP **`Range`** requests via `O(1)` chunk-offset math);
    4. Authenticate header MAC + every chunk GCM tag/AAD inside the Operator container; if verification fails on an existing blob, transition `storage_state = 'quarantined'` (audited) and return `409 file_integrity_failed`;
    5. Stream response with `Content-Disposition: attachment` (or safe allowlisted inline preview where explicitly requested, never HTML/SVG), `X-Content-Type-Options: nosniff`, and `Cache-Control: no-store`.
  - **Why presigned R2 URLs are rejected:** Incompatible with container-side CSE; bearer URLs bypass immediate session/portal grant revocation; requires exposing an R2 domain outside Caddy/Tunnel allowlists.
- **Caching policy:**
  - **HTTP responses:** Always **`Cache-Control: no-store`** so decrypted evidence never hits browser HTTP disk cache.
  - **Client SPA in-memory cache:** Bounded tab-scoped in-memory LRU cache (`Map<fileId, BlobURL>`, e.g., max 25 items / 50 MiB, images/thumbnails only), revoking all `BlobURL`s on logout, session expiry, workspace switch, or page unload.
  - **Optional container-side cache:** Optional bounded in-memory LRU cache of verified chunks inside the Operator container (never persisted across restarts) if metrics later warrant it.
- **Future Tenant & Owner Portals (`PORTAL-001` / `PORTAL-002`):** Portal downloads stream through the same Operator app-proxied path, enforcing lease/owner grants against active `file_links` on every request with immediate revocation.

---

### Decision 9 — Verified Deduplication, First-Class Local Mode & Rate Limiting

- **Cryptographically verified workspace-scoped deduplication:**
  - Key format: `deployments/<deployment_id>/operators/<operator_id>/blobs/<content_sha256>`.
  - **No blind `HEAD`-only reuse:** An upload may skip create-only `PUT` **only** when either:
    1. An already-committed `available` AND `verified` `file_content_locations` row for the same `(workspace, content_sha256)` exists AND a live check confirms the R2 object's `etag`/`header_mac` still matches (and a fresh full-decrypt check runs if `integrity_check_state != 'verified'`); OR
    2. On `412 Precondition Failed` (or when an uncommitted R2 object is encountered), the container **streams, decrypts (authenticating header MAC + all GCM chunks + AAD under the workspace's `evidence_keys`), and SHA-256-hashes the existing R2 object** and proves exact plaintext digest and byte-length equality before committing SQLite metadata. If verification fails (e.g., damaged or wrong-key orphan), reuse is rejected (`file_integrity_failed`) and never silently discards the operator's good upload.
  - **Cross-operator deduplication is explicitly rejected** (side-channel existence leak + breaks per-workspace encryption/erasure).
- **Local/demo mode stays first-class permanently:**
  - `FileContentStore` abstracts `FilesystemContentStore` (`storage_provider = 'local'`, `files/managed/<sha256>`) and `R2ProxyContentStore` (`storage_provider = 'r2'`, `deployments/<deployment_id>/operators/<operator_id>/blobs/<sha256>`).
- **Per-operator rate limiting (config-file driven in `/etc/epm/blob-proxy-policy.json`):**
  - Enforced at both the Operator API boundary and `epm-blob-proxy` (`SO_PEERCRED` UID), returning `429 Too Many Requests` with `Retry-After` and `code: "file_rate_limited"`:
    - Uploads: **30 / minute**, **300 / day**, **2 GB / day** ingress volume (tunable per operator override).
    - Downloads: **120 / minute**.
    - Concurrency: **4 concurrent active transfers** (max **2** concurrent >50 MB video uploads inside the `512 MiB` upload scratch pool).

---

### Decision 10 — Allowed File Types, Aligned Ingress/App Size Budgets & Upload Verification

#### 10.1 Whole-Request Budget & Ingress Alignment (Unblocking 100 MB Video Uploads)

Currently `hosted_access/api/request_body.py:12` caps `MAX_BODY_BYTES = 50 MiB + 64 KiB`, `hosted_access/application/configuration.py:14` caps `MAX_FILE_BYTES = 50 MiB`, and `files/application/errors.py:8` caps `MAX_FILE_BYTES = 50 MiB` (also enforced in `inspections/api/router.py:727` and `inspections/application/service.py:1611`). Raising video limits to 100 MB requires aligning every layer without weakening non-upload routes:

- **Upload-route whole-request budget (`HOSTED_UPLOAD_MAX_BODY_BYTES`):**
  - Exact maximum file payload: **`100,000,000` bytes** (100 decimal MB, Video).
  - Multipart form-data overhead allowance: **`256 KiB` (`262,144` bytes)** for boundaries, headers, and form fields (`entity_type`, `entity_id`, `purpose`, `idempotency_key`).
  - Whole-request hosted upload ceiling: **`100,262,144` bytes** (`~95.62 MiB`, safely under Cloudflare Free/Pro's `100 MiB = 104,857,600`-byte edge proxy body limit).
- **Layer-by-layer alignment:**
  1. **Cloudflare Tunnel + Caddy Gateway:** Permit `100,262,144` bytes **exclusively** on the explicit multipart upload routes (`POST /api/files`, `POST /api/inspections/.../evidence`); keep existing tight limits on all other routes.
  2. **`hosted_access/api/request_body.py` & `managed_business.py`:** Introduce `HOSTED_UPLOAD_MAX_BODY_BYTES = 100_000_000 + 256 * 1024` for upload routes only; keep `SMALL_BODY` unchanged for JSON/non-upload requests; replace fixed 30s total `BODY_TIMEOUT_SECONDS` on upload routes with a **30s per-chunk stall/idle timeout** + **300s total upload timeout** so residential 100 MB uploads do not falsely `408`.
  3. **`files/application/errors.py`, `files/api/router.py`, `inspections/api/router.py`, `inspections/application/service.py`, `hosted_access/application/configuration.py`:** Replace single `50 MiB` `MAX_FILE_BYTES` with the config-driven category limit table (max ceiling `100,000,000` B); preserve local/demo limits cleanly.

#### 10.2 Server-Side Category Allowlist & Magic-Byte Verification

| Category | Max Size (decimal MB, config-driven) | Allowed Formats (allowlist) | Verification Method |
| --- | ---: | --- | --- |
| **Images** | **50 MB** (`50,000,000` B) | JPEG (`image/jpeg`), PNG (`image/png`), WebP (`image/webp`), HEIC/HEIF (`image/heic`, `image/heif`), TIFF (`image/tiff`) | Magic-byte signature check; reject SVG (`image/svg+xml`) |
| **Documents** | **50 MB** (`50,000,000` B) | PDF (`application/pdf`), plain text (`text/plain`), CSV (`text/csv`), OOXML Word/Excel/PowerPoint (`.docx`, `.xlsx`, `.pptx`), legacy Office (`.doc`, `.xls` only if required) | Magic bytes; for OOXML, inspect ZIP central directory for required `[Content_Types].xml` + OOXML part paths and bounded entry count/uncompressed ratio (zip-bomb defense) |
| **Email** | **25 MB** (`25,000,000` B) | RFC 5322 `.eml` (`message/rfc822`), Outlook `.msg` (`application/vnd.ms-outlook`) | Header/OLE2 signature check |
| **Audio** | **50 MB** (`50,000,000` B) | MP3 (`audio/mpeg`), M4A/AAC (`audio/mp4`, `audio/aac`), WAV (`audio/wav`), OGG/Opus (`audio/ogg`), WebM audio (`audio/webm`) | Container/frame magic-byte signature check |
| **Video** | **100 MB** (`100,000,000` B) | MP4 (`video/mp4`), QuickTime MOV (`video/quicktime`), WebM (`video/webm`) | Container `ftyp` / EBML magic-byte check |

- **Explicitly rejected (`415 Unsupported Media Type` / `422`):**
  - **All raw archives:** `.zip`, `.tar`, `.gz`, `.bz2`, `.xz`, `.7z`, `.rar`, `.iso`, `.dmg`.
  - **Executables, scripts & active web content:** `.exe`, `.dll`, `.sh`, `.bat`, `.ps1`, `.js`, `.mjs`, `.html`, `.htm`, `.xhtml`, `.svg`, `.xml`.
  - **MIME/content mismatch:** Any upload whose declared extension/MIME category disagrees with detected magic bytes fails closed (`422 file_type_mismatch`).
- **Oversized uploads:** Hard byte counter aborts immediately upon exceeding the detected category limit with `413 Payload Too Large` and structured `code: "file_too_large"` naming the category limit.
- **Malware / AV scanning:** Explicitly deferred from initial `STORAGE-001` rollout (operator-only uploads); required gate before opening untrusted tenant uploads in `PORTAL-001`.

---

## 4. UI Scope & End-to-End Acceptance Criteria

Per the operator experience and frontend architecture contracts, `STORAGE-001` is complete only when the full end-to-end Operator and Admin UI workflows are delivered and verified:

1. **Settings — Disclosure, Fair Use & Removal of Storage Quota Bar:**
   - Remove the `50 MB` logical storage usage/quota bar and over-quota lock messaging from Operator Settings (`hosted-settings.tsx`).
   - Display the approved word-by-word Pilot 0 disclosure and fair-use summary cleanly in Light and Dark themes (WCAG 2.2 AA).
   - Retain backup protection freshness, restore controls, and portable export controls.
2. **Upload Validation & Rate-Limit Feedback:**
   - Reject disallowed file types (`.zip`, `.svg`, `.exe`) and oversized files per category (50 MB / 25 MB / 100 MB) with inline field-level error messages naming allowed types or category limit (`415`/`422`/`413`) while preserving all other form fields.
   - Surface `429 file_rate_limited` cleanly with retry guidance (`Retry-After`) without losing unfinished form input.
3. **Degraded-Evidence, Verification-Pending & Missing/Quarantined UX:**
   - When R2/`epm-blob-proxy` is unavailable (`503 file_provider_unavailable`), keep all business screens usable and display an inline **"Evidence temporarily unavailable — retry later"** status + retry button on affected attachments (never triggering the workspace gate, never rendering an empty list, never falsely marking `missing`).
   - After an operator-authorized restore, display distinct, accessible status for `verification_pending` (with resumable check progress/retry), `missing`, and `quarantined` files in Settings and on affected records (**never silent evidence loss**).
4. **In-Memory Preview Cache & Video/Audio Playback:**
   - Verify HTTP downloads carry `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.
   - Verify in-memory SPA image/thumbnail `BlobURL` cache reuses previews within a tab session and revokes/clears completely on logout or workspace switch.
   - Verify `Range`-backed audio/video playback works through the app-proxied endpoint across chunk boundaries.
5. **Admin Internal Diagnostics:**
   - Update Admin operator detail/list internal projections to display internal SQLite disk usage + internal R2 deduplicated blob bytes/object count and `100 GB` / `500 GB` fair-use alert badges (internal ops visibility only; no user-facing quota enforcement).

---

## 5. Implementation Slices (Planned Order — Not Started)

1. **`STORAGE-001.1` — Credential Issuer, Create-Only Worker & Host Blob Proxy:** `epm-r2-cred-issuer.service` (short-lived action-scoped R2 temp creds + Worker write tokens, renewal & fail-closed expiry), Cloudflare Create-Only Evidence Worker (`If-None-Match: *` on `PutObject` & `CompleteMultipartUpload`), `epm-blob-proxy.service` (`SO_PEERCRED` deployment-scoped prefix confinement, per-digest reservation locks, KMS wrap/unwrap, config-driven rate limits & metrics emitter), plus local-test harness and live disposable-bucket permission qualification.
2. **`STORAGE-001.2` — Durable CSE Store, Aligned Upload Budget, Verifier & Schema:** `epm-evidence-cse-v1` container-side chunked `AES-256-GCM` store + `evidence_keys` persistence before first publication, single-copy `scratch` streaming + `512 MiB` upload reservation pool, aligned `100 MB + 256 KiB` hosted upload ingress/app budget, magic-byte + OOXML allowlist verifier + category limits, pre-I/O + in-TX idempotency check, `file_content_locations` `'r2'` schema & `workspace_audit` updates (preserving `FilesystemContentStore` unchanged for local/demo mode).
3. **`STORAGE-001.3` — Complete-R2 Backup Gate, Reference-Only Backups, Restore Verification & Detached Portable Export:** Complete-R2 preflight gate (refusing workspaces with local-only files), reference-only backup capture + signed `evidence-refs.json` inventory (covering pending captures, retained points, in-flight restores, and `prior-N` incarnations), restore disk-headroom preflight + 4-state verification (`missing` / `verification_pending` / `quarantined` / transient outage), and detached portable export rewriting `'r2'` → `'local'`.
4. **`STORAGE-001.4` — Fenced GC, Verified True Erasure & Policy Contract / Quota Retirement:** Implement `epm-evidence-gc` (fenced 7-day-grace sweep using signed reference inventory + live DB + `prior-N`) and verified deployment-scoped true-erasure workflow; replace `AdmittedFreePolicy` (`50_000_000`) with `AdmittedWorkspacePolicy` (`quota_mode = "unmetered_fair_use"`, `usable_bytes = NULL`) across provisioning, storage, admission, and recovery; qualify flat `r2-sqlite-v1` `ext4 prjquota` (`1 GiB / 64 MiB / 1 GiB`) under peak upload + backup/restore/rollback load; wire `100 GB` / `500 GB` internal alerts.
5. **`STORAGE-001.5` — Operator/Admin UI, Disclosure & Live Qualification:** Settings disclosure/fair-use update, quota-bar removal, degraded/pending/missing/quarantined UX, in-memory SPA preview cache, Admin internal R2 metrics, and end-to-end Playwright + live GCP/Cloudflare Tunnel/Caddy/R2 qualification.

---

## 6. Required Validation Test Matrix

| Area | Required Executable Proof |
| --- | --- |
| **Happy paths** | Local/demo filesystem upload/download/dedup unchanged; hosted upload of every allowed category (image, PDF, OOXML `.docx`/`.xlsx`, `.eml`, audio, exact `100,000,000`-byte video + multipart overhead through deployed Cloudflare Tunnel + Caddy ingress) encrypts `epm-evidence-cse-v1` in container, stores ciphertext via Create-Only Worker, verifies deduplication within workspace, streams decrypted downloads with `Range` (partial final chunk, 0-byte file, cross-chunk range) + `Cache-Control: no-store` + `nosniff`; AI-attributed upload flows through identical `file_command_operations` path. |
| **Credential & overwrite isolation** | Disposable-bucket live qualification proving: (1) `epm-blob-proxy` R2 temp creds allow `GetObject`/`HeadObject` and fail on `PutObject`, `DeleteObject`, `ListObjectsV2`; (2) `epm-evidence-gc` R2 temp creds allow `ListObjectsV2`/`HeadObject`/`DeleteObject` and fail on `PutObject`/`GetObject`; (3) expired temp creds fail closed with zero parent-secret fallback; (4) second unconditional `PUT` / `CompleteMultipartUpload` against an existing committed blob returns `412` and cannot alter or destroy the original recoverable ciphertext; (5) cross-operator `SO_PEERCRED` prefix access denied (`BlobProxyDenied`). |
| **Invalid combinations & ingress caps** | Raw `.zip`/`.tar`/`.7z`/`.svg`/`.html`/`.exe` rejected (`415`/`422`); spoofed MIME (e.g., `.zip` renamed `.jpg`/`.pdf`) rejected by magic bytes; OOXML zip-bomb rejected; exact-limit succeeds and **one-byte-over** per category (`>50,000,000` B img/doc/audio, `>25,000,000` B email, `>100,000,000` B video) rejected (`413`) through deployed ingress while unrelated JSON routes retain `SMALL_BODY`; unlinked upload rejected by `FileLinkPolicyRegistry`; rate-limit breach returns `429` + `Retry-After`; wrong-key ciphertext, same-length corrupted ciphertext, or swapped `deployment_id`/`operator_id`/`content_sha256` AAD fails GCM auth (`file_integrity_failed`) and is never accepted for reuse. |
| **Idempotency & retry (including offline R2)** | With `epm-blob-proxy` completely **offline**: (a) identical same-key replay returns the exact original `file_command_operations` receipt (`200`/`201`, not `503`); (b) same-key altered payload returns `409 file_command_conflict` (not `503`). With R2 online: retry after transient `503` succeeds cleanly; concurrent conditional-write race (`412` loser) recovers and cryptographically verifies the winning `epm-evidence-cse-v1` envelope before committing; interrupted publish + fresh-container restore using only retained point and authorized KMS succeeds. |
| **Transaction rollback & GC race safety** | SQLite write failure after R2 publish leaves zero committed SQLite metadata, never deletes an existing deduplicated blob, preserves `OPS-001` draft with reselection prompt, and cleans local scratch temp files. **GC-vs-publisher race tests with an orphan >7 days old:** (a) publisher commits reference first → GC recheck under exclusive deletion fence aborts deletion; (b) GC acquires exclusive fence first → publisher waits/re-uploads cleanly after deletion. **Rollback after sweep:** restore creates `prior-N` with unique blob reference, run >7-day GC sweep, roll back to `prior-N` and prove unique blob survived; missing/stale/invalid `evidence-refs.json` skips deletion completely. |
| **Persistence, schema & policy retirement** | `file_content_locations` CHECK constraints accept only `'local'` or `'r2'` (rejecting `'s3'` or mixed locators); `AdmittedWorkspacePolicy` (`quota_mode = 'unmetered_fair_use'`, `usable_bytes IS NULL`) enforced across `admin.sqlite`, `access.sqlite`, provisioning, admission, and recovery; workspace **above 50 MB** restarts, writes, and restores cleanly while `ext4 prjquota` safety caps remain active; `python -m app.workspace_audit` validates local and hosted-R2 snapshots (reporting offline R2 checks skipped on DB-only runs); Admin cannot unwrap workspace KEK offline. |
| **Backup cutover, restore, export & erasure** | Reference-only backup **refuses** activation when even a single `'local'` attachment exists and leaves the last usable backup intact; restore preflights `workspace`/`scratch` disk headroom before displacing live data; restore under `403`/timeout/`429`/`503` leaves `storage_state` unchanged (zero mass `missing` updates) while flagging `verification_pending`, confirmed `404` as `missing`, and wrong-key/corrupt ciphertext as `quarantined`; **detached portable export** materializes verified `files/managed/<sha256>`, rewrites `'r2'` → `'local'`, restores **completely offline** without proxy/KMS, leaves hosted source untouched, and fails explicitly on unavailable required content; unsubscribe deletes zero blobs; **true erasure** deletes real `deployments/<deployment_id>/operators/<operator_id>/` keys in both `epm-evidence` and `epm-backups`, leaves a **neighboring deployment** (`deployments/<other_id>/operators/<operator_id>/`) untouched, verifies 0 objects on both prefixes, and records receipt. |
| **Capacity, headroom & query-budget constraints** | Attachment list reads stay bounded single-query joins (zero per-file R2 `HEAD` on list views); restore reconciliation batches distinct `content_sha256` digests; single-copy upload streaming + `512 MiB` reserved recovery scratch + `512 MiB` upload pool qualifies backup, restore, and rollback under **peak concurrent 100 MB video upload load** and near-cap SQLite + `prior-N` size; chunked streaming keeps peak container & proxy RAM `<= 8 MiB` per active 100 MB transfer; steady-state transfers incur zero KMS RPCs. |
