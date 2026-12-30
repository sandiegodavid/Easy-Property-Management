# Operator access, sessions and usage control

[Database schema master](overview.md) · [Shared conventions](overview.md)

Part of the schema master. Proposed hosted tables are design contracts, not claims of implemented schema. Executable definitions belong exclusively under `application/database/`; see [resource ownership](overview.md#required-schema-definition-location).

The [Hosted Live Architecture](../hosting/ARCHITECTURE.md#managed-identity--session-security-h03-updated-in-h061) defines accepted
[authentication state](#h03-authentication-state) below under D1–D16. H03 delivers
the complete current access-store structural baseline; H04 retains real policy/usage
population and growth-admission behavior. H03.2 delivers the current structural baseline; its initialization grants no authentication or usage authority.

In this guide: [Pilot 0 per-operator access store](#pilot-0-per-operator-access-store) · [`access_meta` — H03/H04](#access_meta--h03h04) · [`access_sessions` — H03](#access_sessions--h03) · [`access_receipts` — H03/H04](#access_receipts--h03h04) · [`access_audit` — H03](#access_audit--h03) · [`usage_state` — H04](#usage_state--h04) · [`usage_reservations` — H04](#usage_reservations--h04) · [`draft_leases` — H03 reuse existing unfinished-form fencing](#draft_leases--h03-reuse-existing-unfinished-form-fencing)

## Pilot 0 per-operator access store

```mermaid
erDiagram
    ACCESS_META
    USAGE_STATE
    USAGE_RESERVATIONS
    DRAFT_LEASES
    ACCESS_RECEIPTS o|--o{ ACCESS_AUDIT : operation_id
    ACCESS_SESSIONS o|--o| ACCESS_SESSIONS : renewed_from_session_id
    ACCESS_SESSIONS o|--o{ SOURCE_LOGIN_ATTEMPTS : renewal_session_id
    ACCESS_SESSIONS ||--o{ SOURCE_RECENT_CHALLENGES : session_id
```

`access_meta` and `usage_state` are standalone singleton tables (`id = 1`), and `usage_reservations` and `draft_leases` hold logical references with no local foreign keys.

### `access_meta` — H03/H04

Internal source authority only. Never expose this row or its storage representation
through Operator, Admin, Tenant or Owner portals, public APIs, downloadable reports
or portable business exports. No user-facing editor may modify it directly. Owning
services enforce and change it through validated application commands; authenticated
private control ports return only allowlisted observations/receipts. Portals receive
purpose-built safe projections such as access availability, maintenance status and
storage allowance, without internal fences, generations, binding IDs or identity-proof
metadata. Such projections report status; they never become access authority.

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `id` | `INTEGER` | No | — | Singleton row key. PK CHECK=1. |
| `deployment_id` | `ID` | No | — | Hosted deployment identity. |
| `operator_id` | `ID` | No | — | Operator identity; see table scope and relationship rules. UNIQUE. |
| `workspace_id` | `ID` | No | — | Stable business workspace identity. UNIQUE. |
| `binding_id` | `ID` | No | — | Registered resource binding identity. |
| `resource_generation` | `REV` | No | — | Generation distinguishing resource incarnations. |
| `claim_assignment_revision` | `REV` | Yes | — | H07.7 development. Positive assignment revision acknowledged by the source during claim and enable. Null before claim and for static bindings. |
| `issuer` | `REF` | No | — | Verified identity provider issuer. |
| `subject` | `TEXT` | Yes | — | Provider subject bound to the identity. |
| `email_key` | `TEXT` | No | — | Provider-qualified normalized email used for matching. |
| `effective_access` | `TEXT` | No | — | Verified source access state, independent of central desired state. (`disabled`, `enabled`). |
| `access_epoch` | `REV` | No | — | Access authority fence; stale operations must not override it. |
| `session_generation` | `REV` | No | — | Generation used to invalidate prior sessions. |
| `not_before` | `TIME` | No | — | Authentication validity boundary rejecting older proof. |
| `effective_policy_id` | `ID` | No | — | Verified applied policy; logical Admin-store reference. |
| `plan_code` | `CODE` | No | — | Applied plan code (`pilot`, `trial`, `starter`, `growth`, `professional`, `business`, `custom`). |
| `policy_version` | `POSITIVE` | No | — | Applied catalog policy version (> 0). |
| `max_units` | `POSITIVE` | Yes | — | Applied active-unit cap (`NULL` iff `plan_code = 'pilot'`, positive otherwise). |
| `max_members` | `POSITIVE` | No | — | Applied team seat cap (`>= 1`, Pilot = `1`; `SEC-002`). |
| `storage_mode` | `CODE` | No | — | Applied fair-use storage mode (`unmetered_fair_use`). |
| `usable_bytes` | `POSITIVE` | Yes | — | Reserved nullable byte allowance; CHECK enforces `NULL` when `storage_mode = 'unmetered_fair_use'`. |
| `subscription_lifecycle` | `CODE` | No | — | Applied subscription lifecycle (`active`, `trial`, `grace`, `expired`, `cancelled`). |
| `subscription_effective_at` | `TIME` | No | — | UTC epoch ms when the applied subscription assignment takes effect. |
| `subscription_expires_at` | `TIME` | Yes | — | Optional UTC epoch ms expiry; CHECK `> subscription_effective_at` when set. |
| `policy_revision` | `REV` | No | — | Applied policy revision. |
| `maintenance_operation_id` | `ID` | Yes | — | Operation owning the current maintenance gate, if any. |
| `restore_generation` | `REV` | No | — | Generation advanced for restored source authority. |
| `revision` | `REV` | No | — | Optimistic concurrency revision. |

Initialize disabled, subject null, admitted workspace policy (for example Pilot v1 under `unmetered_fair_use` with `usable_bytes IS NULL`), no session, epoch pinned
to the admitted registry assignment. Enable only with current readiness/off-host point,
verified claim and exact resource identity; compare source fence in the same transaction.
Subject rebinding invalidates generations. CHECK enabled requires subject and an admitted binding; freshness/readiness proofs
are service invariants checked under the source fence, not expressible as cross-store
SQL CHECKs. No account-expiry field or wall-clock auto-disable.
Policy references are logical; source checks command proof, never opens the Admin DB.

`effective_policy_id`, `plan_code`, `policy_version`, `max_units`, `storage_mode`,
`usable_bytes`, `subscription_lifecycle`, `subscription_effective_at`,
`subscription_expires_at`, and `policy_revision` are internal applied state,
not caller-editable entitlement fields. Change them only through the owning authenticated
`apply_policy` command with admitted policy/version, original operation identity,
current fences and verified application evidence. Browser requests cannot select an
arbitrary policy or allowance; a subscription request alone does not authorize application.
Reject stale/replayed conflicting changes and reconcile policy observations against
current Admin intent and protected host receipts rather than trusting a reported tier.

Independently enforce physical byte/inode ceilings through the privileged host boundary.
The Operator process must have no ability to modify project assignments, ceilings or
protected policy configuration. Editing local policy fields must not increase those
ceilings or authorize a paid benefit. Host changes resolve registered resources and
admitted control-plane authority, never a local field as their sole authorization.
Physical ceilings include qualified headroom and may exceed logical allowance; they
limit damage but do not prove exact logical subscription enforcement after a runtime
compromise. Unexpected policy/limit divergence requires an alert, investigation and
external containment when compromise is suspected, without deleting retained data.
H02/H04 must prove local-field tampering cannot increase host limits; later paid slices
must also prove it cannot grant externally controlled paid capabilities.

### `access_sessions` — H03

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `session_hash` | `HASH` | No | — | Hash of the session secret; no raw cookie is stored. PK. |
| `csrf_hash` | `HASH` | No | — | Hash of the CSRF secret. |
| `member_id` | `ID` | No | — | Authoritative workspace member owning this session. FK `workspace_members(member_id)` RESTRICT. Immutable. |
| `member_session_generation` | `REV` | No | — | Member-scoped session generation bound at issuance; invalidated independently of other members. Immutable. |
| `actor_subject` | `TEXT` | No | — | Verified identity subject owning the session. |
| `handoff_id` | `ID` | No | — | Central-login handoff identity. UNIQUE. |
| `generation` | `REV` | No | — | Session generation bound at issuance. |
| `access_epoch` | `REV` | No | — | Access authority fence; stale operations must not override it. |
| `issued_at` | `TIME` | No | — | Session issuance time. |
| `expires_at` | `TIME` | No | — | Expiry of this temporary capability/session/lease, not of the operator account. |
| `managed_valid_until` | `TIME` | No | — | Independent validity limit of managed authentication proof. |
| `last_seen_at` | `TIME` | No | — | Throttled last-observed session activity. |
| `revoked_at` | `TIME` | Yes | — | Explicit session revocation time. |

Indexes `(generation, revoked_at, expires_at)` and `(expires_at)`.
30-day maximum EPM remembered session; managed proof must remain independently valid
through supported refresh, never beyond its own validity. Hash-only cookie, do not
archive usable sessions. Bound each operator to 32 live sessions initially, with visible
old-device revocation; throttled last-seen updates avoid a DB write on every read.
No tenant/owner role enum yet: their grant/session extension belongs to portal tasks.

### `access_receipts` — H03/H04

Records the original result of an access or policy command together with its source
fence. It supports retry and Admin reconciliation without treating central intent
as proof that the Operator service applied the change.

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `operation_id` | `ID` | No | — | Original owning operation identity; see local FK or logical-reference rules. PK. |
| `idempotency_key` | `KEY` | Yes | — | Original source lifecycle command key. Unique within its receipt kind. Handoff operations use their verified operation IDs. |
| `request_hash` | `HASH` | No | — | Hash of the canonical consequential request parameters. |
| `kind` | `TEXT` | No | — | Typed operation/effect kind; see allowed values below. |
| `access_epoch` | `REV` | No | — | Access authority fence; stale operations must not override it. |
| `source_revision` | `REV` | No | — | Owning source revision recorded in the receipt. |
| `result_json` | `TEXT` | No | — | Bounded typed original operation result; excludes secrets. (typed <=16 KiB). |
| `recorded_at` | `TIME` | No | — | Time the record or event was persisted. |

CHECK kind IN (`initialize_binding`, `enable`, `disable`, `revoke_sessions`,
`rebind`, `claim`, `maintenance_fence`, `drain`, `restore_binding`, `apply_policy`,
`issue_session`, `refresh_session`, `revoke_session`, `create_member_invite`,
`revoke_member_invite`, `claim_member_invite`, `change_member_role`, `remove_member`,
`revoke_member_sessions`, `initiate_primary_transfer`, `cancel_primary_transfer`,
`decline_primary_transfer`, `complete_primary_transfer`, `stage_break_glass_notice`,
`veto_break_glass_transfer`, `break_glass_primary_transfer`).
Persist result/audit and owning access mutation atomically; use the receipt for retry
without returning a raw session token. Expired authority cannot be extended by replay.

### `access_audit` — H03

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `audit_id` | `ID` | No | — | Immutable audit event identity. PK. |
| `operation_id` | `ID` | Yes | — | Original owning operation identity; see local FK or logical-reference rules. |
| `action` | `TEXT` | No | — | Audited action code. |
| `actor_ref` | `REF` | No | — | Safe identity reference for the attributed actor. |
| `recorded_at` | `TIME` | No | — | Time the record or event was persisted. |
| `safe_facts_json` | `TEXT` | No | — | Bounded allowlisted non-secret audit facts. (<=8 KiB). |

indexes `(operation_id)` and `(recorded_at, audit_id)`.
No business source data in access audit; control backup may retain this audit separately.

### `usage_state` — H04

Stores the latest source-bound measurement of committed business database and retained
file usage. Admission combines this measurement with outstanding reservations; a stale
or missing measurement cannot be treated as an empty workspace.

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `id` | `INTEGER` | No | — | Singleton row key. PK CHECK=1. |
| `restored_units` | `COUNT` | Yes | — | Active units measured after the restore switch. |
| `restored_units_at` | `TIME` | Yes | — | Measurement time. Both restore fields must be present or both absent. |
| `overage_since` | `TIME` | Yes | — | Start of excess usage. Requires a restore measurement and cannot exceed its time (`ck_restored_units`). Used only while live usage exceeds the applied limit. |
| `business_revision` | `REF` | No | — | Captured/observed business source revision. |
| `committed_db_bytes` | `BYTES` | No | — | Committed non-freelist business database bytes, including indexes. |
| `retained_file_bytes` | `BYTES` | No | — | Retained managed blob bytes counted once per content identity. |
| `observed_at` | `TIME` | No | — | Time the state or usage was observed. |
| `measurement_version` | `REF` | No | — | Version of the logical storage measurement definition. |
| `revision` | `REV` | No | — | Optimistic concurrency revision. |

Total is derived, not another mutable column.
Count committed non-freelist business pages times page size, including indexes; count
retained managed blob bytes once per immutable content identity. Do not count the same
state again as WAL, backup or scratch. Missing/stale measurement is unknown, not zero.
H04 must reconcile this definition against exact source/store snapshots and physical
headroom; if proof fails, block growth rather than silently redefine the allowance.

### `usage_reservations` — H04

Reserves space before a potentially growing operation so concurrent requests cannot
spend the same remaining allowance. The reservation is settled against the owning
source result, including reconciliation after a crash or lost response.

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `reservation_id` | `ID` | No | — | Durable storage admission reservation identity. PK. |
| `operation_id` | `ID` | No | — | Original owning operation identity; see local FK or logical-reference rules. UNIQUE. |
| `request_hash` | `HASH` | No | — | Hash of the canonical consequential request parameters. |
| `reserved_bytes` | `BYTES` | No | — | Bytes reserved before the source operation. > 0. |
| `purpose` | `TEXT` | No | — | Typed reason for the storage reservation. |
| `source_epoch` | `REV` | No | — | Source authority epoch at reservation admission. |
| `state` | `TEXT` | No | — | Lifecycle state; see table-specific values and transition rules. (`held`, `committed`, `released`, `unknown`). |
| `created_at` | `TIME` | No | — | Creation time. |
| `updated_at` | `TIME` | No | — | Most recent update time. |
| `result_revision` | `REF` | Yes | — | Confirmed business result revision used to reconcile the reservation. |

Index `(state, created_at, reservation_id)`. Reservation admission is serialized against
usage+held/unknown reservations; unknown effects retain their allocation until source
reconciliation, not time-based release alone. Because stores cannot commit atomically,
reserve first, perform the source-owned command, reconcile its immutable result and
measurement, then settle reservation. Crashes may overreserve temporarily, never admit
extra growth on an assumed rollback. Operational headroom is bounded separately.

### `draft_leases` — H03 reuse existing unfinished-form fencing

Tracks temporary edit ownership of unfinished forms across sessions/devices; “lease”
here means an editing lock, not a rental contract. It stores ownership/fences, not
the form contents, and supports controlled takeover without silent conflicting edits.

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `record_id` | `ID` | No | — | Unfinished-form record whose edit ownership is fenced. PK. |
| `session_hash` | `HASH` | No | — | Hash of the session secret; no raw cookie is stored. |
| `lease_token_hash` | `HASH` | No | — | Hash of the edit-ownership lease secret. UNIQUE. |
| `access_epoch` | `REV` | No | — | Access authority fence; stale operations must not override it. |
| `restore_generation` | `REV` | No | — | Last source restore generation observed by the issuing session request. |
| `expires_at` | `TIME` | No | — | Expiry of this temporary capability/session/lease, not of the operator account. |
| `renewed_at` | `TIME` | No | — | Most recent edit-lease renewal time. |

Indexes cover `expires_at` and `session_hash`. No cascading foreign key connects
leases to business records. Advance the source fence to invalidate authority
without changing unfinished forms or unresolved attempts. Takeover requires
the current saved-form revision. No unfinished form content is stored here.

## H03 authentication state

<a id="proposed-h03-authentication-state"></a>

Status: H03.2 executable resources, validation, disabled binding and cleanup delivered
under `application/database/hosted-access-migrations/`. Runtime DDL is removed; no
legacy translation or authentication implementation is supplied.

### `source_login_attempts` — H03

Owns the destination browser challenge. Central verification alone cannot replace
proof that the same destination browser initiated the handoff.

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `attempt_id` | `ID` | No | — | PK; public non-secret correlation identity. |
| `browser_challenge_hash` | `HASH` | No | — | UNIQUE hash of a short-lived host-only challenge cookie. |
| `access_epoch` | `REV` | No | — | Source assignment fence captured at initiation. |
| `resource_generation` | `REV` | No | — | Exact source incarnation; stale binding cannot complete. |
| `return_path` | `TEXT` | No | — | Validated relative UI route <=1,000 characters; no external URL or raw capability. |
| `remembered` | `BOOLEAN` | No | — | Explicit user choice; not a token lifetime override. |
| `state` | `TEXT` | No | — | CHECK pending, redeeming, completed or expired. |
| `handoff_id` | `ID` | Yes | — | UNIQUE logical central handoff reference, not a cross-store FK. |
| `renewal_session_id` | `ID` | Yes | — | FK to the predecessor selected by the source cookie. Retained through expiry and cleanup reconciliation. |
| `invite_id` | `ID` | Yes | — | Optional FK `workspace_member_invites(invite_id)` binding workspace-origin `/auth/invite` login attempts (`SEC-002`). Immutable. |
| `continuation_id` | `ID` | Yes | — | Logical email continuation being paired; null for ordinary direct login. Public ID alone grants nothing. |
| `binding_assertion_hash` | `HASH` | Yes | — | Hash of the emitted one-use signed destination binding, created only after observing this attempt's local browser cookie. |
| `binding_expires_at` | `TIME` | Yes | — | Non-null with binding_assertion_hash; <=attempt expiry and <=emission time+five minutes. |
| `created_at` | `TIME` | No | — | Creation time. |
| `expires_at` | `TIME` | No | — | >created_at, at most fifteen minutes later. |
| `revision` | `REV` | No | — | One-use/CAS transition fence. |

Index `(state, expires_at, attempt_id)`. Completion requires the matching browser,
central Origin, handoff and current source scope/epoch/generation. Cross-device
completion creates a new local challenge and signed binding for a central-browser-bound
continuation; it never substitutes a public ID for the old cookie. The assertion
binds continuation, source attempt/challenge, registered target, epoch/generation,
one-use nonce and expiry; it travels by POST body, not URL. Central verifies it through
owning ports and pairs at most once. Failed/lost pairing cannot retarget a completed
attempt. Purge terminal attempts only after the minimum 24-hour hold and after owning
session/receipt reconciliation no longer requires them; unknown outcomes retain evidence.

### `source_recent_challenges` — H03

Stores a one-use challenge ID, the exact owning session FK and request hash, and
the creation, expiry and nullable consumption times. Challenges last at most
five minutes. Verification binds a fresh managed proof, the current local
session and its CSRF evidence, and the exact request hash. The sensitive action
consumes the challenge in its own source write transaction. Rollback leaves
the challenge available, and expiry cleanup preserves referenced sessions until
eligible challenges are removed.

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `challenge_id` | `ID` | No | — | One-use step-up challenge identity. PK. Immutable. |
| `session_id` | `ID` | No | — | Owning local session. FK `access_sessions(session_id)` RESTRICT. Immutable. |
| `request_hash` | `HASH` | No | — | Canonical hash of the exact sensitive request being confirmed. Immutable. |
| `created_at` | `TIME` | No | — | Challenge creation time. Immutable. |
| `expires_at` | `TIME` | No | — | `> created_at` and `<= created_at + 300000` (5-minute cap). Immutable. |
| `consumed_at` | `TIME` | Yes | — | Nullable consumption timestamp; when set, `created_at <= consumed_at < expires_at`. |

Indexes: `(expires_at)` and `(session_id, expires_at)`.

### H03 additions to `access_sessions`

| New column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `session_id` | `ID` | No | — | UNIQUE public revocation selector; never expose session_hash to a portal. |
| `managed_session_id` | `ID` | No | — | Logical central managed session reference, no cross-store FK. |
| `managed_observation_revision` | `REV` | No | — | Highest applied central proof/status revision. |
| `revocation_valid_until` | `TIME` | No | — | Signed current provider-status deadline; <=managed_valid_until. |
| `remembered_until` | `TIME` | No | — | Original <=30-day absolute lineage deadline, retained through renewal. |
| `remembered` | `BOOLEAN` | No | `false` | Original persistence choice retained through renewal. A remembered cookie remains a lineage selector until the absolute deadline. |
| `display_label` | `TEXT` | No | — | Coarse sanitized browser/device label <=120 characters, not trusted identity. |
| `renewed_from_session_id` | `ID` | Yes | — | UNIQUE FK access_sessions.session_id, ON DELETE RESTRICT; previous row replaced by this session, null for a new sign-in lineage. |

Session expiry <=remembered_until and <=managed_valid_until; admission additionally
requires current revocation freshness, source access/session generation/epoch and no
maintenance gate. Managed proof renewal requires fresh authentication and a newly
verified handoff for the same subject/scope/lineage. It always creates a new session
row/cookie/CSRF token, with renewed_from_session_id and the original remembered_until;
it does not refresh an old row in place. In one immediate transaction, check the
original receipt first, then current source fences/proof and the live cap, revoke the
prior row and commit the replacement/receipt/audit. Monotonic signed observations may
update revocation freshness, but cannot extend identity proof or resurrect a session.

A merely expired, unrevoked, generation/epoch-current row within remembered_until is
correlation only, never request authority. Its replacement needs a free live slot;
otherwise return session_limit_reached (409) and the fresh-auth revoke-old-device flow.
Replacing an active row frees that row's slot atomically. Revoked, stale-generation/
epoch/binding or absolute-expired rows cannot be renewed; a permitted fresh sign-in
starts a new lineage. Live-cap counting includes unrevoked/current rows with expires_at
> now even when provider-status freshness is temporarily stale. Serialize new issuance,
renewal and revocation under the source mutation gate/transaction; UNIQUE predecessor
prevents different handoffs replacing one old row twice. Recheck logout/fences before
commit; a stale proof cannot undo all-device logout.

Never emit an old or replacement bearer from a replayed receipt. If the new cookie
response is lost, keep its row/slot/result and require fresh sign-in to recover access.
Old cookie and edit leases immediately lose authority; explicit current-revision lease
reacquisition follows same-identity authentication and preserves form input. Retain
predecessor rows while referenced; reclaim expired replacement chains leaf-first only
after receipt/lineage holds retire, never through cascading deletion.

All-device logout invalidates the generation and existing edit leases.
Session lists use session_id/current marker/coarse label/last-seen only; no proof/fence,
provider cookie, hash or filesystem path is returned. Retain the existing 32-live-session
cap, with a fresh-authenticated bounded revoke-old-device flow before issuing at cap.

H03.1 seals `issue_session`, `refresh_session` and `revoke_session` in the closed source
receipt vocabulary above; H03.2 implements the executable baseline. Session issuance and its receipt/audit/attempt
completion commit together. UNIQUE handoff_id prevents a second source session on
retry; receipts contain safe references only, never raw cookies. Existing login-port
actions and generic source envelopes must agree on which owner issues each receipt.

### Draft and restoration constraints

Managed source leases bind the session hash, access epoch, and restore generation.
A revoked or expired session cannot renew a lease or commit through a stale editor.
Revocation and restore preserve unfinished forms and unresolved attempts. The
in-process mutation gate orders workspace commits against source-local revocation.
Each store retains its own transaction.

On a managed writer connection, a receipt guard matches the owning namespace
and operation key to the indexed durable attempt in the workspace. That attempt
identifies the edit lease required for the commit. A client-supplied form
identifier cannot override it. The guard is connection-local and is absent
from portable workspace backups.

## SEC-002 multi-user workspace membership tables

Status: Delivered in `access_0001_initial` (`SEC-002` Slice 1).

### `workspace_members` — SEC-002

Authoritative per-workspace membership table. Initial provisioned Primary sets
`member_id = access_meta.operator_id`; re-inviting a former member inserts a fresh
`member_id` row. Removed rows are never reactivated.

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `member_id` | `ID` | No | — | Canonical UUID primary key. Immutable. |
| `operator_id` | `ID` | No | — | Owning operator workspace ID. Immutable. |
| `issuer` | `REF` | No | — | Verified identity provider issuer alias. Immutable. |
| `subject` | `TEXT` | No | — | Verified provider subject (`1..1024` chars). Immutable. |
| `email_key` | `EMAIL` | No | — | Provider-qualified normalized email. Immutable. |
| `display_name` | `NAME` | No | — | Non-email safe label (`1..120` chars, no `@` or control/`<>` chars). |
| `role` | `CODE` | No | — | CHECK IN (`primary`, `administrator`, `editor`, `reader`). |
| `status` | `CODE` | No | — | CHECK IN (`active`, `removed`). |
| `session_generation` | `REV` | No | — | Monotonic member-scoped revocation generation. |
| `invited_by_member_id` | `ID` | Yes | — | FK `workspace_members(member_id)` RESTRICT; null for initial/break-glass Primary. Immutable. |
| `joined_at` | `TIME` | No | — | UTC epoch ms membership start. Immutable. |
| `removed_at` | `TIME` | Yes | — | Non-null iff `status = 'removed'` (`>= joined_at`). |
| `removed_by_member_id` | `ID` | Yes | — | FK `workspace_members(member_id)` RESTRICT; null while active or on Admin break-glass. |
| `revision` | `REV` | No | — | Optimistic concurrency revision (trigger requires `+1` per update). |

Partial UNIQUE indexes: `(operator_id, issuer, subject) WHERE status='active'`,
`(operator_id, email_key) WHERE status='active'`, and `(operator_id) WHERE role='primary' AND status='active'`.
Index: `(operator_id, status, member_id)`. Triggers enforce column immutability,
no-delete/no-replace retention, monotonic `revision`/`session_generation`, and make
`status = 'removed'` strictly terminal (forbidding any further updates or resurrection).

### `workspace_member_invites` — SEC-002

Single-use expiring team invitations (`token_hash` only; plaintext secrets never stored).

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `invite_id` | `ID` | No | — | PK. Immutable. |
| `operator_id` | `ID` | No | — | Owning operator workspace ID. Immutable. |
| `email_key` | `EMAIL` | No | — | Target normalized email. Immutable. |
| `initial_display_name` | `NAME` | Yes | — | Optional sanitized non-email display name. |
| `role` | `CODE` | No | — | CHECK IN (`administrator`, `editor`, `reader`). Immutable. |
| `token_hash` | `HASH` | No | — | UNIQUE SHA-256 hash of single-use invite token. Immutable. |
| `state` | `CODE` | No | — | CHECK IN (`pending`, `claimed`, `revoked`, `expired`). |
| `invited_by_member_id` | `ID` | No | — | FK `workspace_members(member_id)` RESTRICT. Immutable. |
| `claimed_member_id` | `ID` | Yes | — | FK `workspace_members(member_id)` RESTRICT; non-null iff `state = 'claimed'`. |
| `created_at` | `TIME` | No | — | Creation timestamp. Immutable. |
| `expires_at` | `TIME` | No | — | Expiry timestamp (`> created_at`). Immutable. |
| `claimed_at` | `TIME` | Yes | — | Claim timestamp; non-null iff `state = 'claimed'` (`created_at <= claimed_at < expires_at`). |
| `revoked_at` | `TIME` | Yes | — | Revocation timestamp; non-null iff `state = 'revoked'` (`>= created_at`). |
| `delivery_mode` | `CODE` | No | — | CHECK IN (`link_only`, `email_queued`, `email_sent`, `email_failed`). |
| `revision` | `REV` | No | — | Optimistic concurrency revision. |

Partial UNIQUE index: `(operator_id, email_key) WHERE state='pending'`.
Index: `(operator_id, state, expires_at)`. Triggers forbid mutating immutable columns,
updates from terminal states (`claimed`, `revoked`, `expired`), deletes, and replacement.

### `primary_transfer_requests` — SEC-002

Two-step step-up-gated Primary ownership transfer ledger.

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `transfer_id` | `ID` | No | — | PK. Immutable. |
| `operator_id` | `ID` | No | — | Owning operator workspace ID. Immutable. |
| `from_member_id` | `ID` | No | — | FK `workspace_members(member_id)` RESTRICT. Immutable. |
| `to_member_id` | `ID` | No | — | FK `workspace_members(member_id)` RESTRICT (`!= from_member_id`). Immutable. |
| `state` | `CODE` | No | — | CHECK IN (`pending`, `completed`, `cancelled`, `declined`, `expired`). |
| `initiated_challenge_id` | `ID` | No | — | FK `source_recent_challenges(challenge_id)` RESTRICT. Immutable. |
| `accepted_challenge_id` | `ID` | Yes | — | FK `source_recent_challenges(challenge_id)` RESTRICT; non-null iff `state = 'completed'`. |
| `created_at` | `TIME` | No | — | Creation timestamp. Immutable. |
| `expires_at` | `TIME` | No | — | Expiry timestamp (`> created_at`). Immutable. |
| `resolved_at` | `TIME` | Yes | — | Non-null iff `state != 'pending'` (`>= created_at`). |
| `revision` | `REV` | No | — | Optimistic concurrency revision. |

Partial UNIQUE index: `(operator_id) WHERE state='pending'`.
Indexes: `(operator_id, state, expires_at)`, `(initiated_challenge_id)`, and
`(accepted_challenge_id)`. Terminal states are immutable and rows are retained.

### `access_break_glass_notices` — SEC-002

Operator-side projection of an Admin-staged break-glass Primary transfer cooldown notice,
supporting the 7-day Primary veto path.

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `break_glass_id` | `ID` | No | — | PK (matches Admin `break_glass_primary_transfers.break_glass_id`). Immutable. |
| `operator_id` | `ID` | No | — | Owning operator workspace ID. Immutable. |
| `target_kind` | `CODE` | No | — | CHECK IN (`promote_admin`, `rebind_email`). Immutable. |
| `target_member_id` | `ID` | Yes | — | FK `workspace_members(member_id)` RESTRICT; non-null iff `target_kind = 'promote_admin'`. Immutable. |
| `cooldown_ends_at` | `TIME` | No | — | UTC epoch ms cooldown deadline (`>= created_at`). Immutable. |
| `state` | `CODE` | No | — | CHECK IN (`cooldown_pending`, `vetoed`, `executed`, `cancelled`). |
| `veto_challenge_id` | `ID` | Yes | — | FK `source_recent_challenges(challenge_id)` RESTRICT; non-null iff `state = 'vetoed'`. |
| `created_at` | `TIME` | No | — | Creation timestamp. Immutable. |
| `resolved_at` | `TIME` | Yes | — | Non-null iff `state != 'cooldown_pending'` (`>= created_at`). |
| `revision` | `REV` | No | — | Optimistic concurrency revision. |

Partial UNIQUE index: `(operator_id) WHERE state='cooldown_pending'`.
Indexes: `(operator_id, state, cooldown_ends_at)` and `(veto_challenge_id)`.
Terminal states are immutable and rows are retained.

### `export_admission_receipts` — DATA-004

Bounded 5-minute admission receipt persisted atomically in `access.sqlite` alongside consumption
of a one-use `source_recent_challenges` step-up challenge for `DATA-004` CSV export generation.
Enables idempotent cross-store recovery after a lost response without promising a cross-database
transaction. Excluded from portable workspace backups and cleaned after expiry.

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `receipt_id` | `ID` | No | — | PK. Immutable. |
| `operator_id` | `ID` | No | — | Owning operator workspace ID. Immutable. |
| `workspace_generation` | `REV` | No | — | `access_meta.restore_generation` bound at verification time. Immutable. |
| `member_id` | `ID` | No | — | FK `workspace_members(member_id)` RESTRICT. Immutable. |
| `session_id` | `ID` | No | — | FK `access_sessions(session_id)` RESTRICT. Immutable. |
| `access_epoch` | `REV` | No | — | Bound `access_meta.access_epoch`. Immutable. |
| `session_generation` | `REV` | No | — | Bound `access_meta.session_generation`. Immutable. |
| `member_session_generation` | `REV` | No | — | Bound `workspace_members.session_generation`. Immutable. |
| `challenge_id` | `ID` | No | — | UNIQUE FK `source_recent_challenges(challenge_id)` RESTRICT. Immutable. |
| `request_key_fingerprint` | `HASH` | No | — | Scoped SHA-256 fingerprint of the opaque request key. Immutable. |
| `selection_digest` | `HASH` | No | — | Frozen normalized `DATA-004` selection digest. Immutable. |
| `accepted_version` | `REF` | No | — | Accepted CSV contract format version (e.g. `1.0`). Immutable. |
| `verified_at` | `TIME` | No | — | Step-up verification timestamp. Immutable. |
| `expires_at` | `TIME` | No | — | Receipt validity deadline (`0 < expires_at - verified_at <= 300000`). Immutable. |
| `revoked_at` | `TIME` | Yes | — | Optional revocation timestamp (`>= verified_at`); once set, immutable. |

Partial UNIQUE index: `(operator_id, workspace_generation, member_id, request_key_fingerprint) WHERE revoked_at IS NULL`
(allowing fresh step-up verification to supersede an expired or revoked unadmitted receipt).
Indexes: `(expires_at)` and `(operator_id, member_id, session_id)`.

### `export_download_grants` — DATA-004

Narrow 5-minute session-bound download authorization grant for `DATA-004` CSV export archives,
minted either atomically with an `export_admission_receipts` row (same session only) or from a
fresh `export_csv_download` step-up challenge. Excluded from portable workspace backups.

| Column | Type | Nullable | Default | Description / column rules |
| --- | --- | --- | --- | --- |
| `grant_id` | `ID` | No | — | PK. Immutable. |
| `operator_id` | `ID` | No | — | Owning operator workspace ID. Immutable. |
| `workspace_generation` | `REV` | No | — | Bound workspace generation. Immutable. |
| `operation_id` | `ID` | Yes | — | Logical `exports.sqlite` operation ID (`NULL -> ID` once when linked from admission receipt). |
| `receipt_id` | `ID` | Yes | — | Optional FK `export_admission_receipts(receipt_id)` RESTRICT; at least one of `operation_id`/`receipt_id` must be non-null. |
| `challenge_id` | `ID` | No | — | UNIQUE FK `source_recent_challenges(challenge_id)` RESTRICT. Immutable. |
| `member_id` | `ID` | No | — | FK `workspace_members(member_id)` RESTRICT. Immutable. |
| `session_id` | `ID` | No | — | FK `access_sessions(session_id)` RESTRICT. Immutable. |
| `access_epoch` | `REV` | No | — | Bound `access_meta.access_epoch`. Immutable. |
| `session_generation` | `REV` | No | — | Bound `access_meta.session_generation`. Immutable. |
| `member_session_generation` | `REV` | No | — | Bound `workspace_members.session_generation`. Immutable. |
| `verified_at` | `TIME` | No | — | Verification timestamp. Immutable. |
| `expires_at` | `TIME` | No | — | Absolute grant expiry (`0 < expires_at - verified_at <= 300000`, capped at any reactivation deadline). Immutable. |
| `revoked_at` | `TIME` | Yes | — | Optional revocation timestamp (`>= verified_at`); once set, immutable. |

Indexes: `(operator_id, operation_id, member_id, session_id, expires_at)`, `(receipt_id)`, and `(expires_at)`.


