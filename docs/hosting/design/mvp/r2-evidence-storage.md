# Hosted R2 Evidence Storage & Storage-Quota Retirement (`STORAGE-001`)

[Hosted MVP design index](../HOSTED_MVP_DESIGN.md) · [Delivery plan](delivery-plan.md) · [Feature backlog](../../../FEATURE_BACKLOG.md) · [Files module](../../../modules/files.md) · [Live Architecture](../../ARCHITECTURE.md)

**Status:** Implemented & locally verified — all slices `STORAGE-001.1` through `STORAGE-001.5` implemented and locally verified ([checkpoint](storage-001-checkpoint.md)); live GCP/Cloudflare Worker deployment & disposable-bucket qualification pending rollout.

---

[Workspace subscriptions](workspace-subscriptions.md) governs future presentation. Keep physical telemetry and cost alerts in Admin. Pilot stays nightly. The cost model below assumes nightly backups. Recalculate commercial workloads with up to 120 scheduled attempts per 30 days, actual changed snapshots, transfer, verification and rolling retention before qualifying the six-hour objective. Evidence references do not duplicate blob payloads.

## 1. Context, Goals, and Non-Negotiable Constraints

Before STORAGE-001, hosted Operator workspaces stored both SQLite business data and managed evidence blobs (`files/managed/<sha256>`) on local host disk inside per-operator `ext4 prjquota` trees (`50 MB` logical storage cap on Free Pilot 0, with planned `200 MB` / `1 GB` paid tiers in `H08`). That coupled photo, document, email, audio, and video growth directly to scarce GCE host disk and tied pricing to storage tiers that do not match the planned unit-count-based commercial model.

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
   ├── Reads: per-operator short-lived R2 temp creds from epm-r2-cred-issuer (GetObject, HeadObject ONLY)
   └── Writes: per-operator short-lived token to Cloudflare Create-Only Evidence Worker (enforces onlyIf/If-None-Match: *)
         │
         ├──► Cloudflare Create-Only Worker ──► R2 `epm-evidence` (single-shot create-only binding put; <= 100 MiB)
         └──► Direct R2 S3 API (read-only)  ──► R2 `epm-evidence` (GetObject / HeadObject)
                                                Key: deployments/<deployment_id>/operators/<operator_id>/blobs/<sha256>

Host: epm-r2-cred-issuer.service (isolated UID, sole holder of parent R2 token via LoadCredential)
   ├── Validates requested operator_id is assigned to this host via RO inventory.sqlite
   ├── Issues per-operator 15-min action-scoped R2 temp creds + Worker write tokens via SO_PEERCRED UID
   ├── Proxy creds: prefix deployments/<id>/operators/<op>/blobs/, GetObject + HeadObject ONLY
   └── GC/Erasure creds: per-operator prefix, ListObjectsV2 + HeadObject + DeleteObject + DeleteObjects ONLY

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

- **Caller authentication & host-assignment binding:** `epm-r2-cred-issuer` authenticates local callers strictly by kernel `SO_PEERCRED` UID against an explicit allowlist of pinned host system UIDs (`epm-blob-proxy`, `epm-evidence-gc`, and the privileged erasure runner) and verifies against read-only `inventory.sqlite` that the requested `operator_id` is assigned to *this host* (`deployment_id`). Operator container UIDs are unconditionally denied.
- **Per-operator credential minting via Cloudflare R2 Temporary Credentials (local signing with explicit `actions` array):**
  - Per Cloudflare R2's temporary-credentials local signing specification (`developers.cloudflare.com/r2/api/s3/temporary-credentials/`), `epm-r2-cred-issuer` signs **per-operator** short-lived credentials (**15-minute TTL**, cached per `(deployment_id, operator_id)`, renewed proactively at **50% TTL = 7.5 minutes**, **fail-closed on expiry or issuer unavailability** — consumers never cache past expiry and never fall back to a long-lived secret):
    1. **`epm-blob-proxy` R2 read credential (per operator):** Bucket `epm-evidence`, prefix `deployments/<deployment_id>/operators/<operator_id>/blobs/`, explicit `actions`: `["GetObject", "HeadObject"]` ONLY (zero `PutObject`, zero `DeleteObject`, zero `ListObjectsV1`/`ListObjectsV2`).
    2. **`epm-blob-proxy` create-only write token (per operator):** Short-lived HMAC/Ed25519 bearer token (15-min TTL, bound to `deployment_id`, **`operator_id`**, and `scope="evidence_create_only"`) accepted only by the **Cloudflare Create-Only Evidence Worker** (Section 2.2 below).
    3. **`epm-evidence-gc` credential (per operator sweep):** Bucket `epm-evidence`, prefix `deployments/<deployment_id>/operators/<operator_id>/blobs/`, explicit `actions`: `["ListObjectsV2", "HeadObject", "DeleteObject", "DeleteObjects"]` ONLY (zero `PutObject`, zero `GetObject`, zero multipart upload actions).
    4. **Privileged erasure runner credentials (per erasure request):** Short-lived credentials scoped specifically to the resolved `deployments/<deployment_id>/operators/<operator_id>/` prefix on `epm-evidence` and `epm-backups`, with `actions`: `["ListObjectsV2", "HeadObject", "DeleteObject", "DeleteObjects"]` ONLY.
- **Rotation & revocation:** Rotating the parent R2 token or Worker signing key updates only `epm-r2-cred-issuer`'s systemd `LoadCredential` (zero per-container or per-consumer secret rollout). All outstanding short-lived tokens expire within 15 minutes (or immediately if the parent token is revoked in Cloudflare).

#### 2.2 Independently Enforced Create-Only Write Path (Preventing Unconditional Overwrites)

With reference-only nightly backups, every retained backup point depends on committed R2 evidence blobs remaining intact. Even if `epm-blob-proxy` lacks `DeleteObject`, granting it direct `PutObject` on `epm-evidence` would still allow a compromised proxy to issue an **unconditional `PutObject`** (omitting `If-None-Match: *`) and silently overwrite an existing committed blob with garbage, breaking every backup point simultaneously.

**Decision:** Enforce create-only semantics **independently of the GCE host** via a minimal **Cloudflare Create-Only Evidence Worker** fronting writes to `epm-evidence` using **only the native Workers R2 binding (single-shot create-only `put`, zero R2 S3 credentials in Cloudflare Secrets)**:
- **Single-shot native R2 binding (`<= 100,000,000` B plaintext):**
  - The largest allowed file (`100,000,000` B video) encrypted in `epm-evidence-cse-v1` is `100,001,680` bytes (**`95.37 MiB`**), which fits comfortably inside Cloudflare Workers' **`100 MiB` (`104,857,600` B)** single-request body limit with `4.63 MiB` of headroom.
  - The Worker authenticates `epm-blob-proxy`'s per-operator bearer token, validates that the target key matches `deployments/<deployment_id>/operators/<operator_id>/blobs/<64-hex-sha256>` AND that `key.deployment_id == token.deployment_id` and `key.operator_id == token.operator_id`, validates `Content-Length`, and streams `request.body` through a `FixedLengthStream` directly into the native Workers R2 binding with unconditional create-only enforcement:
    `const obj = await env.EVIDENCE_BUCKET.put(key, body, { onlyIf: { etagDoesNotMatch: "*" } })` (zero buffering, zero `DELETE`, zero `LIST`, zero overwrite).
  - **Explicit `null`-to-`412` mapping (mandatory — native R2 binding resolves `null`, not HTTP `412`):**
    - Because the Workers R2 binding resolves `put()` with **`null`** (rather than throwing or returning HTTP `412`) when `onlyIf` fails, the Worker **must** branch explicitly on the resolved value:
      1. **`obj !== null` (valid `R2Object` returned):** Return **`201 Created`** with `obj.etag` and `obj.size`.
      2. **`obj === null` (precondition failed — key already exists):** Explicitly return **`412 Precondition Failed`** (`{ "code": "blob_already_exists" }`). Never treat a fulfilled `null` promise as upload success.
      3. **Thrown R2/runtime exception:** Handle separately and return **`503 Service Unavailable`** (never misclassified as `201` or `412`).
    - `epm-blob-proxy` accepts only `201 Created` with valid object metadata as a fresh write, forwards `412` to trigger full-object cryptographic verification (Decision 3.1(4) & Decision 9), and fails closed (`503`) on any unexpected response.
  - **Eliminates multipart & S3 secrets in `STORAGE-001`:** Using single-shot native `put(onlyIf)` removes the multipart state machine (`create`/`uploadPart`/`abort`/`complete`) and avoids placing any bucket-wide R2 S3 API secret in Cloudflare Worker Secrets. *(If a future phase ever raises max file sizes above `100 MiB`, conditional multipart `CompleteMultipartUpload` with `If-None-Match: *` can be introduced then using a dedicated `epm-evidence`-only S3 Worker secret.)*
- **Worker trust boundary (explicit):** Because Cloudflare R2 IAM has no native create-only permission, create-only enforcement rests on **Cloudflare Worker code + Cloudflare Worker deployment custody** (the Worker's R2 binding is scoped strictly to `epm-evidence`, never `epm-backups`). What the Worker guarantees is that **nothing on the GCE host** (`epm-blob-proxy` or any Operator container) holds an overwrite- or delete-capable credential.
- **Honest blast-radius model by compromise level:**
  - **Compromised Operator container:** Holds zero cloud credentials and zero direct R2 egress; strictly confined by kernel `SO_PEERCRED` to its own `(deployment_id, operator_id)` prefix under proxy rate limits.
  - **Single leaked temp R2 credential or Worker token (or proxy/GC path bug):** Strictly confined to **one operator's prefix**. A leaked read credential exposes **ciphertext only** (no Cloud KMS access); a leaked Worker token allows create-only writes only within that one operator's prefix.
  - **Compromised host daemon (`epm-blob-proxy` or `epm-evidence-gc`):** Because these are shared host daemons serving all operators assigned to the host, per-operator token scoping does *not* prevent a compromised host daemon from requesting tokens for other operators on the **same host**:
    - A compromised **`epm-blob-proxy`** still **cannot delete** any blob, **cannot overwrite** any existing committed blob, **cannot list** operators, and **cannot access `epm-backups`**. However, it *can* (a) pre-plant corrupt uncommitted blobs at unused digests on host-assigned operators (an upload-availability DoS for those digests until 7-day GC sweeps them), and (b) because it holds Cloud KMS unwrap permission and relays wrapped KEKs from containers, intercept/unwrap active workspaces' KEKs and decrypt ciphertext for active operators on that host (host-daemon confidentiality equivalence, alongside host root / GCP IAM).
    - A compromised **`epm-evidence-gc`** can iterate host-assigned operators to request delete credentials (explicitly accepted host-daemon trust boundary), while remaining unable to read plaintext or write objects.

**Alternatives considered and rejected:**
1. **Direct S3 `PutObject` from `epm-blob-proxy` relying on client-supplied `If-None-Match: *`:**
   - *Why rejected:* Conditional headers are client-voluntary; a compromised proxy or client bug omitting `If-None-Match: *` could overwrite the only recoverable copy of a committed blob.
2. **Duplicating every blob into a separate backup-sealed R2 bucket:**
   - *Why rejected:* Violates the requirement not to duplicate every blob across backups and doubles R2 storage cost.
3. **Temporary prefix-scoped credentials or long-lived R2 tokens mounted inside containers:**
   - *Why rejected:* Violates the zero-credentials-in-container invariant, requires opening container outbound internet egress to R2, and bypasses centralized host rate limiting and reservation fencing.
4. **One `epm-blob-proxy` daemon per operator (instead of one shared host proxy):**
   - *Why rejected:* Running ~100 separate host proxy daemons adds systemd, memory, and Cloud KMS connection overhead disproportionate to Pilot 0 / 100-op scale, while host root / GCP IAM already holds equivalent host access. Per-operator temp credentials still isolate single-credential leaks, path bugs, and future multi-host boundaries cleanly.
5. **Conditional multipart uploads (`CompleteMultipartUpload`) inside the Worker for `> 50 MiB` files:**
   - *Why rejected for `STORAGE-001`:* Cloudflare Workers' native R2 binding (`R2MultipartUpload.complete()`) does not accept conditional `onlyIf`, so conditional multipart would require placing a bucket-wide R2 S3 API secret in Cloudflare Worker Secrets plus a 4-route multipart state machine (`create`/`uploadPart`/`abort`/`complete`). Because the max `100,000,000`-byte encrypted video (`95.37 MiB`) fits inside Workers' `100 MiB` single-request body limit, single-shot native `put(onlyIf)` eliminates both the S3 secret and multipart complexity until file caps ever exceed `100 MiB`.

---

### Decision 3 — Encryption Model, Durable Format, Key Custody & Pilot 0 Disclosure

**Decision:** **Per-workspace client-side encryption (CSE) executed inside the Operator container**, using a per-workspace 256-bit `evidence_kek` wrapped by GCP Cloud KMS (`operator-workspace-kek`), **HKDF-SHA256** per-publication key derivation, and chunked **`AES-256-GCM`** streams.

- **Where encryption executes:** Inside the **Operator container** (mirroring `hosted_recovery` backup crypto). Plaintext evidence never leaves the operator's UID-isolated container process; `epm-blob-proxy` and the Create-Only Worker remain **zero-plaintext ciphertext pipes**, and crypto CPU/RAM are bounded by the operator container's cgroup.
- **Key custody & no-Admin-offline-decrypt invariant:**
  - Only the Operator container's UID (or operator-authorized restore) can ask `epm-blob-proxy` to unwrap its workspace's KMS-wrapped `evidence_kek` via Cloud KMS. **Admin never holds the workspace KEK, has no unwrap RPC, and cannot decrypt operator files offline.**
  - As with `H05` backups, a fully compromised root host, GCP IAM administrator with Cloud KMS access, **or compromised `epm-blob-proxy` host process** (which holds Cloud KMS unwrap permission and relays wrapped KEKs for active containers on that host) could unwrap keys and decrypt ciphertext; therefore the platform uses **platform-managed encryption keys (not zero-knowledge)**.
- **Hot-path latency & compute cost:**
  - **Cloud KMS:** ~15–40 ms only on workspace KEK cache miss (at container warm-up or 30-minute TTL refresh). Steady-state uploads/downloads incur **0 ms KMS latency**; HKDF derivation takes `< 0.05 ms`.
  - **AES-256-GCM (AES-NI on GCP x86-64, ~1–3 GB/s per core):** ~2–5 ms CPU for a 5 MB photo, ~20–40 ms for 50 MB doc/audio, ~40–80 ms for 100 MB video (< 5% of network transfer time), with peak streaming RAM `<= 4 MiB` per active transfer.

#### 3.1 Durable Blob Encryption Format (`epm-evidence-cse-v1`)

To guarantee that independent readers, HTTP `Range` requests, concurrent conditional-write losers, and fresh-container restores can deterministically locate, authenticate, and decrypt every blob using only the retained recovery point and authorized KMS service, the ciphertext format is strictly specified before implementation:

1. **Durable workspace KEK creation before first publication:**
   - Before any R2 blob may be published for a workspace (during provisioning or R2 enablement), the operator runtime generates a 256-bit CSPRNG `evidence_kek`, wraps it via Cloud KMS (`operator-workspace-kek`), and **durably commits** a row in `recovery.sqlite` → `evidence_keys` (`kek_id` UUID, `kms_key_ref`, `kms_key_version_uri`, `wrapped_kek_ciphertext`, `created_at`, `state IN ('active', 'retired')`) **before** any upload proceeds.
   - All `evidence_keys` rows (active and retired) are embedded inside every hosted backup manifest header so a fresh container restore can unwrap any historical `kek_id` via Cloud KMS without external state. Key rotation adds a new `active` `kek_id` row without deleting prior wrapped KEKs (until true erasure).
2. **Self-describing fixed-header binary envelope (`144-byte` header + fixed-stride authenticated chunks):**
   - **Format rationale:** `1 MiB` fixed chunks give `O(1)` HTTP `Range` scrubbing for audio/video while bounding streaming RAM to `<= 4 MiB` per transfer and adding only `16 B / MiB` (`0.0015%`) tag overhead; raw 16-byte RFC 4122 UUIDs eliminate string-casing/delimiter ambiguity across independent readers; per-publication CSPRNG `envelope_salt` guarantees fresh derived DEKs/nonces across retries and concurrent `412` races with zero AES-GCM nonce-reuse risk.
   - **Canonical binary encoding (frozen byte representations for independent readers and writers):**
     - **`context_binding` (`48 bytes`, exact, fixed-width):** `UUID(deployment_id).bytes [16 B, RFC 4122 big-endian] || UUID(operator_id).bytes [16 B, RFC 4122 big-endian] || UUID(workspace_id).bytes [16 B, RFC 4122 big-endian]`. All three identifiers are canonical UUIDs encoded strictly as raw 16-byte network-order values (never UTF-8 text), eliminating casing and delimiter ambiguity.
     - **`kek_id` (`16 bytes`):** `UUID(kek_id).bytes` (raw RFC 4122 big-endian UUID).
     - **`content_sha256` (`32 bytes`):** raw binary SHA-256 digest (`bytes.fromhex(hex_digest)`).
     - **`envelope_salt` (`32 bytes`):** raw CSPRNG per-publication bytes.
     - **Integers:** unsigned big-endian (`uint8`, `uint16_be`, `uint32_be`, `uint64_be`).
     - **Domain-separation labels:** exact ASCII byte literals (`b"epm-ev-v1:hdr"` = 13 B, `b"epm-ev-v1:dek"` = 13 B, `b"epm-ev-v1:nonce"` = 15 B, `b"epm-ev-v1:chunk"` = 15 B).
   - **Header (`144 bytes`, big-endian):**
     - `[0..8]` `magic` (`8 B`): `b"EPMEV01\x00"`
     - `[8..10]` `format_version` (`2 B`, `uint16_be`): `1`
     - `[10..14]` `chunk_plaintext_bytes` (`4 B`, `uint32_be`): `1_048_576` (1 MiB)
     - `[14..22]` `total_plaintext_bytes` (`8 B`, `uint64_be`): exact plaintext byte length
     - `[22..26]` `total_chunks` (`4 B`, `uint32_be`): `max(1, ceil(total_plaintext_bytes / chunk_plaintext_bytes))` (0-byte files emit 1 empty authenticated chunk)
     - `[26..42]` `kek_id` (`16 B`): raw RFC 4122 UUID bytes selecting the wrapped workspace KEK row
     - `[42..74]` `envelope_salt` (`32 B`): fresh CSPRNG per-publication salt (guarantees unique derived keys and nonces across retries and concurrent uploads)
     - `[74..106]` `content_sha256` (`32 B`): raw SHA-256 of the plaintext
     - `[106..112]` `reserved` (`6 B`): zeroed (`b"\x00" * 6`; non-zero rejected fail-closed)
     - `[112..144]` `header_mac` (`32 B`): `HMAC-SHA256(header_mac_key, header_bytes[0:112] || context_binding)` (`160-byte` exact MAC input), where `header_mac_key = HKDF-SHA256(ikm=workspace_kek, salt=envelope_salt, info=b"epm-ev-v1:hdr" || context_binding || content_sha256, len=32)` (`93-byte` exact `info`).
   - **Chunks (`i = 0 .. total_chunks - 1`):**
     - Per-envelope DEK (`32 B`): `blob_key = HKDF-SHA256(ikm=workspace_kek, salt=envelope_salt, info=b"epm-ev-v1:dek" || context_binding || content_sha256, len=32)` (`93-byte` exact `info`).
     - Deterministic per-chunk 96-bit nonce (`12 B`, strictly unique because `blob_key` is unique per `envelope_salt` and `i` is unique per chunk): `nonce_i = HKDF-SHA256(ikm=blob_key, salt=b"", info=b"epm-ev-v1:nonce" || uint32_be(i), len=12)` (`19-byte` exact `info`).
     - Per-chunk AAD (`130 bytes`, exact): `b"epm-ev-v1:chunk" [15 B] || uint16_be(format_version) [2 B] || kek_id [16 B] || context_binding [48 B] || content_sha256 [32 B] || uint64_be(total_plaintext_bytes) [8 B] || uint32_be(total_chunks) [4 B] || uint32_be(i) [4 B] || uint8(1 if i == total_chunks - 1 else 0) [1 B]`.
     - Wire chunk `i`: `AES-256-GCM(blob_key, nonce_i, plaintext_i, aad_i)` → `len(plaintext_i) + 16` bytes (ciphertext + 16-byte GCM tag).
     - Exact expected total object size: `144 + total_plaintext_bytes + 16 * total_chunks`.
3. **`O(1)` authenticated `Range` decryption (does NOT promote `verification_pending`):**
   - Reader fetches the `144-byte` header via `get_blob(sha256, range=(0, 143))`, looks up `kek_id` in `evidence_keys`, verifies `header_mac`, asserts `header.content_sha256 == expected_sha256` and `header.total_plaintext_bytes == expected_size_bytes`.
   - For plaintext byte range `[start, end]`, reader computes `start_chunk = start // P`, `end_chunk = end // P` (`P = chunk_plaintext_bytes`), fetches ciphertext bytes `[144 + start_chunk * (P + 16), min(object_size - 1, 144 + (end_chunk + 1) * (P + 16) - 1)]`, decrypts and authenticates every touched chunk (checking `aad_i` including `total_plaintext_bytes`, `total_chunks`, `i`, and `is_final_chunk`), and slices `[start % P : ...]` to the HTTP stream.
   - Because a `Range` read authenticates only touched chunks, it **never** promotes a `verification_pending` file to `verified` (Section 4.3); however, any chunk authentication failure encountered during a `Range` read immediately transitions the file to `quarantined` (audited).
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
- **Authenticated Recovery Reference Inventory & Authoritative Publication Marker (for fail-closed GC):**
  - Inside `recovery.sqlite` (the authoritative recovery control store), maintain a durable singleton row **`evidence_ref_publication_state`**:
    - `(deployment_id, operator_id, workspace_id, committed_generation, published_generation, reconciliation_required)`.
    - `committed_generation` increments monotonically inside the **same SQLite transaction** as every recovery lifecycle transition:
      1. Backup capture start (`pending_capture_refs` recorded *before* snapshot upload);
      2. Backup capture commit (`retained_point_refs[point_id]` added, `pending_capture_refs` cleared);
      3. Backup retention expiry (`retained_point_refs[expired_point_id]` removed only *after* backup point deletion);
      4. Restore start (`in_flight_restore_refs` recorded before staging);
      5. Restore completion (`prior_incarnation_refs[prior_N]` recorded from the displaced DB and retained until `prior-N` is explicitly purged after Day 7).
    - After committing `committed_generation = G`, the recovery engine writes a signed plaintext-free JSON snapshot `evidence-refs.json` in `control/` (signed with the host recovery Ed25519 key and carrying `(deployment_id, operator_id, workspace_id, inventory_generation=G, published_at, ...)`), `fsync`s the temp file, atomically `os.replace`s `evidence-refs.json`, `fsync`s `control/`, and **only then** updates `recovery.sqlite.published_generation = G`.
    - Whenever `recovery.sqlite` is recovered, rebuilt, or restored from control-store recovery, `reconciliation_required` is set to `1` and cleared to `0` **only after** the authorized recovery engine reconciles all live manifests in `epm-backups` plus any on-disk `prior-N` directories and publishes a fresh matching `evidence-refs.json`.
  - This closes the crash-between-DB-and-JSON window: a valid, recent `evidence-refs.json` at `G - 1` cannot pass GC when `recovery.sqlite` records `committed_generation == G` or `published_generation != G` or `reconciliation_required == 1`. `epm-evidence-gc` never needs access to `epm-backups` or workspace decryption keys.

#### 4.3 Operator-Authorized Restore & Distinction Between Existence, Verification Pending, Corruption, and Outage

`HEAD` alone cannot prove cryptographic integrity (it succeeds on same-length damaged ciphertext or ciphertext encrypted under a different key), and transient R2 errors (`403`, `429`, `5xx`, timeouts) must never trigger mass `storage_state = 'missing'` updates.

**Decision:**
- Restore continues to require Operator authentication + strong step-up (preserving `H05 D1/D10`, zero Admin bypass) and **preflights incremental disk headroom separately per tree and phase before displacing live data** (Decision 6.2).
- After staging and validating the restored SQLite DB and unwrapping `evidence_keys`, the restore engine separates **four explicit states**:
  1. **Confirmed absence (`404 NoSuchKey`):** Transitions affected `file_content_locations` rows to `storage_state = 'missing'` with a correlated audit event (`restore_missing_evidence`).
  2. **Verification pending (`integrity_check_state = 'verification_pending'`):** Restore **completes** for all SQLite business records without blocking on full multi-GB download; all restored R2 files whose existence check succeeded (or was deferred by outage) are marked **`verification_pending`** (never falsely claimed verified by `HEAD`).
     - **Strict full-object promotion rule:** A `verification_pending` file may transition to `verified` (`integrity_check_state = 'verified'`, updating `verified_at`) **ONLY** after an uninterrupted full-object read across **all `total_chunks` (`0 .. total_chunks - 1`)** that authenticates the 144-byte header via its trailing 32-byte `header_mac`, authenticates every chunk's GCM tag + AAD (including `total_plaintext_bytes`, `total_chunks`, `chunk_index`, `is_final_chunk`), and proves streaming plaintext SHA-256 == `file_records.content_sha256` AND plaintext length == `file_records.size_bytes`.
     - **Partial (`Range`) or client-cancelled downloads MUST keep `integrity_check_state = 'verification_pending'`** (so a valid first video range can never hide damage in a later chunk or unlock verified deduplication reuse). A resumable background/explicit full verification pass promotes remaining `verification_pending` files cleanly.
  3. **Authenticated corruption (`storage_state = 'quarantined'`):** If header MAC, any GCM tag/AAD (during either full verification or a partial `Range` read), or full plaintext SHA-256/length fails, the affected rows transition to `storage_state = 'quarantined'` with a correlated audit event and persistent UI warning.
  4. **Temporary unavailability (`403`, `429`, `503`, timeout):** Leaves `storage_state` **unchanged** (never mass-marks files `missing`), keeps `integrity_check_state = 'verification_pending'`, surfaces a transient retryable status banner, and resumes verification once R2 recovers.
- **Business continuity:** Restore always finishes for intact SQLite business records (never aborting the entire restore over one missing/corrupt attachment), while surfacing a prominent persistent banner in Settings and on affected records listing any `missing`, `quarantined`, or `verification_pending` evidence (**never silent evidence loss**).

#### 4.4 Streamed Detached Portable Operator Exports (`export`)

Portable exports must produce a self-contained, locally restorable archive with **zero R2/KMS dependencies** while leaving the live hosted database untouched — **without** staging the entire evidence collection into the operator's `scratch` tree (which would fail on 6× 100 MB videos or >1,024 small files):

1. Acquire the operator maintenance lock and verify recovery-lane headroom in `scratch` for the **SQLite snapshot only** (`<= 320 MiB`, 3 inodes).
2. Create a **detached consistent SQLite snapshot** (`sqlite3.backup`) in `scratch` (never modifying live `property-management.sqlite`).
3. Query `file_records r JOIN file_content_locations l ON l.file_id = r.id` in the detached snapshot for every retained file (`file_id`, `storage_provider`, `storage_state`, `r2_object_key`, `content_sha256`, `size_bytes`).
4. **Fail closed immediately** if any retained file has `storage_state != 'available'`.
5. Inside the **detached export SQLite snapshot only**, rewrite every `'r2'` row in `file_content_locations` to local format:
   `storage_provider = 'local'`, `local_relative_path = 'managed/<content_sha256>'`, `r2_object_key = NULL`, `encryption_format = NULL`, `kek_id = NULL`, `storage_state = 'available'`, `verified_at = <export_verified_at>`, and validate the rewritten DB against `validate_file_structure` + `validate_file_data`.
6. Open a **streamed temporary encrypted archive** on an **independently sized, host-budgeted export spool destination** outside the operator's `scratch` `prjquota` tree (e.g., `/srv/epm/export-spool/<export_id>.epm-export.tmp`, bounded by a separate host export budget and never constrained by the `1,024`-inode / `768 MiB` `scratch` recovery lane):
   - Write `workspace/workspace.json` and the rewritten `workspace/database/property-management.sqlite` first.
   - Iterate distinct `content_sha256` digests **one blob at a time** (constant `O(1)` inodes, `<= 4 MiB` RAM): stream-decrypt via `epm-blob-proxy` + workspace KEK, authenticate header MAC + every GCM chunk + AAD, verify full plaintext SHA-256 and `size_bytes`, and stream the verified bytes directly into archive entry `workspace/files/managed/<content_sha256>`.
   - **Fail closed on any late error** (missing blob, corrupt chunk, KEK/proxy outage, disk error): immediately abort, unlink `<export_id>.epm-export.tmp`, and delete the detached SQLite snapshot in `scratch`, leaving zero partial published export and the live hosted source untouched.
7. Run a **streamed archive validation pass** (streaming decrypt of the temporary archive verifying header, manifest inventory, SQLite schema/data, and every entry's SHA-256/size in constant `O(1)` scratch space/inodes) and atomically publish the validated export artifact only after complete validation succeeds.

**Separate planned spreadsheet workflow.** [DATA-004](../../../active/DATA-004_DESIGN.md#6-capacity-and-cleanup) shares the host's admission budget for private encrypted export staging. Account for concurrent portable exports, retained CSV files, cleanup and control-store headroom before enabling it. CSV reads logical metadata only. It never fetches evidence bytes or writes artifacts into R2. Partial spreadsheet results have no effect on the full portable archive's all-or-nothing validation.

---

### Decision 5 — Deletion, Fenced Garbage Collection & Verified True Erasure

- **Active workspace (no physical delete):** Preserves `FILE-001` semantics (only owning `file_links` can be archived, revision `1 → 2`; blobs remain immutable).
- **Unsubscribing, cancellation, or downgrade:** **Never deletes files or blobs.** Subscription cancellation, access disablement, and workspace retirement/erasure remain strictly separate operations.
- **Fenced 7-day-grace uncommitted orphan sweep (`epm-evidence-gc`):**
  - Uses short-lived GC credentials (`ListObjectsV2`, `HeadObject`, `DeleteObject`, `DeleteObjects` ONLY) from `epm-r2-cred-issuer`.
  - **Durable two-phase publication commit fence (closes pause-past-expiry and proxy-restart TOCTOU):**
    - `epm-blob-proxy` and `epm-evidence-gc` coordinate through a **durable host-side SQLite reservation store** (`blob-reservations.sqlite`, persisted on host disk so all active and committing leases survive `epm-blob-proxy` restarts):
      1. **Pre-commit (`active`) lease:** Before publishing or verifying reuse of `(deployment_id, operator_id, content_sha256)`, `epm-blob-proxy` writes a durable `active` lease (`lease_id`, `expires_at`, `owner_container_instance_id`) in `blob-reservations.sqlite`.
      2. **In-transaction commit fence (`confirm_lease_for_commit`):** Inside the Operator's SQLite `IMMEDIATE` transaction (after the in-TX `file_command_operations` receipt recheck and **before `COMMIT`**), the Operator calls the local `AF_UNIX` RPC `epm-blob-proxy.confirm_lease_for_commit(lease_id, content_sha256)` (sub-millisecond host-local SQLite transaction, zero R2 network I/O):
         - If the lease expired, was fenced/deleted by GC, or the proxy is unreachable → returns `LEASE_EXPIRED` / unavailable, and the Operator **rolls back** the SQLite transaction fail-closed (guaranteeing a publisher that paused past lease expiry can **never** commit an `available` row pointing at a deleted object).
         - If still active and unfenced → `epm-blob-proxy` atomically transitions the lease state from `active` → **`committing`** in `blob-reservations.sqlite` and returns `OK`.
      3. **Post-commit release:** Only after SQLite `COMMIT` succeeds (making the digest visible in live `property-management.sqlite`) does the Operator call `release_lease(lease_id)`.
      4. **Non-expiring `committing` invariant:** A `committing` lease is **never cleared by wall-clock timeout** while its `owner_container_instance_id` / writer process is still alive — preventing GC from deleting a blob while a paused Operator is between `confirm_lease_for_commit` and SQLite `COMMIT`. A crashed `committing` lease may be cleared by GC **only** after verifying the owning container instance has stopped/restarted (confirming no paused `IMMEDIATE` transaction can still commit) and re-snapshotting live SQLite.
    - Before deleting any candidate orphan whose R2 `LastModified` age exceeds the configured grace period (default **7 days**), `epm-evidence-gc` **must**:
      1. Acquire the **exclusive deletion fence** on `(deployment_id, operator_id, content_sha256)` in `blob-reservations.sqlite` (succeeds only when zero non-expired `active` leases and zero `committing` leases exist for that digest; while held, any concurrent `confirm_lease_for_commit` or new reservation on that digest fails closed or waits).
      2. **Under the exclusive deletion fence**, validate the authoritative recovery state by reading BOTH `recovery.sqlite` (`evidence_ref_publication_state`, consistent read-only snapshot) AND `control/evidence-refs.json`:
         - Valid Ed25519 signature on `evidence-refs.json`;
         - Exact `(deployment_id, operator_id, workspace_id)` match across `host-inventory`, `recovery.sqlite`, and `evidence-refs.json`;
         - **`evidence-refs.json.inventory_generation == recovery.sqlite.committed_generation == recovery.sqlite.published_generation`** (rejects any valid older snapshot superseded by a newer committed generation, even if within `max_inventory_age`);
         - **`recovery.sqlite.reconciliation_required == 0`** (blocks GC after any control-store recovery until reconciled);
         - `published_at` within `max_inventory_age`, and zero unfinalized `pending_capture` or `in_flight_restore` entries.
         - **Fail-closed:** If ANY check fails (missing, unreadable, invalid signature, generation mismatch, `reconciliation_required == 1`, or stale), release the fence, **skip deletion completely for this operator**, and emit an ops alert.
      3. **Under the exclusive deletion fence**, verify the digest is absent from ALL three sources:
         - Live SQLite `file_records` / `file_content_locations` (consistent read-only snapshot);
         - Validated signed `evidence-refs.json` (`retained_point_refs ∪ pending_capture_refs ∪ in_flight_restore_refs ∪ prior_incarnation_refs`);
         - Any on-disk `prior-N` SQLite snapshot present under `workspace/`.
      4. **Hold the exclusive deletion fence through `DeleteObject` completion**, then release it. Any waiting or resumed publisher whose lease expired rolls back cleanly and performs a fresh create-only upload on retry.
- **True operator data-erasure / Day-7+ retirement cleanup:**
  - When an operator explicitly requests **data cleanup / erasure** (or completes explicit Day-7+ workspace retirement):
    1. **Resolve exact namespaces BEFORE modifying inventory or removing the assignment:** Read and persist `(deployment_id, operator_id, workspace_id, backup_prefix, evidence_prefix)` from `host-inventory` (`deployments/<deployment_id>/operators/<operator_id>/` for `epm-backups` and `deployments/<deployment_id>/operators/<operator_id>/blobs/` for `epm-evidence`). Refuse to proceed if any prefix is unresolved or fails strict deployment/operator validation.
    2. **Fence and drain:** Disable access, stop/fence the Operator container, remove its `epm-blob-proxy` / `epm-backup-proxy` principal binding, and drain all accepted writes, in-flight uploads, pending backup captures, and restores.
    3. **Request prefix-scoped erasure credentials** from `epm-r2-cred-issuer` for the exact resolved deployment-scoped prefixes on `epm-evidence` and `epm-backups`.
    4. **Delete all R2 objects** across full paginated listings under BOTH `deployments/<deployment_id>/operators/<operator_id>/blobs/` in `epm-evidence` AND `deployments/<deployment_id>/operators/<operator_id>/` in `epm-backups`.
    5. **Purge host storage:** Delete host `workspace` (including all `prior-N` incarnations), `control` (including `recovery.sqlite` / `evidence_keys` wrapped KEKs and `evidence-refs.json`), and `scratch` trees.
    6. **Post-delete verification:** Perform a fresh paginated `ListObjectsV2` on BOTH exact deployment-scoped prefixes (and verify local host trees are absent) and assert **0 remaining objects** before issuing any receipt.
    7. **Record tamper-evident erasure receipt:** Persist `cleanup_verified_at` / `erasure_verified_at` (with verified prefix names and `0` object counts, zero PII or file contents) in `host-inventory` and `admin_audit`.
- **Bucket Lock & GC/lifecycle tradeoffs (explicitly decided):**
  - **No hard Compliance-mode R2 Bucket Lock (WORM):** Compliance-mode locks prevent honoring immediate operator erasure requests. Instead, hot-path immutability is independently enforced by the **Create-Only Worker** + **read-only proxy R2 credentials** (`epm-r2-cred-issuer`), while deletion is restricted exclusively to the privileged fenced GC and erasure runners.
  - **Why durable two-phase `committing` leases instead of in-memory locks or pure wall-clock TTL leases:** In-memory proxy locks are lost across `epm-blob-proxy` restarts, and pure wall-clock leases leave a TOCTOU window if an Operator container pauses (CPU/GC stall) between uploading to R2 and committing SQLite — allowing GC to delete the object just before SQLite commits an `available` row pointing at it.
  - **Why unsubscribe never deletes blobs:** Prevents irreversible accidental evidence loss on billing lapse, pause, or plan downgrade; physical + cryptographic erasure is reserved strictly for explicit operator data-cleanup requests or explicit Day-7+ workspace retirement.

---

### Decision 6 — Replacement Hosted Policy Contract, Disk Headroom & Internal R2 Metrics

#### 6.1 Replacement Hosted Policy Contract (Retiring `50,000,000` Usable Bytes Cleanly)

Currently, `hosted_access/application/source_contracts.py:39` (`AdmittedFreePolicy.usable_bytes: Literal[50_000_000]`), `hosted_access/infrastructure/schema_store.py:31` (`DisabledAccessMetadata.usable_bytes: Literal[50_000_000]`), `hosted_access/infrastructure/source_lifecycle.py:46` (`FREE_V1_USABLE_BYTES = 50_000_000`), `admin.sqlite` (`storage_policies`, `operator_source_observations`), and `access.sqlite` (`access_meta`) require `usable_bytes = 50_000_000`. Hiding the UI meter without updating this contract leaves the 50 MB gate active, while merely dropping the field breaks schema validation.

**Decision:** Replace `AdmittedFreePolicy` across provisioning, `admin.sqlite`, `access.sqlite`, source admission, and recovery with one consistent **`AdmittedWorkspacePolicy`** contract *(note: subsequently generalized in `SUB-001` [`03a8bce1`] from `storage_policies` → `workspace_policies` and `quota_mode` → `storage_mode = Literal["unmetered_fair_use"]`, moving unit caps to explicit `max_units` per [workspace-subscriptions.md](workspace-subscriptions.md))*:
- Introduce explicit **`quota_mode`**: `Literal["unmetered_fair_use", "unit_limited"]` (Pilot 0 / `STORAGE-001` uses `"unmetered_fair_use"`; `"unit_limited"` is reserved for future unit-count pricing tiers).
- Change `usable_bytes` to nullable `Positive | None = None` across `storage_policies`, `access_meta`, `operator_source_observations`, `AdmittedWorkspacePolicy`, `DisabledAccessMetadata`, and `ApplyPolicy`:
  - Enforce via strict SQLite `CHECK` constraints in `admin.sqlite` and `access.sqlite`:
    `(quota_mode = 'unmetered_fair_use' AND usable_bytes IS NULL)` (eliminates any zombie `50_000_000` value).
  - When `quota_mode == "unmetered_fair_use"`, `hosted_access` skips logical-byte quota blocking on uploads and DB writes, relying instead on the host `ext4 prjquota` + SQLite safety ceiling and per-operator R2 rate limits.
  - `operator_source_observations` continues reporting internal `sqlite_usage_bytes` (even when `usable_bytes IS NULL`), paired with host-relayed R2 `dedup_bytes` / `object_count` for Admin diagnostics.
  - Provisioning (`bootstrap_free_v1_policy` → `bootstrap_free_unmetered_policy`), container startup (`source_lifecycle.py`), and `verify_restore_binding` all validate against `quota_mode = "unmetered_fair_use"` and `usable_bytes = None`.

#### 6.2 Internal SQLite-Only `ext4 prjquota` Ceilings, Reservations & Recovery Headroom

Moving evidence blobs to R2 retires `ext4 prjquota` as a customer-facing storage tier meter, but **`ext4 prjquota` is intentionally retained as a kernel-enforced host-disk safety fence** so runaway SQLite/WAL growth or concurrent upload staging in one workspace can never exhaust shared GCE host disk for neighboring operators. To guarantee that a large active SQLite DB + its 7-day `prior-N` copy + WAL growth never exhaust `workspace`, and that concurrent 100 MB video uploads never starve backup/restore staging in `scratch`:

- **Single-copy upload streaming:** Eliminate redundant on-disk upload spooling (`bounded_body()` + Starlette `UploadFile` + router temp file) so an in-flight upload holds **at most 1× payload size on disk in `scratch`** (plus `<= 4 MiB` in-memory crypto chunk buffers).
- **Right-sized flat `ext4 prjquota` profile (`r2-sqlite-v1`) with phase-separated incremental headroom reserves:**

  | `ext4 prjquota` tree | Before (Pilot 0 `H05.9`, 50 MB incl. blobs) | After `STORAGE-001` (`r2-sqlite-v1`, flat across all tiers) | Phase-Separated Allocation & Invariant |
  | --- | --- | --- | --- |
  | **`workspace`** | 185 MiB (`193,986,560` B) · `6,400` inodes | **1,024 MiB (1 GiB)** (`1,073,741,824` B) · `2,048` inodes | Soft SQLite alert at `256 MiB`; hard active SQLite write cap at **`320 MiB`**. Guarantees: live DB (`<= 320 MiB`, counted once) + simultaneous `incarnation-N` or 7-day `prior-N` (`<= 320 MiB`) + WAL/switch margin (`128 MiB`) = `<= 768 MiB <= 1,024 MiB` (`256 MiB` spare). Zero blob files. |
  | **`control`** | 17 MiB (`17,825,792` B) · `768` inodes | **64 MiB** (`67,108,864` B) · `768` inodes | `access.sqlite`, `recovery.sqlite` (incl. `evidence_keys` + `evidence_ref_publication_state`), signed `evidence-refs.json`, WAL, writer locks. |
  | **`scratch`** | 109 MiB (`114,294,784` B) · `3,328` inodes | **1,280 MiB (1.25 GiB)** (`1,342,177,280` B) · `1,024` inodes | Partitioned into two non-overlapping admission lanes: **`768 MiB` non-evictable recovery lane** (supports simultaneous `<= 320 MiB` encrypted SQLite backup archive + `<= 320 MiB` extracted decrypted SQLite snapshot + `128 MiB` validation margin; never usable by uploads) + **`512 MiB` upload staging pool** (max `4` concurrent uploads, max `2` concurrent 100 MB videos, reserved before accepting body bytes; excess fails fast with `429`/`503 Retry-After`). Portable exports stream evidence blobs to an independent host export spool outside `scratch` (Section 4.4). |
  | **Total / operator** | ~311 MiB · `10,496` inodes *(~3–4 GB on old 1 GB tier)* | **~2.31 GiB** (`2,368 MiB`) · `3,840` inodes | Flat for all tiers regardless of R2 volume (`~237 GB` host disk for 100 operators). |

- **Operation serialization & per-tree incremental restore preflight (no double-counting):**
  - Backup capture, restore, and portable export serialize on a per-operator maintenance lock so only one uses the `768 MiB` recovery lane at a time; uploads stay strictly bounded inside their separate `512 MiB` upload pool and pause only during the atomic restore incarnation switch.
  - **Restore preflight (calculated incrementally per tree and per phase, counting existing files once):**
    1. **`scratch` recovery-lane preflight (Phase 1 — download + extract + validate):**
       - `required_incremental_scratch = backup_archive_bytes + restored_db_bytes + 64 MiB` (at max cap: `320 + 320 + 64 = 704 MiB <= 768 MiB` reserved recovery lane, verified against actual `scratch` recovery-lane free bytes even while all `512 MiB` of the upload pool is occupied).
    2. **`workspace` preflight (Phase 2 — unpack into `incarnation-N` before displacing `active`):**
       - Existing `active` (and any retained `prior-N`) are **already included in `workspace_used_bytes`** and are counted once — never added again!
       - `required_incremental_workspace = restored_db_bytes + WAL_SWITCH_MARGIN (128 MiB)` (at max cap with `live = 320 MiB` and no `prior-N`: `workspace_used = 320 MiB`, `workspace_free = 704 MiB >= 320 + 128 = 448 MiB`).
       - If `workspace_free_bytes < required_incremental_workspace` (e.g., an unpurged `320 MiB` `prior-N` is still on disk alongside a `320 MiB` live DB), restore fails closed **before displacing live data** and instructs cleanup of the expired `prior-N` (only after verifying a valid off-host recovery point exists).
- **Where each limit is stored & configurability:**
  - **`ext4 prjquota` byte/inode ceilings (versioned profiles, NOT an unguarded flat file):**
    1. **Defaults:** Immutable versioned row in `admin.sqlite` → `capacity_profiles` (`r2-sqlite-v1`); new defaults register `r2-sqlite-v2` so `capacity_commitments` never drifts.
    2. **Per-operator enforcement:** `host-inventory` (`inventory.sqlite`) → `resource_bindings` (`*_byte_ceiling`, `*_inode_ceiling`), enforced in the kernel and drift-checked by `epm-host-guardian`. Individual SQLite-heavy operators can be raised via an audited Host Agent `resource_bindings` update.
  - **R2 hot-path policies (reloadable host config file `/etc/epm/blob-proxy-policy.json`):**
    - Stores upload/download rate limits, concurrency cap, category max file sizes (`50 MB` / `25 MB` / `100 MB`), orphan grace window (`7 days`), and internal R2 alert thresholds (`100 GB` / `500 GB`), with optional per-operator overrides. Reloadable without code deploys or schema changes.

#### 6.3 Internal Per-Operator R2 Storage, Boundary-Accurate Egress Metering & Budget Alerts

- **Boundary-accurate transfer metering (billable outbound vs. non-billable internal reads):**
  - Never conflate internal R2 reads with billable GCE outbound egress or skip cached responses. Meter four distinct transfer legs separately:
    1. **`gce_out_worker_upload_bytes` (billable GCE outbound):** Metered at `epm-blob-proxy` on actual HTTP ciphertext bytes transmitted to the Cloudflare Create-Only Evidence Worker (including encryption framing overhead and retries).
    2. **`gce_out_tunnel_download_bytes` (billable GCE outbound):** Metered at the Operator HTTP response / Caddy gateway boundary on **actual bytes written to the Cloudflare Tunnel** (including HTTP `Range` slices, container-cached responses that bypassed `epm-blob-proxy`, and partial/client-aborted transfers).
    3. **`gce_out_backup_upload_bytes` (billable GCE outbound):** Metered at `epm-backup-proxy` on actual bytes transmitted to `epm-backups`.
    4. **`r2_inbound_read_bytes` (non-billable internal/inbound read):** Metered separately at `epm-blob-proxy` on `GetObject` bytes pulled from R2 (e.g., restore verification scans, full-decrypt integrity checks, or `412` dedup verification). Because R2→GCE inbound traffic is `$0`, internal verification scans **never** contribute to outbound egress alerts or download throttles.
  - Also track per-operator `dedup_bytes`, `object_count`, `class_a_ops`, `class_b_ops`, `worker_requests`, and `worker_cpu_ms`, exported to GCP Cloud Monitoring / Admin internal diagnostics (never a user-facing billing meter).
- **Simple durable UTC daily rollups (right-sized for internal ops fair-use alerts):**
  - Because these thresholds are **internal ops fair-use warnings** (not customer billing meters), persist simple **UTC daily rollups** in a host-local SQLite store (`/srv/epm/data/host/metrics/transfer-metrics.sqlite`, WAL mode), keyed by `(utc_date, operator_id, transfer_leg)` and updated via atomic `INSERT ... ON CONFLICT DO UPDATE SET bytes = bytes + excluded.bytes` increments (flushed per completed transfer and periodically for long transfers).
  - Evaluate per-operator 30-day rolling outbound transfer as the **sum of the last 30 UTC calendar days** (`today` plus the prior `29` UTC days). Up to ~1 day of rolling-window boundary approximation is explicitly accepted to avoid unnecessary billing-grade delta ledgers, sliding-window splice queries, and crash-gap latching state machines.
  - If an active emitter fails to update its heartbeat for `> 1 hour`, emit a `telemetry_stale` ops warning (never zeroing historical buckets). Per-operator fair-use alerts clear automatically once the 30-day daily sum drops below threshold; removing any manually applied download throttle override always remains an explicit ops action.
- **Per-operator fair-use alert thresholds (config-file driven in `/etc/epm/blob-proxy-policy.json`):**
  - **Stored R2 volume (`dedup_bytes`):**
    - `>= 100 GB`: Soft ops warning (writes continue normally).
    - `>= 500 GB`: High-priority ops alert (manual fair-use review / operator outreach; never silently deletes data).
  - **Rolling 30-day billable outbound transfer (`gce_out_worker_upload_bytes + gce_out_tunnel_download_bytes`, 30-day UTC daily rollup sum):**
    - `>= 250 GiB / 30d` per operator: Soft ops warning (flags repeated-download or heavy-streaming traffic before egress spend spikes).
    - `>= 1,000 GiB / 30d` per operator: High-priority ops alert with explicit budget response (manual fair-use review and optional per-operator download rate/concurrency throttle via `/etc/epm/blob-proxy-policy.json` override; never deletes data).
- **Account-level monthly budget monitoring (gross spend before credits, including separately billed Cloudflare services):**
  - Because an entire cohort can exceed the monthly budget even when every individual operator stays below `250 GiB/30d` — and because a Google Cloud Billing Budget cannot observe separately billed Cloudflare charges (`Workers` + `R2`) — enforce **two complementary gross (before-credits) controls**:
    1. **GCP Cloud Billing Budgets & Alerts (gross spend before credits, reserving non-GCP spend):** Configure native GCP billing alerts on **gross spend before credits** at 80% and 100% of the **GCP sub-budget** (`authorized_envelope - non_gcp_reserve`, e.g., `$240` GCP sub-budget for Pilot 0 reserving `$10` for Cloudflare; `$275` GCP sub-budget for the `$300` 100-op growth envelope reserving `$25` for Cloudflare `$5` Workers + `~$20` R2).
    2. **Combined Admin account budget check & badge (GCP + Cloudflare gross spend):** Evaluate the full monthly spend envelope (`$250/mo` Pilot 0; `$300/mo` 100-op growth target) by combining **GCP gross spend before credits** (from GCP Billing export / MTD egress + baseline) **plus separately billed Cloudflare gross spend** (`$5.00` Workers Paid + R2 `ceil(total_GB)` storage bill + any R2/Worker overage), alerting and setting the Admin budget badge at **80%** and **100%** of the combined envelope (e.g., `$280.00` GCP + `$19.68` R2 + `$5.00` Workers = `$304.68` triggers the 100% `$300` alert even though GCP alone is `< $300`).
  - Pair with a lightweight Admin month-to-date diagnostic summing the current UTC month's daily rollups (`Leg 1 + Leg 2 + Leg 3`) and a periodic reconciliation against GCP Cloud Billing egress SKUs to catch gross metering drift.
- **Settings & Admin reporting:**
  - **Operator Settings:** Displays plan status (`Free pilot`), approved Pilot 0 disclosure + fair-use notice, backup protection freshness, and restore/export controls — **no** `50 MB` storage quota bar.
  - **Admin portal:** Displays internal SQLite bytes + R2 deduplicated blob bytes/object count + per-operator and account-level alert badges.
- **Metering alternatives considered and rejected:**
  - *Minute-exact 720-hour sliding-window delta ledgers with crash-gap latching:* Rejected as billing-grade engineering overhead disproportionate to internal ops fair-use warnings (`250 GiB` / `1,000 GiB`); 30-day UTC daily rollups keep the high-value 4-leg outbound-vs-inbound separation (so `$0` R2 restore scans never trigger outbound alerts) at a fraction of the implementation and test surface.
  - *Relying solely on a GCP Cloud Billing Budget set to the full `$250`/`$300` envelope (or net-of-credits spend):* Rejected because Google Cloud Budgets cannot see separately billed Cloudflare charges (`Workers` + `R2`) and credits can mask true run-rate overrun; reserving Cloudflare spend in the gross GCP sub-budget plus evaluating combined gross spend in Admin closes both blind spots.

---

### Decision 7 — Availability, Pre-I/O Idempotency, Upload Failure & AI Parity

- **Degraded-evidence state when R2 or `epm-blob-proxy` is unreachable:**
  - All SQLite business records remain **100% readable and writable**; attachment lists continue rendering from SQLite metadata.
  - Downloads/previews return **`503 Service Unavailable`** (`code: "file_provider_unavailable"`) with an inline **"Evidence temporarily unavailable — retry later"** notice (never triggering the workspace gate, never showing an empty list, and **never mutating `storage_state` to `missing`**).
- **Pre-I/O idempotency & retry order (`file_command_operations`):**
  1. Authenticate caller, enforce rate limits & upload scratch reservation, validate owning record via `FileLinkPolicyRegistry`, stream-validate (MIME/magic bytes/OOXML/category cap), and compute plaintext SHA-256 + canonical `request_fingerprint` locally.
  2. **Pre-I/O receipt check (BEFORE any `epm-blob-proxy`, Worker, R2, or KMS call):** Query `file_command_operations` by `idempotency_key` *(checked before external I/O so retries return the original committed receipt and payload mismatches return `409` even during a complete R2/`epm-blob-proxy`/KMS outage, rather than falsely failing with `503`)*:
     - Exact `request_fingerprint` match → **immediately return the original stored receipt** (succeeds even while R2/`epm-blob-proxy`/KMS is completely offline).
     - Different `request_fingerprint` → **immediately fail closed with `409 file_command_conflict`** (even while R2 is offline).
  3. Only if no committed receipt exists: acquire a durable `active` per-`(operator_id, content_sha256)` reservation lease from `epm-blob-proxy`, perform encrypted create-only upload (or cryptographically verified full-object reuse on existing blob / `412`), then open the SQLite `IMMEDIATE` transaction.
  4. **In-transaction receipt recheck & commit fence:** Inside the SQLite `IMMEDIATE` transaction, recheck `file_command_operations` by `idempotency_key` (returning the winning receipt on identical race, `409` on mismatch, discarding only local temp scratch, never deleting an R2 object). If inserting a new `file_content_locations` row, call `epm-blob-proxy.confirm_lease_for_commit(lease_id, content_sha256)` **before `COMMIT`** to transition the durable lease to `committing`; if the lease expired or was fenced by GC, roll back the transaction fail-closed so no `available` row can ever reference a deleted object.
  5. Release the `committing` lease after SQLite `COMMIT` succeeds (or release the `active` lease on abort).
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
  - **No blind `HEAD`-only reuse or partial-read promotion:** An upload may skip create-only `PUT` **only** when either:
    1. An already-committed `available` row with `integrity_check_state == 'verified'` (promoted only after a complete, uninterrupted full-object authenticated decrypt + SHA-256 verification — never a partial `Range` read) exists for `(workspace, content_sha256)` AND a live `HeadObject` check confirms the R2 object's `etag` (used strictly as an **opaque change detector**, not a content hash) still matches the recorded object metadata; OR
    2. On `412 Precondition Failed` (or when an uncommitted or `verification_pending` R2 object is encountered), the container **streams and decrypts the entire object (all `total_chunks`, authenticating header MAC + every GCM chunk + AAD under `evidence_keys`) and verifies full plaintext SHA-256 and `size_bytes`** before committing SQLite metadata. If verification fails (e.g., damaged or wrong-key orphan), reuse is rejected (`file_integrity_failed`) and never silently discards the operator's good upload.
  - **Cross-operator deduplication is explicitly rejected** (side-channel existence leak + breaks per-workspace encryption/erasure).
- **Local/demo mode stays first-class permanently:**
  - `FileContentStore` abstracts `FilesystemContentStore` (`storage_provider = 'local'`, `files/managed/<sha256>`) and `R2ProxyContentStore` (`storage_provider = 'r2'`, `deployments/<deployment_id>/operators/<operator_id>/blobs/<sha256>`).
- **Per-operator rate limiting (config-file driven in `/etc/epm/blob-proxy-policy.json`):**
  - Enforced at both the Operator API boundary and `epm-blob-proxy` (`SO_PEERCRED` UID), returning `429 Too Many Requests` with `Retry-After` and `code: "file_rate_limited"`:
    - Uploads: **30 / minute**, **300 / day**, **2 GB / day** ingress volume (tunable per operator override). *(Note: `2 GB/day` is intentionally sized to accommodate legitimate onboarding burst days — e.g., bulk move-in inspection uploads — while capping runaway scripts; sustained fair-use enforcement is handled by the `100 GB` / `500 GB` storage and `250 GiB` / `1,000 GiB` 30-day egress alerts in Decision 6.3.)*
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
- **Layer-by-layer alignment (exact registered routes):**
  1. **Cloudflare Tunnel + Caddy Gateway:** Permit `100,262,144` bytes **exclusively** on the two registered single-file multipart upload routes: **`POST /api/files`** (`files/api/router.py:143`) and **`POST /api/condition-observations/{observation_id}/evidence`** (`inspections/api/router.py:706–707`). Retain existing `50 MiB + 64 KiB` budget on `POST /api/intake/import` (unless separately expanded) and `SMALL_BODY` on all non-upload routes.
  2. **`hosted_access/api/request_body.py` & `managed_business.py`:** Introduce `HOSTED_UPLOAD_MAX_BODY_BYTES = 100_000_000 + 256 * 1024` specifically for `POST /api/files` and `POST /api/condition-observations/{observation_id}/evidence`; keep `POST /api/intake/import` and `SMALL_BODY` routes on their existing tighter limits; replace fixed 30s total `BODY_TIMEOUT_SECONDS` on upload routes with a **30s per-chunk stall/idle timeout** + **300s total upload timeout** so residential 100 MB uploads do not falsely `408`.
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
- **Scope rationale (why allowlist & 100 MB video stay in `STORAGE-001`):**
  - *Why the allowlist is not deferred:* Retiring the `50 MB` workspace storage quota (`unmetered_fair_use`) without blocking raw archives (`.zip`/`.7z`), executables, and active web content (`.svg`/`.html`) would create an immediate abuse and security gap upon cutover.
  - *Why `100 MB` video is included now:* Single-shot native Workers R2 binding `put()` handles max `95.37 MiB` encrypted video cleanly without multipart complexity, and aligning `MAX_FILE_BYTES`, single-copy upload streaming, and `scratch` sizing once avoids revisiting the upload pipeline twice.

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

## 5. Implementation Slices

1. **`STORAGE-001.1` — Credential Issuer, Create-Only Worker & Host Blob Proxy — Implemented & locally verified** ([checkpoint](storage-001-checkpoint.md); live GCP disposable-bucket run pending Worker deployment): `epm-r2-cred-issuer.service` (per-operator short-lived action-scoped R2 temp creds + operator-bound Worker write tokens, renewal & fail-closed expiry), Cloudflare Create-Only Evidence Worker (single-shot native R2 binding `put(onlyIf: { etagDoesNotMatch: "*" })`, zero S3 secrets), `epm-blob-proxy.service` (`SO_PEERCRED` deployment-scoped prefix confinement, per-digest reservation locks, KMS wrap/unwrap, config-driven rate limits & daily-rollup metrics emitter), plus local-test harness and live disposable-bucket permission qualification script.
2. **`STORAGE-001.2` — Durable CSE Store, Aligned Upload Budget, Verifier & Schema — Implemented & locally verified** ([checkpoint](storage-001-checkpoint.md)): `epm-evidence-cse-v1` container-side chunked `AES-256-GCM` store + `evidence_keys` persistence before first publication, single-copy `scratch` streaming + `512 MiB` upload reservation pool, aligned `100 MB + 256 KiB` hosted upload ingress/app budget, magic-byte + OOXML allowlist verifier + category limits, pre-I/O + in-TX idempotency check, `file_content_locations` `'r2'` schema & `workspace_audit` updates (preserving `FilesystemContentStore` unchanged for local/demo mode).
3. **`STORAGE-001.3` — Complete-R2 Backup Gate, Reference-Only Backups, Restore Verification & Detached Portable Export — Implemented & locally verified** ([checkpoint](storage-001-checkpoint.md)): Complete-R2 preflight gate (refusing workspaces with local-only files), reference-only backup capture + signed `evidence-refs.json` inventory (covering pending captures, retained points, in-flight restores, and `prior-N` incarnations), restore disk-headroom preflight + 4-state verification (`missing` / `verification_pending` / `quarantined` / transient outage), and detached portable export rewriting `'r2'` → `'local'`.
4. **`STORAGE-001.4` — Fenced GC, Verified True Erasure & Policy Contract / Quota Retirement — Implemented & locally verified** ([checkpoint](storage-001-checkpoint.md)): Implement `epm-evidence-gc` (durable two-phase commit-fenced 7-day-grace sweep using authoritative `evidence_ref_publication_state` + signed `evidence-refs.json` + live DB + `prior-N`) and verified deployment-scoped true-erasure workflow; replace `AdmittedFreePolicy` (`50_000_000`) with `AdmittedWorkspacePolicy` (`quota_mode = "unmetered_fair_use"`, `usable_bytes = NULL`) across provisioning, storage, admission, and recovery; qualify flat `r2-sqlite-v1` `ext4 prjquota` (`1 GiB / 64 MiB / 1.25 GiB`) under peak upload + near-cap backup/restore/rollback load; wire `100 GB` / `500 GB` internal alerts and combined GCP + Cloudflare gross budget checks.
5. **`STORAGE-001.5` — Operator/Admin UI, Disclosure & Live Qualification — Implemented & locally verified** ([checkpoint](storage-001-checkpoint.md); live GCP/Cloudflare rollout qualification pending Worker deployment): Settings disclosure/fair-use update, quota-bar removal, degraded/pending/missing/quarantined UX, bounded tab-scoped in-memory SPA preview cache, Range-backed audio/video playback, Admin internal SQLite/R2 & `/api/admin/storage-budget` diagnostics, and Playwright component verification.

---

## 6. Required Validation Test Matrix

| Area | Required Executable Proof |
| --- | --- |
| **Happy paths** | Local/demo filesystem upload/download/dedup unchanged; hosted upload of every allowed category through **both** `POST /api/files` and `POST /api/condition-observations/{observation_id}/evidence` (including exact `100,000,000`-byte video + multipart overhead through deployed Cloudflare Tunnel + Caddy ingress) encrypts `epm-evidence-cse-v1` in container, stores ciphertext via Create-Only Worker, verifies deduplication within workspace, streams decrypted downloads with `Range` + `Cache-Control: no-store` + `nosniff`; shared cross-implementation golden fixture uses three distinct 16-byte raw RFC 4122 big-endian UUIDs in `deployment_id`, `operator_id`, `workspace_id` order, asserts the complete 48-byte `context_binding`, verifies the trailing 32-byte `header_mac` within the frozen 144-byte binary header, and proves partial final chunk, 0-byte file, and cross-chunk `Range` outputs on a fresh independent reader; AI-attributed upload flows through identical `file_command_operations` path. |
| **Credential & overwrite isolation** | Disposable-bucket live qualification proving: (1) `epm-blob-proxy` per-operator R2 temp creds allow `GetObject`/`HeadObject` on that operator's prefix only and fail on another operator's prefix, `PutObject`, `DeleteObject`, and `ListObjectsV2`; (2) `epm-evidence-gc` per-operator R2 temp creds allow `ListObjectsV2`/`HeadObject`/`DeleteObject` on that operator's prefix only and fail on another operator's prefix, `PutObject`, and `GetObject`; (3) expired temp creds fail closed with zero parent-secret fallback; (4) per-operator Worker write token rejects mismatched `operator_id` keys (`403`), Worker returns `201` only when native `put(onlyIf)` returns a non-null `R2Object`, maps `null` explicitly to HTTP `412` and provider exceptions to `503`, and when an **existing invalid/corrupt object** is already at `key`, the upload receives `412` from the Worker/proxy, full-object cryptographic verification fails closed (`file_integrity_failed`), original object bytes remain untouched, and **zero SQLite metadata commits**; (5) cross-operator `SO_PEERCRED` prefix access denied (`BlobProxyDenied`). |
| **Invalid combinations & ingress caps** | Raw `.zip`/`.tar`/`.7z`/`.svg`/`.html`/`.exe` rejected (`415`/`422`); spoofed MIME (e.g., `.zip` renamed `.jpg`/`.pdf`) rejected by magic bytes; OOXML zip-bomb rejected; exact-limit succeeds and **one-byte-over** per category (`>50,000,000` B img/doc/audio, `>25,000,000` B email, `>100,000,000` B video) rejected (`413`) on **both** `POST /api/files` and `POST /api/condition-observations/{observation_id}/evidence` through deployed ingress while `POST /api/intake/import` and unrelated JSON routes retain their tighter limits; unlinked upload rejected by `FileLinkPolicyRegistry`; rate-limit breach returns `429` + `Retry-After`; wrong-key ciphertext, same-length corrupted ciphertext, or swapped `deployment_id`/`operator_id`/`content_sha256` AAD fails GCM auth (`file_integrity_failed`) and is never accepted for reuse; **good first `Range` with damaged final chunk** keeps `verification_pending` (never promotes on partial/cancelled read) and transitions to `quarantined` on full verification or final-chunk read. |
| **Idempotency & retry (including offline R2)** | With `epm-blob-proxy` completely **offline**: (a) identical same-key replay returns the exact original `file_command_operations` receipt (`200`/`201`, not `503`); (b) same-key altered payload returns `409 file_command_conflict` (not `503`). With R2 online: retry after transient `503` succeeds cleanly; concurrent conditional-write race (`412` loser) recovers and cryptographically verifies the winning `epm-evidence-cse-v1` envelope before committing; interrupted publish + fresh-container restore using only retained point and authorized KMS succeeds. |
| **Transaction rollback & GC race safety** | SQLite write failure after R2 publish leaves zero committed SQLite metadata, never deletes an existing deduplicated blob, preserves `OPS-001` draft with reselection prompt, and cleans local scratch temp files. **GC-vs-publisher race tests with an orphan >7 days old:** (a) publisher commits first under `confirm_lease_for_commit` → GC recheck under exclusive deletion fence aborts deletion; (b) publisher pauses past lease expiry → GC deletes object → resumed publisher enters TX, fails `confirm_lease_for_commit` (`LEASE_EXPIRED`), and rolls back cleanly (zero `available` row pointing at deleted object); (c) `epm-blob-proxy` restart preserves active/`committing` leases in `blob-reservations.sqlite`; (d) publisher paused in `committing` state cannot have its object deleted by GC before commit completes. **Authoritative inventory & rollback tests:** (e) valid older signed `evidence-refs.json` within `max_inventory_age` whose `inventory_generation` trails `recovery.sqlite.committed_generation` (or when `reconciliation_required == 1`) blocks GC deletion completely; (f) restore creates `prior-N` with unique blob reference, run >7-day GC sweep, roll back to `prior-N` and prove unique blob survived. |
| **Persistence, schema & policy retirement** | `file_content_locations` CHECK constraints accept only `'local'` or `'r2'` (rejecting `'s3'` or mixed locators); `AdmittedWorkspacePolicy` (`quota_mode = 'unmetered_fair_use'`, `usable_bytes IS NULL`) enforced across `admin.sqlite`, `access.sqlite`, provisioning, admission, and recovery; workspace **above 50 MB** restarts, writes, and restores cleanly while `ext4 prjquota` safety caps remain active; `python -m app.workspace_audit` validates local and hosted-R2 snapshots (reporting offline R2 checks skipped on DB-only runs); Admin cannot unwrap workspace KEK offline. |
| **Backup cutover, restore, export & erasure** | Reference-only backup **refuses** activation when even a single `'local'` attachment exists and leaves the last usable backup intact; restore preflights incremental `workspace` and `scratch` headroom separately (counting live DB once) before displacing live data; restore under `403`/timeout/`429`/`503` leaves `storage_state` unchanged (zero mass `missing` updates) while flagging `verification_pending`, confirmed `404` as `missing`, and wrong-key/corrupt ciphertext as `quarantined`; **streamed detached portable export** exceeding both `scratch` limits (`> 768 MiB` total evidence AND `> 1,200` distinct small files) rewrites `'r2'` → `'local'`, restores **completely offline** without proxy/KMS, leaves hosted source untouched, and cleans up all temporary export artifacts after an injected late failure; unsubscribe deletes zero blobs; **true erasure** deletes real `deployments/<deployment_id>/operators/<operator_id>/` keys in both `epm-evidence` and `epm-backups`, leaves a **neighboring deployment** (`deployments/<other_id>/operators/<operator_id>/`) untouched, verifies 0 objects on both prefixes, and records receipt. |
| **Capacity, headroom, metering & query-budget constraints** | Attachment list reads stay bounded single-query joins (zero per-file R2 `HEAD` on list views); restore reconciliation batches distinct `content_sha256` digests; single-copy upload streaming + `768 MiB` reserved recovery scratch + `512 MiB` upload pool qualifies near-cap **`320 MiB` live DB restoring a `320 MiB` backup** (plus backup and rollback) **while the `512 MiB` upload pool is fully occupied**; chunked streaming keeps peak container & proxy RAM `<= 8 MiB` per active 100 MB transfer; steady-state transfers incur zero KMS RPCs. **Metering & alert proofs:** (1) full restore verification scan with zero browser traffic records `0` `gce_out_tunnel_download_bytes` and triggers zero egress alerts/throttles; (2) repeated container-cached downloads increment `gce_out_tunnel_download_bytes` without proxy `GET`s; (3) UTC daily rollups persist cleanly across emitter restarts, sum the trailing 30 UTC calendar days (`today` + prior `29` days), fire and auto-clear both `250 GiB` and `1,000 GiB` ops alerts cleanly as old UTC days age out, and emit `telemetry_stale` when an emitter stops reporting for `> 1 hour`; (4) GCP Cloud Billing Budgets are configured on **gross spend before credits** with non-GCP Cloudflare spend reserved (`$240` GCP sub-budget for Pilot 0; `$275` for 100-op growth), and the combined Admin account budget check/badge fires at 100% on **`$280.00` gross GCP + `$19.68` R2 + `$5.00` Workers = `$304.68`** vs. the `$300.00` growth envelope even though GCP alone sits below `$300`. |


---

## 7. Cost Model (Before Credits, USD)

All estimates below are **gross before-credit unit-price estimates** (reference date: 2026-12-21, currency: USD), aligned with [PILOT_0_COST_AND_OPS_WORKSHEET.md](../../qualification/reports/PILOT_0_COST_AND_OPS_WORKSHEET.md) and [plans-and-budgets.md](plans-and-budgets.md).

**Unit & billing-rounding conventions:**
- **Cloudflare R2 storage** is billed in **whole decimal GB-months** (`1 GB = 10^9 B`), **rounded up (`ceil`)** to the next whole GB-month once per account scenario before subtracting the single `10 GB-mo` account free tier (`billed_units = max(0, ceil(total_GB) - 10)`). Deltas are computed from billed account totals; smoothed per-unit averages are labeled separately.
- **GCP Compute Engine persistent disk (`pd-balanced`)** is billed in **binary GiB-months** (`$0.10 / GiB-mo` at 730h/mo; `1 GiB = 2^30 B`).
- **GCP Compute Engine outbound internet egress** is billed in **binary GiB** (`1 GiB = 2^30 B`); all decimal transfer volumes are converted to exact billable `GiB` (`bytes / 2^30`) before applying volume bands.
- **Account-level free allowances** (R2 `10 GB-mo`, `1M` Class A, `10M` Class B; GCP Standard Tier `200 GiB/mo`; GCP Premium Tier `1 GiB/mo` Always Free) are applied **once** across the combined account workload (live evidence + nightly backups), never double-counted per subsystem.

### 7.1 Unit Price Reference (Current Baseline vs. 2027 Forward Run Rate)

| Component | Current Baseline (2026) | Forward Run Rate (2027+) | Notes & Billing Meters |
| --- | --- | --- | --- |
| **Cloudflare R2 Storage (`epm-evidence` + `epm-backups`)** | `$0.015 / GB-mo` *(10 GB-mo free; ceil rounded)* | `$0.0185 / GB-mo` *(10 GB-mo free; ceil rounded)* | Forward rate applies Jan 1, 2027 (new pay-as-you-go) / Mar 15, 2027 (existing). `$0.00` R2 egress. |
| **Cloudflare R2 Operations** | Class A: `$4.50 / M` *(1M free)*<br>Class B: `$0.36 / M` *(10M free)* | Same | Class A: `PutObject`, `ListObjectsV2`. Class B: `GetObject`, `HeadObject`. |
| **Cloudflare Create-Only Evidence Worker** | **Paid plan:** `$5.00 / mo` base<br>Includes **10M req** + **30M CPU-ms**<br>Overage: **`$0.30 / M req`** AND **`$0.02 / M CPU-ms`** | Same | Both meters billed independently. Free tier (`100k req/day`, 10 ms CPU/req) must NOT be assumed viable without validating peak daily invocations and CPU/invocation. |
| **GCP Cloud KMS (`operator-workspace-kek`)** | `$0.06 / key-mo` + `$0.03 / 10k ops` | Same | Reuses existing key (`$0.06/mo` already in Pilot 0 baseline); 30-min container KEK cache (`48` unwraps/op/day = `1,440` ops/op/mo). |
| **GCE Data Disk (`pd-balanced`, `us-west1`)** | `$0.10 / GiB-mo` | Same | Flat `r2-sqlite-v1` `prjquota` = `2,368 MiB = 2.3125 GiB` per operator (`1 GiB workspace` + `64 MiB control` + `1.25 GiB scratch` → `$0.2313/op/mo` amortized provisioned capacity). |
| **GCE Outbound Internet Egress (`us-west1` → North America)** | **Standard Tier:** `200 GiB` free, then `$0.085 / GiB` *(0..10,240 GiB)*, `$0.065` *(10..150 TiB)*, `$0.045` *(>150 TiB)*<br>**Premium Tier (default):** `1 GiB` free, then `$0.12 / GiB` *(up to `1,024 GiB`)*, `$0.11 / GiB` *(`1,024..10,240 GiB`)*, `$0.08 / GiB` *(> `10,240 GiB`)* | Same | Inbound to GCE is `$0` (browser→GCE uploads & R2→GCE downloads). Outbound GCE egress is billed on **three** shared legs: (1) GCE→Worker/R2 uploads, (2) GCE→Tunnel→Browser downloads, and (3) GCE→`epm-backups` nightly SQLite backups. |

### 7.2 Unified Per-Operator Monthly Workload Inputs (Single Source of Truth)

Every request count, CPU-ms figure, R2 operation count, and egress total in §7.3 is derived deterministically from this single per-operator monthly workload table:

- **Upload size bands & Class A ops (single-shot native R2 binding `put` for all files up to `100 MB`):**
  - Photos/PDFs/emails (`<= 50 MB`): **`3.0 MB` avg** → `1` Worker call + `1` R2 Class A op per unique upload.
  - Videos (`<= 100 MB`, max `95.37 MiB` ciphertext): **`80.0 MB` avg** → **`1` single-shot Worker call** + `1` R2 Class A op per unique video (no multipart needed in `STORAGE-001`).
  - Deduplication & retry factors: `5%` local SQLite dedup hit rate (skips Worker upload), `5%` transient upload retry overhead (`effective_upload_factor = 0.95 × 1.05 = 0.9975`), `5 ms` active CPU per Worker invocation, plus `30` nightly backups/op (`~4` Class A ops/backup = `120`) and `30` daily GC `ListObjectsV2`/op (`= 150` non-upload Class A ops/op/mo).
- **Downloads, caching, dedup checks & Class B ops (exact reproducible formula):**
  - `Downloads Served to Tunnel` counts **server-served downloads hitting the Operator container** (browser tab-scoped SPA cache hits generate `0` server requests and `0` R2 ops and are already excluded; optional container-side LRU cache hit rate is conservatively modeled at `0%`).
  - Each server-served download issues **`2.0` R2 Class B `GetObject` ops** (`1` `144-byte` header range fetch + `1` payload/range chunk fetch; subsequent scrubbing ranges on an open stream reuse the verified header at `1` `GetObject`, making `2.0` a conservative upper bound).
  - Uploads check **local SQLite first** (`file_content_locations`), never issuing an unconditional pre-upload R2 `HeadObject`:
    - Only the **`5%` local SQLite dedup hits** issue **`1` R2 `HeadObject`** (`0.05` Class B op / gross upload) to confirm `etag` continuity before skipping upload;
    - The **`95%` non-dedup uploads** go straight to the Create-Only Worker (`0` pre-upload `HEAD`);
    - Rare **`412` concurrent-race / orphan-recovery uploads** (modeled at **`0.5%`** of gross uploads) issue **`1` full R2 `GetObject`** (`0.005` Class B op / gross upload) to decrypt and verify the existing object.
  - Exact unrounded formula per operator/month:
    `Class B / op = (downloads × 2.0) + (gross_uploads × 0.055)` (steady state; on-demand restore verification scans are billed only when run).
    - Pilot 0 / Typical (`250` downloads, `50.5` gross uploads): `500 + 2.525 + 0.2525 = 502.7775` Class B ops/op/mo.
    - Heavy Media (`1,000` downloads, `205` gross uploads): `2,000 + 10.25 + 1.025 = 2,011.275` Class B ops/op/mo.

| Cohort Workload (Per Operator / Month) | Standard Uploads (`3 MB` avg) | Video Uploads (`80 MB` avg, single-shot) | Net Outgoing Upload (`MB` / op) | Server-Served Downloads (`MB` / op) | Derived Worker Calls / op | Derived R2 Class A / B per op *(unrounded → display)* | Steady-State Stored Evidence (`GB` / op) | Nightly Backup Archive (`MiB` / night) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Pilot 0 (10 ops)** | `50` (`150 MB`) | `0.5` (`40 MB`) | `189.52 MB` | `250 × 4 MB = 1,000 MB` | `50.4` (`252 CPU-ms`) | `200.4 A` / `502.8 B` | `1.0 GB` | `20 MiB` |
| **100 Ops — Typical (20 MiB DB)** | `50` (`150 MB`) | `0.5` (`40 MB`) | `189.52 MB` | `250 × 4 MB = 1,000 MB` | `50.4` (`252 CPU-ms`) | `200.4 A` / `502.8 B` | `2.0 GB` | `20 MiB` |
| **100 Ops — Typical (100 MiB DB)** | `50` (`150 MB`) | `0.5` (`40 MB`) | `189.52 MB` | `250 × 4 MB = 1,000 MB` | `50.4` (`252 CPU-ms`) | `200.4 A` / `502.8 B` | `2.0 GB` | `100 MiB` |
| **100 Ops — Heavy Media (100 MiB DB)** | `200` (`600 MB`) | `5.0` (`400 MB`) | `997.50 MB` | `1,000 × 5 MB = 5,000 MB` | `204.5` (`1,022 CPU-ms`) | `354.5 A` / `2,011.3 B` | `10.0 GB` | `100 MiB` |

**Derived monthly totals across all operators (computed from unrounded per-operator figures before rounding):**
- **Pilot 0 (10 ops):** `504` Worker req/mo (`17/day`, `2.5k CPU-ms`); `2,004` R2 Class A, `5,028` Class B; `11.90 GB = 11.08 GiB` evidence egress (`1.77 GiB` up + `9.31 GiB` down) + `5.86 GiB` backup egress = **`16.94 GiB`**.
- **100 Ops Typical:** `5,037` Worker req/mo (`168/day`, `25.2k CPU-ms`); `20,037` R2 Class A, `50,278` Class B; `118.95 GB = 110.78 GiB` evidence egress (`17.65 GiB` up + `93.13 GiB` down) + `58.59 GiB` (`20 MiB` DB) or `292.97 GiB` (`100 MiB` DB) backup egress.
- **100 Ops Heavy Media:** `20,449` Worker req/mo (`682/day`, `102.2k CPU-ms`); `35,449` R2 Class A, `201,128` Class B; `599.75 GB = 558.56 GiB` evidence egress (`92.90 GiB` up + `465.66 GiB` down) + `292.97 GiB` backup egress = **`851.53 GiB`**.
*(All cohorts stay at `<= 0.21%` of Workers Paid `10M` requests, `<= 0.35%` of `30M` CPU-ms [`102.2k / 30M = 0.341%`], `<= 3.6%` of R2 `1M` Class A ops, and `<= 2.1%` of `10M` Class B ops.)*

### 7.3 Monthly Combined Storage, Backup & Egress Cost by Scale

All scenarios apply Cloudflare's `ceil` GB-month rounding and account-level free allowances **once per account scenario** (assuming Premium Tier's `1 GiB` Always Free is already consumed by baseline host traffic):

| Line Item | Pilot 0<br>*(10 ops · 20 MiB DB)* | 100 Ops — Typical<br>*(20 MiB DB)* | 100 Ops — Typical<br>*(100 MiB DB)* | 100 Ops — Heavy Media<br>*(100 MiB DB)* |
| --- | ---: | ---: | ---: | ---: |
| **Stored R2 (`epm-evidence` + 7d `epm-backups`)** | `10.00 + 1.47 = 11.47 GB` (`ceil=12`, `2` billed) | `200.00 + 14.68 = 214.68 GB` (`ceil=215`, `205` billed) | `200.00 + 73.40 = 273.40 GB` (`ceil=274`, `264` billed) | `1,000.00 + 73.40 = 1,073.40 GB` (`ceil=1,074`, `1,064` billed) |
| **R2 Storage — Forward 2027 (`$0.0185`, ceil once)** | `$0.04` | `$3.79` | `$4.88` *(bk base `$1.18`)* | `$19.68` *(bk base `$1.18`)* |
| *R2 Storage — Current 2026 (`$0.015`, ceil once)* | *`$0.03`* | *`$3.08`* | *`$3.96`* *(bk base `$0.96`)* | *`$15.96`* *(bk base `$0.96`)* |
| *(Standalone evidence-only R2 @ `$0.0185` / `$0.015`)* | *`$0.00` / `$0.00`* | *`$3.52` / `$2.85`* | *`$3.52` / `$2.85`* | *`$18.32` / `$14.85`* |
| **R2 Class A & B Ops** | `$0.00` | `$0.00` | `$0.00` | `$0.00` |
| **Create-Only Worker (Paid: 10M req + 30M CPU-ms)** | `$5.00` | `$5.00` | `$5.00` | `$5.00` |
| **Cloud KMS Unwrap Ops** *(30-min cache)* | `$0.04` | `$0.43` | `$0.43` | `$0.43` |
| **GCE `pd-balanced` Data Disk (`$0.10/GiB-mo`)** | `$5.00` *(50 GiB)* | `$30.00` *(300 GiB)* | `$30.00` *(300 GiB)* | `$30.00` *(300 GiB)* |
| **Billable GCE Egress (`evidence + 30d backup`)** | `11.08 + 5.86 = 16.94 GiB` | `110.78 + 58.59 = 169.38 GiB` | `110.78 + 292.97 = 403.75 GiB` | `558.56 + 292.97 = 851.53 GiB` |
| **Combined GCE Egress — Standard (`200 GiB` free once)** | `$0.00` | `$0.00` | `$17.32` *(bk base `$7.90`)* | `$55.38` *(bk base `$7.90`)* |
| **Combined GCE Egress — Premium (NA, `1 GiB` prior)** | `$2.03` *(bk base `$0.70`)* | `$20.33` *(bk base `$7.03`)* | `$48.45` *(bk base `$35.16`)* | `$102.18` *(bk base `$35.16`)* |
| **Total Combined — Standard (Forward / Current)** | **`$10.08` / `$10.07`** | **`$39.22` / `$38.51`** | **`$57.63` / `$56.71`** | **`$110.49` / `$106.77`** |
| **Total Combined — Premium (Forward / Current)** | **`$12.11` / `$12.10`** | **`$59.55` / `$58.84`** | **`$88.76` / `$87.84`** | **`$157.29` / `$153.57`** |
| **Fully Allocated Avg / Op (Standard, Forward)** | **`$1.01 / op`** | **`$0.39 / op`** | **`$0.58 / op`** | **`$1.10 / op`** |
| **Fully Allocated Avg / Op (Premium, Forward)** | **`$1.21 / op`** | **`$0.60 / op`** | **`$0.89 / op`** | **`$1.57 / op`** |
| **Incremental Evidence-Only Cohort Total (`Combined − Backup Base`, /mo, Std / Prem, Forward)** *(excl. disk step)* | **`$5.08` / `$6.41`** *(+$0 disk)* | **`$9.13` / `$22.43`** *(+$25 disk for 50→300 GiB)* | **`$18.55` / `$22.42`** *(+$25 disk step)* | **`$71.41` / `$90.95`** *(+$25 disk step)* |
| *Sensitivity: Evidence-Only Std Egress if `200 GiB` allowance already exhausted* | *`$0.94` (`11.08 GiB`)* | *`$9.42` (`110.78 GiB`)* | *`$9.42` (`110.78 GiB`)* | *`$47.48` (`558.56 GiB`)* |

### 7.4 Fully Allocated Average vs. Discrete Marginal Next-Operator Cost & Pilot 0 Integration

- **Do not double-charge Pilot 0's existing 50 GiB disk:** [PILOT_0_COST_AND_OPS_WORKSHEET.md](../../qualification/reports/PILOT_0_COST_AND_OPS_WORKSHEET.md) already budgets the `50 GiB` data disk (`$5.00/mo`). Because `10 × 2.3125 GiB = 23.125 GiB` fits inside the existing `50 GiB` disk, adding `STORAGE-001` to Pilot 0 adds **`$5.08/mo` (Standard)** or **`$6.41/mo` (Premium)** in incremental forward spend (`$5.00` Worker + `$0.04` KMS + `$0.04` rounded R2 + `$0.00`/`$1.33` incremental egress).
- **Discrete bill delta of the next (+1) operator (with exact `ceil` R2 rounding and `GiB` disk pricing):**
  - **Operator #11 on Pilot 0 (`10 → 11` ops, within existing `50 GiB` disk & `200 GiB` Standard allowance):** Stored R2 increases from `11.47 GB` (`ceil=12`, `2` billed) to `12.61 GB` (`ceil=13`, `3` billed, crossing one whole billing unit: `+$0.02` forward R2), KMS `+$0.01` → **`+$0.03/mo` Standard** (`$10.08 → $10.11`) or **`+$0.24/mo` Premium** (`$12.11 → $12.35`, adding `1.69 GiB` combined egress).
  - **Operator #101 on Typical 100 MiB DB (`100 → 101` ops, allowances already exhausted):**
    - *Within existing `300 GiB` disk (no disk step):* Stored R2 `273.40 → 276.13 GB` (`264 → 267` billed units, `+$0.06` forward) + `4.04 GiB` combined egress (`+$0.34` Std / `+$0.48` Prem) + `+$0.01` KMS = **`+$0.41/mo` Standard** (`$57.63 → $58.04`) or **`+$0.55/mo` Premium** (`$88.76 → $89.31`). *(Evidence-only portion: `+$0.14/mo` Standard, `+$0.18/mo` Premium.)*
    - *Including amortized provisioned disk capacity (`2.3125 GiB × $0.10/GiB-mo = $0.2313/mo` smoothed; actual host disk expansion from `50 → 300 GiB` is a discrete **`+$25.00/mo`** step):* **`~$0.64/mo` Standard** (`~$0.78/mo` Premium) combined, or **`~$0.37/mo` Standard** (`~$0.41/mo` Premium) evidence-only.

### 7.5 Outlier Sensitivity (One-Pass vs. Multi-Band Repeated-Download Exposure) & Cost Levers

Upload rate limits (`2 GB/day`, sized to permit legitimate onboarding bursts while capping runaway scripts) bound *new stored volume*, not monthly download egress; sustained fair-use enforcement relies on the `100 GB` / `500 GB` storage and `250 GiB` / `1,000 GiB` 30-day egress alerts. Premium Tier deltas below apply exact GCP North America multi-band pricing (`Bill(prior + outlier) − Bill(prior)`, with `1 GiB` free, `1..1,024 GiB @ $0.12`, `1,024..10,240 GiB @ $0.11`, `>10,240 GiB @ $0.08`):

| Outlier Scenario (after `200 GiB` Standard allowance exhausted) | R2 Storage (Current `$0.015` / Forward `$0.0185`, whole GB-mo) | Outbound Transfer (`GiB`) | GCE Standard Delta (`$0.085/GiB`) | GCE Premium Delta (NA, `1 GiB` prior) | GCE Premium Delta (NA, `403.75 GiB` 100-op prior) | Operational Control |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| **100 GB stored — 1× full download (one-pass)** | `$1.50` / `$1.85` | `93.13 GiB` | `$7.92` | `$11.18` | `$11.18` | `100 GB` storage soft alert |
| **500 GB stored — 1× full download (one-pass)** | `$7.50` / `$9.25` | `465.66 GiB` | `$39.58` | `$55.88` | `$55.88` | `500 GB` storage + `250 GiB/30d` egress alerts |
| **500 GB stored — 10× full downloads in 1 month (repeated-download stress)** | `$7.50` / `$9.25` | `4,656.61 GiB` | **`$395.81`** | **`$522.46`** *(`1,023 @ $0.12 + 3,633.61 @ $0.11`)* | **`$518.43`** *(`620.25 @ $0.12 + 4,036.36 @ $0.11`)* | **`1,000 GiB/30d` egress alert + GCP Cloud Billing budget alert + manual fair-use review & per-operator download throttle** (Decision 6.3) |

- **Conditional Standard Network Tier lever:**
  - Quoted first-band North America egress rates differ by **29%** (`$0.085/GiB` Standard vs. `$0.12/GiB` Premium, before accounting for Standard Tier's `200 GiB/mo` allowance).
  - **Deployment prerequisites before counting Standard Tier savings:** Cloudflare Tunnel does *not* automatically set GCE outbound billing tier, and changing a GCE VM's external interface between Premium and Standard changes its ephemeral external IP address. Before claiming savings, ops must: (1) inspect the active GCE VM network interface tier and egress path; (2) verify zero external IP allowlist dependencies and test `cloudflared` tunnel reconnection cleanly after tier change; and (3) confirm the billed GCP SKU on the billing export.
- **Additional cost levers:** Tab-scoped SPA in-memory preview caching (Decision 8) eliminates repeat thumbnail downloads across views; at 500+ operators with heavy video streaming, migrating host VMs to a lower-egress host eliminates GCE egress with no protocol change.
