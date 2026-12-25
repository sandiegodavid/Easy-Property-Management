# SEC-002 — Multi-User Role-Based Workspace Access

Status: **Design proposed** (2026-12-24) · Design only (no code, DDL, or migration changes yet)

**Owning references:** [Feature Backlog (`SEC-002`)](../FEATURE_BACKLOG.md#later--cloud-extensions-identity-and-collaboration) · [Product Brief](../PRODUCT_BRIEF.md) · [Application Architecture](../ARCHITECTURE.md) · [Hosted Live Architecture](../hosting/ARCHITECTURE.md) · [Workspace Subscriptions](../hosting/design/mvp/workspace-subscriptions.md) · [R2 Evidence Storage (`STORAGE-001`)](../hosting/design/mvp/r2-evidence-storage.md) · [Operator Experience](../ui/operator-experience.md) · [Frontend Architecture](../ui/frontend-architecture.md) · [Database Schema Master](../database/overview.md)

---

## 1. Purpose & Design Boundary

`SEC-002` extends a hosted Stedana operator workspace (`<slug>.epmdemo.xyz`) from a single bound identity to **multiple role-based team members** sharing one portfolio (`Primary`, `Administrator`, `Editor`, `Reader`), with Primary ownership transfer, immediate server-side revocation, per-member audit attribution, and per-member UI state.

### Hard architectural boundaries preserved

1. **Hosted operator team only:** Applies exclusively to team members inside an operator workspace container (`<slug>.epmdemo.xyz`).
2. **Strict portal separation:** Tenant (`PORTAL-001`) and Client-Owner (`PORTAL-002`) portals remain completely separate surfaces with their own scoped grants and origins. Client-owners and tenants never enter the operator workspace via `SEC-002`.
3. **Standalone local mode untouched:** Standalone local mode remains single-user without sign-in. Local multi-user development and Playwright browser acceptance use an isolated **dev/test-only fixture harness** strictly excluded from production builds and runtimes.
4. **No weakening of hosted invariants:** Preserves per-workspace container + UID/GID isolation, single-writer SQLite WAL ownership, zero R2/KMS credentials in containers (`STORAGE-001`), host-only `__Host-` session cookies, no-Admin-offline-decrypt (`H05`), and the invariant that restoring business data never revives revoked memberships or sessions.
5. **Pilot 0 unchanged:** Pilot 0 remains single-operator to avoid Google Auth Platform's 100-user `Testing` allowlist bottleneck. `SEC-002` delivers after `HOSTED-001` (`H07`, `SUB-001`–`SUB-004`, and `STORAGE-001`) and independently of `PORTAL-001`/`PORTAL-002`.

---

## 2. Resolved Design Decisions (`D1`–`D20`)

Every foundational decision below was reviewed and confirmed before drafting this specification, including rejected alternatives for future reference.

| ID | Decision | Confirmed Choice | Rejected Alternatives & Rationale |
| --- | --- | --- | --- |
| **D1** | Environment & portal scope | Hosted operator-workspace team only (`<slug>.epmdemo.xyz`); strictly separate from `PORTAL-001`/`PORTAL-002`; standalone local stays no-login (isolated dev/test fixtures only). | Mixing client-owners into operator `Reader` leaks whole-portfolio records and internal notes; adding local accounts breaks standalone simplicity. |
| **D2** | Identity-to-workspace cardinality | **Many-to-many schema** (`workspace_members` keyed by `(operator_id, member_id)`), with **v1 admission enforcing at most 1 active workspace per verified identity**. | 1:1 singleton columns would force a disruptive rewrite later; implementing a full Central Login multi-workspace picker in v1 adds unneeded rollout complexity. |
| **D3** | Role taxonomy & extensibility | Fixed 4-tier hierarchy in v1 (`Primary`, `Administrator`, `Editor`, `Reader`) backed internally by an explicit `role -> frozenset[Capability]` registry. | Custom per-user RBAC matrices overcomplicate 1–50 unit landlords; hardcoded `if role == ...` checks impede adding `Accountant`/`Maintenance` roles in v2. |
| **D4** | Permission scope | **Portfolio-wide** in v1 (all properties/records in the workspace). | Per-property row-level filtering cuts across every directory, Home queue, Search group, Money report, Party, Provider, and File endpoint; external owner scoping belongs to `PORTAL-002`. |
| **D5** | Primary vs. Administrator authority | Only `Primary` adds/demotes/removes `Administrator`s (`Administrator` manages `Editor`/`Reader` and self-leave only). `Primary`-only: billing/plans/cancellation, backup restore & data erasure, full-workspace portable export. `Primary + Administrator`: AI config, integrations, portal grants, provider categories. | Allowing peer Admins to add/remove other Admins enables rogue lockout/backdoors; giving Admins restore or full-export custody weakens data-custody guarantees. |
| **D6** | Packaging & seat caps | No per-seat billing; governed by policy-configurable `max_members` on `AdmittedWorkspacePolicy` (e.g., default 5 standard paid tiers, 10 Business, configurable per plan). `active + pending` members count toward `max_members`. | Per-seat metering adds billing complexity to `SUB-009` misaligned with unit-count pricing; uncapped teams risk unbounded session/draft load on single-writer SQLite. |
| **D7** | Source of truth for membership | Operator `access.sqlite` is authoritative for workspace membership, invites, roles, and request-time enforcement. `admin.sqlite` holds a synced identity-to-workspace routing index via the private `SO_PEERCRED` relay (checked synchronously on invite/claim to enforce D2's v1 1-workspace limit). Initial Primary binding still originates from Admin provisioning/claim. | Making `admin.sqlite` authoritative couples every team edit/revocation to Admin uptime and places workspace staff roles inside platform Admin state. |
| **D8** | Primary transfer & lost-Primary recovery | **Normal transfer:** Two-step flow to an existing active `Administrator` (or any active member if no Admin exists), 72h TTL, recent-auth step-up on both sides, atomic swap demoting outgoing Primary to `Administrator`, cancellable before acceptance. **Lost Primary:** Audited Platform Admin break-glass (`admin_audit`, H06 D10 written consent + 7-day cooldown unless verified emergency) promoting an existing active `Administrator` (or rebinding Primary if none exists), preserving no-Admin-offline-decrypt. | Instant 1-step transfer risks accidental lockout if target lost access; direct transfer to an unverified new email conflates onboarding with custody; having no break-glass permanently strands a workspace if Primary loses their Google account. |
| **D9** | Invitation & enrollment | Single-use expiring invite link (7-day TTL, hashed `token_hash` never stored plaintext, bound to exact normalized `email_key` + role), copyable once in UI immediately, plus optional automatic email delivery once transactional mail (`H07`/`NOTIFY-001`) is active. | Email-delivery-only blocks invites when mail is disabled or quota-limited; reusable invite links break single-use security guarantees. |
| **D10** | Immediate revocation & role downgrade | Member removal immediately revokes all that member's rows in `access_sessions` and increments their per-member `session_generation` (0-second lag, independent of Firebase 5-min freshness). Role downgrade/upgrade keeps sessions alive while enforcing the new role immediately on every request (`403 insufficient_role` + UI capability refresh), paired with an explicit "Sign out all devices" control. | Waiting for Firebase 5-min revocation leaves a removed user active for minutes; forcing full re-login on benign role changes disrupts active read workflows unnecessarily. |
| **D11** | Audit attribution & portability | `audit_events.actor_reference` stores the acting member's stable canonical UUID (`member_id`, keeping UUID format; legacy single-operator rows remain valid). `property-management.sqlite` stores a non-secret, non-authoritative `workspace_member_profiles` display table (`member_id`, `display_name`, `archived_at` — zero emails, subjects, or roles). | Putting emails/subjects in business SQLite leaks auth PII into portable exports; resolving names solely from `access.sqlite` leaves raw UUIDs in exported/restored business DBs. |
| **D12** | Per-user vs. shared state & concurrency | Per-member `operator_preferences` (including `Reader`); private per-member `operator_recovery_records` drafts (50 active/member, 250 workspace ceiling; on removal, `active` drafts discarded while `outcome_unknown` handed off to Primary/Admin); per-member session cap (16 live sessions/member); existing optimistic `409` revision conflicts enriched with last-updating member's display name. | Shared drafts risk accidental cross-user overwrites; workspace-wide session caps let one member's tabs evict another member; CRDT/WebSocket locks violate single-writer simplicity. |
| **D13** | Restore & downgrade semantics | Workspace restore (`H05`) never reverts `access.sqlite` memberships or revives removed users/roles, revokes all other members' active sessions upon restore, and reconciles active members into restored `workspace_member_profiles`. Plan downgrade below active count grandfathers existing members and blocks new invites (`SUB-003` model); subscription expiry puts all members into `SUB-006` read-only with portable export Primary-only. | Auto-suspending/deleting members on downgrade causes surprise lockouts; reverting `access.sqlite` on restore violates H05 security invariants. |
| **D14** | Fine-grained `Reader` & `Editor` boundaries | `Reader`: reads all portfolio records, Audit History, Money Reports, individual attachments (`GET /api/files/...`), personal preferences/account, and read-only Team list (names & roles only, no emails/invite links); denied all writes, uploads, drafts, portable export, backup/restore, billing, AI/integrations. `Editor`: full operational read/write across all business domains (including lease execution/termination, financial voids/deposit settlements, archiving, file uploads/verification, AI/intake draft approval); Provider categories, AI/integrations, and portal grants stay `Primary + Administrator`. | Blocking `Reader` from record attachments makes lease/receipt review unusable; gating routine financial voids/settlements behind Admin bottlenecks day-to-day Editors. |
| **D15** | Task & issue ownership | Shared portfolio team queue in v1 (no `assigned_member_id` schema change yet; Audit History attributes creators/updaters). | Adding task assignment in v1 couples `SEC-002` to `tasks`, `maintenance`, and `DASH-001` Home query budgets prematurely; cleanly additive later. |
| **D16** | Member lifecycle invariants | Strict invariant: exactly 1 active `Primary` at all times. Non-Primary members may self-leave; Primary cannot leave/delete without transfer. Re-inviting a previously removed email creates a **fresh `member_id` row** (append-only security lifecycle). Display name initialized by inviter (or Google profile on claim) and editable by member or managing Primary/Admin. Max 1 pending invite per normalized `email_key` per workspace (reissue revokes prior atomically). | Reactivating a revoked `member_id` risks subtle session/draft resurrection; allowing duplicate pending invites complicates cap accounting and claim determinism. |
| **D17** | Platform Admin visibility | `admin.epmdemo.xyz` displays Primary identity, active/pending counts vs. `max_members`, and a read-only routing roster (`member_id`, `role`, `status`, `email_key`, `claimed_at`) synced via relay. Zero normal Admin team-role mutation controls; exposes only audited Primary Break-Glass Transfer (D8). | Hiding all non-Primary roster details impairs support/allowlist troubleshooting; granting Admin normal staff-edit buttons violates workspace autonomy. |
| **D18** | UI/UX & local dev harness | Hide unavailable write/admin actions for `Reader` with a subtle `Read-only (Reader)` header badge (+ server `403` defense in depth). Team management under **Settings → Team** (active members, pending invites, Primary Custody transfer/accept banner). Isolated dev/test-only role switcher fixture excluded from production builds. | Rendering disabled forms everywhere clutters read views and violates `operator-experience.md` ("No unsupported action is surfaced as available"). |
| **D19** | Backlog placement & sequencing | Pilot 0 stays single-operator; schedule `SEC-002` after `HOSTED-001` (`H07` + `SUB-001`–`SUB-004` + `STORAGE-001`) and independently of `PORTAL-001`/`PORTAL-002`. | Pulling into Pilot 0 hits Google OAuth's 100-user Testing allowlist; tying `SEC-002` to portals unnecessarily serializes independent workstreams. |
| **D20** | DDL implementation timing (greenfield deferral) | **Defer all `SEC-002` DDL** until `SEC-002` Slice 1 starts alongside its runtime work. Do not pre-add empty tables or unused `max_members` columns into `access_0001_initial.py`, `admin_0001_initial.py`, or `0001_initial_schema.py` ahead of implementation. | Pre-seeding all 3 stores early was evaluated and rejected on KISS/YAGNI grounds: `max_members` threads through 15+ `hosted_admin`/`hosted_access` files and tests (creating ongoing churn across `SUB-004`–`SUB-008`), while `workspace_member_invites` and `workspace_member_routing` have medium rework risk once `H07`/`NOTIFY-001` outbox and `PORTAL-001`/`002` routing finalize. See [Section 4](#4-store-ownership--schema-design) for the SQLite migration risk analysis. |

---

## 3. Role Taxonomy & Capability Matrix

Authorization is enforced strictly server-side through a single centralized capability map (`app/modules/hosted_access/domain/capabilities.py`), never scattered ad-hoc role string checks. Every FastAPI route declares its required capability dependency; standalone local mode binds a `StandaloneFullCapabilityActor` returning all local capabilities without authentication.

### 3.1 Built-in Roles (v1) & v2 Extension Path

- **`primary`**: Workspace owner and custodian. Exactly one active `primary` row exists per active workspace at all times.
- **`administrator`**: Trusted operational deputy who manages day-to-day workspace settings and `editor`/`reader` staff.
- **`editor`**: Day-to-day property manager with full business read/write authority.
- **`reader`**: Read-only reviewer (e.g., passive co-investor, advisor, auditor).

*v2 extensibility:* Adding domain-scoped roles (`accountant`, `maintenance`) later requires adding new enum values and capability-set entries (e.g., `finance.write` without `leases.write`) with zero router or session-plumbing rewrites.

### 3.2 Complete Capability Matrix

| Capability Domain | Action / Endpoint Family | `primary` | `administrator` | `editor` | `reader` |
| --- | --- | :---: | :---: | :---: | :---: |
| **Business Reads** | `portfolio.read`, `leases.read`, `finance.read`, `maintenance.read`, `inspections.read`, `tasks.read`, `communications.read`, `owners.read`, `providers.read`, `reports.read`, `home.read`, `search.read`, `audit.read` | ✅ | ✅ | ✅ | ✅ |
| **Individual Evidence** | `files.read` (`GET /api/files/{id}`, `Range` streaming, preview cache) | ✅ | ✅ | ✅ | ✅ |
| **Business Writes** | Create/edit/archive properties, spaces, parties, tenants, providers; execute/renew/terminate leases; record/void rent, late fees, expenses, checks, deposits & settlements; inspections; maintenance issues/quotes/journals; owner reports & concerns; tasks; communications; coverage reviews | ✅ | ✅ | ✅ | ❌ (`403`) |
| **Evidence Writes** | `files.write` (upload, link, archive link, trigger pending integrity verification batch) | ✅ | ✅ | ✅ | ❌ (`403`) |
| **AI & Intake Draft Review** | `ai.review` (review, edit, approve, or dismiss AI/intake proposals through owning domain commands) | ✅ | ✅ | ✅ | ❌ (`403`) |
| **Personal State** | `preferences.self.write` (own theme & nav order), `sessions.self.manage` (view/revoke own sessions), `profile.self.write` (edit own display name), `team.self.leave` (non-Primary self-removal) | ✅ *(except self-leave)* | ✅ | ✅ | ✅ |
| **Unfinished Drafts** | `recovery.self.write` (save/edit/prepare/reconcile/discard own incomplete forms) | ✅ | ✅ | ✅ | ❌ (`403`) |
| **Orphaned `outcome_unknown` Recovery** | `recovery.orphaned.reconcile` (inspect & reconcile stuck `outcome_unknown` records left by removed members) | ✅ | ✅ | ❌ | ❌ |
| **Operational Settings** | `settings.provider_categories.write` (`VEND-CAT-001`), `settings.ai_config.write` (`AI-GOV-001` config/pause), `settings.integrations.write` (future mailbox/SMS/assistant setup), `portals.grants.manage` (future `PORTAL-001`/`002` grants) | ✅ | ✅ | ❌ | ❌ |
| **Team Roster Read** | `team.read_summary` (names & roles only) | ✅ | ✅ | ✅ | ✅ |
| **Team Roster Full Read** | `team.read_details` (emails, pending invites, last active, seat cap status) | ✅ | ✅ | ❌ | ❌ |
| **Manage `Editor` / `Reader`** | `team.manage_standard` (invite, change between `editor`↔`reader`, revoke invite, edit display name, sign out all devices, remove) | ✅ | ✅ | ❌ | ❌ |
| **Manage `Administrator`** | `team.manage_admin` (invite as `administrator`, promote/demote `administrator`, sign out all devices, remove `administrator`) | ✅ | ❌ (`403`) | ❌ | ❌ |
| **Primary Custody** | `workspace.primary.transfer` (initiate/cancel Primary transfer), `workspace.primary.accept` (only when caller is the named pending transferee) | ✅ *(initiate/cancel)* | ✅ *(accept only if named)* | ✅ *(accept only if named)* | ✅ *(accept only if named)* |
| **Workspace Protection & Billing** | `workspace.subscription.manage` (view/request plan changes, cancellation), `workspace.recovery.restore` (view backup points, preview & execute restore with step-up), `workspace.export.full` (full-workspace portable export), `workspace.erasure.request` (`STORAGE-001` true erasure) | ✅ | ❌ (`403`) | ❌ | ❌ |

> **AI triage & proposal parity:** AI drafts and external assistant proposals continue executing strictly through the owning domain command endpoints (`AI-GOV-001` / `INGEST-002`). A `reader` cannot approve or trigger any AI-assisted write; every approved proposal records the approving member's `member_id` as the authoritative `audit_events.actor_reference`.

---

## 4. Store Ownership & Schema Design

No DDL or Alembic migrations are created in this design phase. When `SEC-002` Slice 1 begins, executable DDL will be authored in `application/database/` (`access_0001_initial.py`, `admin_0001_initial.py`, and `0001_initial_schema.py` if still greenfield, or forward-only Alembic revisions under the accepted H10 SQLite upgrade workflow if post-greenfield) together with matching updates to `docs/database/`, `schema_validation.py`, and `workspace_audit.py`.

> **Why `SEC-002` DDL is intentionally deferred (D20 — KISS / YAGNI):**
> Adding empty `SEC-002` tables and columns early during the greenfield phase was evaluated against the live baselines (`access_0001_initial.py`, `admin_0001_initial.py`, `0001_initial_schema.py`) and intentionally deferred for four reasons:
>
> 1. **High premature coupling in control stores:** Threading `max_members` across `workspace_policies`, `workspace_subscriptions`, `access_meta`, `AdmittedWorkspacePolicy`, `policy_bootstrap.py`, `policy_dispatch.py`, and `workspace_audit.py` mirrors `max_units` (~15+ runtime files plus test suites) and would impose continuous maintenance drag on upcoming `SUB-004`–`SUB-008` slices before any multi-user code exists.
> 2. **Upstream workflow evolution risk:** `workspace_member_invites` and `workspace_member_routing` depend on `H07`/`NOTIFY-001` invitation outbox/delivery patterns and may share routing conventions with `PORTAL-001`/`002`; freezing unused control-store columns early risks speculative rework.
> 3. **Greenfield window remains open:** Per project policy, the codebase remains greenfield through AI triage delivery, so deferring does not forfeit greenfield flexibility.
> 4. **Low post-greenfield SQLite migration cost:** Even after forward-only Alembic migrations begin (`H10`), creating new tables (`workspace_members`, `workspace_member_invites`, `primary_transfer_requests`, `workspace_member_routing`, `workspace_member_profiles`) and adding nullable columns (`operator_recovery_records.owner_member_id`, `access_sessions.member_id`) are trivial, zero-rebuild SQLite migrations. The only table-rebuild migration if `SEC-002` lands post-greenfield is widening the single-row `operator_preferences.id` `CHECK` constraint (a tiny, low-row-count table).

### 4.1 Operator `access.sqlite` (Authoritative Workspace Membership Store)

`access.sqlite` moves from single-subject `access_meta` ownership to explicit per-member tables while preserving `access_meta` as the singleton workspace binding/policy/epoch anchor.

#### 1. `access_meta` (updated columns)
- Add `max_members INTEGER NULL` (applied from `AdmittedWorkspacePolicy`: `NULL` only for unlimited/special custom if permitted, or positive integer e.g. `5` / `10`; Pilot 0 defaults to `1` so Pilot 0 remains single-operator).
- Retain `operator_id`, `workspace_id`, `binding_id`, `resource_generation`, `access_epoch`, `effective_access`, `policy_revision`, `restore_generation`, and workspace-level `session_generation` (for workspace-wide emergency kill-switch / disable).
- Deprecate singleton `subject` / `email_key` as runtime authorization sources: **all runtime authentication and authorization resolve through `workspace_members`** (keeping `primary_member_id` as a non-null FK/reference once claimed, or querying the unique active `primary` row).

#### 2. `workspace_members` (new table — authoritative membership)
| Column | Type | Constraints / Notes |
| --- | --- | --- |
| `member_id` | `ID` (UUID) | PK. Immutable canonical identity used in `audit_events.actor_reference` and `workspace_member_profiles`. |
| `operator_id` | `ID` | NOT NULL (matches `access_meta.operator_id`). |
| `issuer` | `REF` | NOT NULL (verified realm alias, e.g. `identity-epmdemo-v1`). |
| `subject` | `TEXT` | NOT NULL (verified provider subject, e.g. Firebase UID). |
| `email_key` | `TEXT` | NOT NULL (provider-qualified normalized email). |
| `display_name` | `TEXT` | NOT NULL (1..120 chars; non-empty trimmed UTF-8). |
| `role` | `TEXT` | NOT NULL; `CHECK (role IN ('primary', 'administrator', 'editor', 'reader'))`. |
| `status` | `TEXT` | NOT NULL; `CHECK (status IN ('active', 'removed'))`. |
| `session_generation` | `REV` | NOT NULL, starts at `1`. Incremented on removal or "Sign out all devices". |
| `invited_by_member_id` | `ID` | Nullable (`NULL` for initial provisioned Primary or break-glass Primary). |
| `joined_at` | `TIME` | NOT NULL (UTC epoch ms). |
| `removed_at` | `TIME` | Nullable (`CHECK ((status = 'active') = (removed_at IS NULL))`). |
| `removed_by_member_id` | `ID` | Nullable (self-ID on self-leave; `NULL` on Admin break-glass). |
| `revision` | `REV` | NOT NULL, starts at `1` (optimistic concurrency). |

**Key SQLite constraints & partial unique indexes:**
- `UNIQUE (operator_id, issuer, subject) WHERE status = 'active'` — prevents duplicate active bindings for the same identity in one workspace while allowing re-invite after removal with a fresh `member_id` (D16).
- `UNIQUE (operator_id, email_key) WHERE status = 'active'` — prevents duplicate active email bindings in one workspace.
- `UNIQUE (operator_id) WHERE role = 'primary' AND status = 'active'` — enforces **at most one active `primary`** at the DB layer (service transactions enforce **exactly one active `primary`** on every active workspace).

#### 3. `workspace_member_invites` (new table — single-use team invitations)
| Column | Type | Constraints / Notes |
| --- | --- | --- |
| `invite_id` | `ID` | PK. |
| `operator_id` | `ID` | NOT NULL. |
| `email_key` | `TEXT` | NOT NULL (provider-qualified normalized email). |
| `initial_display_name` | `TEXT` | Nullable (optional inviter-provided label). |
| `role` | `TEXT` | NOT NULL; `CHECK (role IN ('administrator', 'editor', 'reader'))` (`primary` cannot be directly invited via team invite). |
| `token_hash` | `HASH` | NOT NULL, UNIQUE (SHA-256 of high-entropy single-use invite secret; plaintext never stored). |
| `state` | `TEXT` | NOT NULL; `CHECK (state IN ('pending', 'claimed', 'revoked', 'expired'))`. |
| `invited_by_member_id` | `ID` | NOT NULL, FK `workspace_members(member_id)`. |
| `claimed_member_id` | `ID` | Nullable, FK `workspace_members(member_id)`. |
| `created_at` | `TIME` | NOT NULL. |
| `expires_at` | `TIME` | NOT NULL (`created_at + 7 days`). |
| `claimed_at` | `TIME` | Nullable. |
| `revoked_at` | `TIME` | Nullable. |
| `delivery_mode` | `TEXT` | NOT NULL; `CHECK (delivery_mode IN ('link_only', 'email_queued', 'email_sent', 'email_failed'))`. |
| `revision` | `REV` | NOT NULL. |

**Key partial unique index:**
- `UNIQUE (operator_id, email_key) WHERE state = 'pending'` — guarantees at most one live pending invite per normalized email per workspace (D16).

#### 4. `primary_transfer_requests` (new table — two-step Primary custody transfer)
| Column | Type | Constraints / Notes |
| --- | --- | --- |
| `transfer_id` | `ID` | PK. |
| `operator_id` | `ID` | NOT NULL. |
| `from_member_id` | `ID` | NOT NULL, FK `workspace_members(member_id)`. |
| `to_member_id` | `ID` | NOT NULL, FK `workspace_members(member_id)`; `CHECK (from_member_id != to_member_id)`. |
| `state` | `TEXT` | NOT NULL; `CHECK (state IN ('pending', 'completed', 'cancelled', 'declined', 'expired'))`. |
| `initiated_challenge_id` | `ID` | NOT NULL (links to `source_recent_challenges` proving Primary step-up auth). |
| `accepted_challenge_id` | `ID` | Nullable (links to target's step-up auth on completion). |
| `created_at` | `TIME` | NOT NULL. |
| `expires_at` | `TIME` | NOT NULL (`created_at + 72 hours`). |
| `resolved_at` | `TIME` | Nullable. |
| `revision` | `REV` | NOT NULL. |

**Key partial unique index:**
- `UNIQUE (operator_id) WHERE state = 'pending'` — at most one open Primary transfer per workspace at a time.

#### 5. `access_sessions` (updated columns & caps)
- Add `member_id ID NOT NULL REFERENCES workspace_members(member_id)` and `member_session_generation REV NOT NULL`.
- Request validation checks **all** of: `access_meta.effective_access == 'enabled'`, `session.access_epoch == access_meta.access_epoch`, `session.generation == access_meta.session_generation`, `member.status == 'active'`, `session.member_session_generation == member.session_generation`, `session.revoked_at IS NULL`, `session.expires_at > now`, and `session.managed_valid_until > now`.
- Enforce **16 live sessions per `member_id`** (atomic oldest-session eviction per member, so one member's tabs never evict another member's sessions).
- Extend `access_receipts.kind` CHECK to include: `create_member_invite`, `revoke_member_invite`, `claim_member_invite`, `change_member_role`, `remove_member`, `revoke_member_sessions`, `initiate_primary_transfer`, `cancel_primary_transfer`, `decline_primary_transfer`, `complete_primary_transfer`, `break_glass_primary_transfer`.

---

### 4.2 Admin `admin.sqlite` (Central Login Routing Index & Subscription Policy)

`admin.sqlite` **never** becomes the normal mutation authority for team roles (D7), but requires two clean additions:

#### 1. `workspace_policies` / `workspace_subscriptions`
- Add `max_members INTEGER NOT NULL CHECK (max_members >= 1)` to `workspace_policies` (e.g., Pilot v1 = `1`, Starter = `5` or configurable, Growth = `5`, Pro = `5`, Business = `10`, Custom = negotiated). Included in `AdmittedWorkspacePolicy` and `apply_policy` payloads alongside `max_units`.

#### 2. `workspace_member_routing` (new table — many-to-many schema, v1 single-workspace constraint)
| Column | Type | Constraints / Notes |
| --- | --- | --- |
| `operator_id` | `ID` | NOT NULL, FK `operators(operator_id)`. |
| `member_id` | `ID` | NOT NULL (from Operator `access.sqlite`, or pending invite ID while `status = 'invited'`). |
| `issuer` | `REF` | NOT NULL. |
| `subject` | `TEXT` | Nullable while `status = 'invited'`; NOT NULL when `status = 'active'`. |
| `email_key` | `TEXT` | NOT NULL. |
| `role` | `TEXT` | NOT NULL (`primary`, `administrator`, `editor`, `reader`). Informational mirror for Admin UI & break-glass validation; **never** trusted over `access.sqlite` at runtime. |
| `status` | `TEXT` | NOT NULL (`invited`, `active`, `removed`). |
| `claimed_at` | `TIME` | Nullable. |
| `updated_at` | `TIME` | NOT NULL. |
| `source_revision` | `REV` | NOT NULL (monotonic sync fence from Operator `access.sqlite`). |

- **Primary key:** `(operator_id, member_id)` — natively supports **many-to-many** (`1 identity <-> N workspaces`) without any future table rewrite (D2).
- **v1 single-workspace enforcement:** Enforced via removable partial unique indexes + explicit application check:
  - `UNIQUE (issuer, subject) WHERE status = 'active'` (v1 guard; drop in v2 to enable multi-workspace membership).
  - `UNIQUE (email_key) WHERE status IN ('active', 'invited')` (prevents two workspaces from simultaneously holding active/pending claims on the same email in v1; cleanly removable in v2).
- **Central Login (`login.epmdemo.xyz`) behavior:**
  - When a user initiates login from `<slug>.epmdemo.xyz`, Central Login verifies the user's Google/email identity and checks `workspace_member_routing` for `(operator_id, status IN ('active', 'invited'))` matching `(issuer, subject)` or `(email_key)` (for an unexpired invite claim).
  - `login_handoffs` carries `(operator_id, member_id_hint, issuer, subject, access_epoch)` to `<slug>.epmdemo.xyz`, where the Operator container performs the **authoritative** check against `access.sqlite` before minting the host-only `__Host-` session cookie.

---

### 4.3 Business `property-management.sqlite` (Portable Display Names, Per-User State & Audit)

#### 1. `workspace_member_profiles` (new non-secret display table)
| Column | Type | Constraints / Notes |
| --- | --- | --- |
| `member_id` | `ID` | PK (canonical UUID matching `access.sqlite` `workspace_members.member_id`). |
| `display_name` | `TEXT` | NOT NULL (1..120 chars). |
| `status_label` | `TEXT` | NOT NULL (`active`, `former`). |
| `created_at` | `TEXT` | NOT NULL (UTC ISO 8601). |
| `updated_at` | `TEXT` | NOT NULL (UTC ISO 8601). |
| `archived_at` | `TEXT` | Nullable (set when member is removed; row is retained forever so historical audit entries stay human-readable). |

**Strict privacy rule:** Zero emails, zero Firebase subjects, zero roles, zero session references, and zero credentials ever enter `workspace_member_profiles` or any other table in `property-management.sqlite` (D11).

#### 2. `audit_events` (unchanged schema, enriched attribution)
- Keep existing `actor_kind = 'hosted_operator'` and canonical UUID validation (`validate_actor_reference`).
- In hosted multi-user requests, the task-local invocation scope (`app/platform/actor_context.py`) binds `actor_reference = current_member.member_id` (a canonical UUID).
- **Legacy compatibility:** Existing single-operator audit events that recorded `actor_reference = <operator_id>` remain valid. The initial provisioned Primary member's profile (or legacy fallback resolver) maps the workspace's `operator_id` cleanly in History UI without rewriting immutable `audit_events` rows.
- API History responses join `workspace_member_profiles` in a single batched lookup (`WHERE member_id IN (...)`, zero N+1 queries) to return `actorDisplayName` and `actorStatus` (`"active"` | `"former"` | `"legacy_operator"`).

#### 3. `operator_preferences` (per-member key)
- Retain the existing `id TEXT PRIMARY KEY` column name (avoiding churn across `OperatorPreferenceModel` and `operator_operations`) and widen `CHECK (id = 'workspace')` to allow either `'workspace'` (standalone local / single-operator mode) **or** a canonical 36-character lowercase UUID (`member_id` in hosted multi-user mode).
- `Reader` is explicitly granted `preferences.self.write` scoped strictly to their own `id = current_member.member_id`, storing Light/Dark theme and sidebar destination order/visibility without mutating any business domain record.

#### 4. `operator_recovery_records` & `draft_leases` (private per-member drafts)
- Add `owner_member_id TEXT NULL` to `operator_recovery_records` (`NULL` in standalone local mode; NOT NULL canonical `member_id` in hosted mode) and index `(owner_member_id, status, saved_at, id)`.
- Ordinary members query, edit, prepare, reconcile, and discard **only** rows where `owner_member_id == current_member.member_id`.
- Capacity bounds: **50 active/unknown drafts per member**, **250 total workspace ceiling** (D12).
- **Member removal handoff:** When a member is removed, a single atomic cleanup step marks all their `status = 'active'` drafts as `'discarded'` (releasing draft capacity and expiring their `draft_leases`), while leaving any `status = 'outcome_unknown'` drafts intact and surfacing them in a dedicated **Orphaned Pending Reconciliations** list visible only to `primary` and `administrator` (`recovery.orphaned.reconcile`) so uncertain financial/domain submissions are never silently dropped.
- **Optimistic conflict enrichment:** Existing `409` stale-revision responses on domain records include `lastUpdatedByDisplayName` (resolved via the record's latest `audit_events` entry → `workspace_member_profiles`) so the existing "Review latest" dialog tells an Editor *who* saved the newer version.

---

## 5. Relay Synchronization & Core Lifecycle Protocols

### 5.1 Private Relay Sync (`Operator <-> Admin` via `SO_PEERCRED` + Ed25519)

Reuses the existing host-authenticated private Unix socket relay pattern (`H06` `recovery-status.sock` / Host Agent identity relay) — **never** exposing an unauthenticated HTTP route or letting containers open `admin.sqlite`.

1. **Synchronous admission check on Invite Creation & Invite Claim (`POST /internal/member-routing/reserve` & `/activate`):**
   - Before committing a new `workspace_member_invites` row in `access.sqlite`, the Operator calls the private relay to verify the target `email_key` has no conflicting active/pending membership in another workspace (v1 D2 guard) and reserves the routing slot in `workspace_member_routing`.
   - If the target email already belongs to another workspace in v1, fail closed with a clear non-enumerating error (`409 member_email_unavailable`: *"This email address cannot be invited because it is already associated with another workspace."*).
   - If Admin is unreachable during invite creation or claim, fail closed (`503 identity_routing_unavailable` — safe because active workspace operations and revocations do **not** depend on Admin).
2. **Immediate local authority + async reconciliation on Role Change / Removal / Primary Transfer:**
   - **Removal, role change, and Primary transfer commit immediately in `access.sqlite` first** (zero dependency on Admin availability for instant security revocation!).
   - The Operator then pushes a signed routing update (`POST /internal/member-routing/sync`) carrying the monotonic `source_revision` to `admin.sqlite`.
   - A periodic background reconciliation check (piggybacking on the existing hourly watchdog / startup sync) replays any unacknowledged routing deltas so `admin.sqlite` converges automatically after any transient Admin outage.

### 5.2 Invitation & Claim Lifecycle

```mermaid
sequenceDiagram
    participant Inviter as Primary or Admin Browser
    participant Op as Operator Container (access.sqlite)
    participant Relay as Admin and Central (admin.sqlite)
    participant Invitee as Invitee Browser

    Inviter->>Op: POST /api/team/invites (email, role, displayName, idempotencyKey)
    Op->>Op: Check capability and max_members (active + pending)
    Op->>Relay: Reserve routing slot (enforce v1 1-workspace-per-email)
    Relay-->>Op: 200 reserved
    Op->>Op: Commit workspace_member_invites (token_hash, 7d TTL, revoke prior pending) + access_audit
    Op-->>Inviter: 201 Created + single-use inviteUrl (shown once, optional email if enabled)

    Invitee->>Relay: Open inviteUrl on login.epmdemo.xyz and authenticate (Google or email-link)
    Relay->>Relay: Verify email_key matches routing entry + no conflicting active workspace (v1)
    Relay-->>Invitee: Browser-bound single-use login_handoff redirect to workspace origin
    Invitee->>Op: Redeem handoff + invite token
    Op->>Op: Verify token_hash, unexpired, matching email_key, active+pending within max_members
    Op->>Op: Atomic TX - claim invite, insert workspace_members, mint session, upsert profile
    Op->>Relay: Sync active routing (member_id, issuer, subject, role)
    Op-->>Invitee: Set __Host- session cookie and redirect to Home
```

- **Reissue:** Revokes the prior pending invite for that `email_key` and creates a new `invite_id` + `token_hash` atomically in one transaction.
- **Expiry:** Invites older than 7 days (`now >= expires_at`) are rejected at claim time and excluded from active `max_members` counts immediately (even before lazy state sweep marks them `expired`).
- **Re-inviting a former member:** Always inserts a **new `member_id` UUID** in `workspace_members` (with fresh `session_generation = 1`) and a new row in `workspace_member_profiles`; the removed row remains immutable (`status = 'removed'`).

### 5.3 Two-Step Primary Transfer Lifecycle

1. **Initiate (`POST /api/team/primary-transfer`):**
   - Caller must be current active `primary` with a valid recent-auth step-up challenge (`<= 5 min` / `300,000 ms` challenge lifetime matching `source_recent_challenges` `ck_recent_lifetime` in `access_0001_initial.py`, reusing `H05` step-up).
   - Target `to_member_id` must be an **existing active `administrator`** (or any existing active member if the workspace currently has zero active `administrator`s).
   - Creates one `primary_transfer_requests` row (`state = 'pending'`, `expires_at = now + 72h`) and writes `access_audit`.
   - `Primary` can cancel anytime before acceptance (`DELETE /api/team/primary-transfer/{id}`).
   - If the target member is removed or demoted (when other Admins exist) while a transfer is pending, the pending transfer is **automatically cancelled** in the same transaction.
2. **Accept (`POST /api/team/primary-transfer/{id}/accept`) or Decline (`.../decline`):**
   - Caller must be `to_member_id`, still `active`, and pass recent-auth step-up (`<= 5 min` single-use `source_recent_challenges`).
   - In **one `IMMEDIATE` transaction** on `access.sqlite`:
     - Verify `state == 'pending'`, `now < expires_at`, `from_member_id` is still active `primary`, and `to_member_id` is still active.
     - Demote `from_member_id` from `primary` → `administrator` (incrementing `revision`; optional flag to revoke outgoing Primary's other sessions).
     - Promote `to_member_id` → `primary` (incrementing `revision`; satisfies `UNIQUE (operator_id) WHERE role = 'primary' AND status = 'active'`).
     - Mark transfer `completed` + write `access_receipts` + `access_audit`.
   - Push routing sync to `admin.sqlite` (updating `operators` Primary projection + `workspace_member_routing`).

### 5.4 Audited Platform Admin Primary Break-Glass (`H06 D10`)

If the `Primary` permanently loses access to their identity provider account:
1. Operational owner performs out-of-band identity/ownership verification and records written consent per `H06 D10`.
2. Admin (Google + TOTP MFA + recent auth `<= 15 min`) initiates `break_glass_primary_transfer` in `admin.epmdemo.xyz`, naming either:
   - an existing active `administrator` to promote (preferred), OR
   - a replacement verified `email_key` if no active `administrator` exists.
3. Enforces a **7-day cooldown notice** displayed in the workspace banner (overrideable only with explicit documented emergency justification recorded in `admin_audit`).
4. Dispatches a signed, idempotent command over the private host relay to the Operator container (`access.sqlite`), which atomically demotes the unreachable Primary (revoking their sessions), promotes/binds the new Primary, and writes both `admin_audit` and `access_audit`.
5. **No offline decrypt:** Admin never reads or decrypts business SQLite or R2 evidence blobs during break-glass.

---

## 6. Cross-Cutting Platform Interactions

### 6.1 `STORAGE-001` R2 Evidence Storage Compatibility
- Because `STORAGE-001` wraps evidence blobs under a per-workspace KEK (`operator-workspace-kek` in GCP Cloud KMS via `epm-blob-proxy`), **zero per-user key wrapping or re-encryption is needed** when team members join, change roles, or leave.
- Every download (`GET /api/files/{id}`, including `Range` playback) passes through the Operator container's session & capability check (`files.read`, allowed for all 4 roles) before streaming decrypted bytes with `Cache-Control: no-store`.
- Uploads and integrity verification retries require `files.write` (`primary`, `administrator`, `editor`). True workspace erasure remains `primary`-only.

### 6.2 `H05` Backup & Restore Safety
- **Access authority preserved:** Restoring `property-management.sqlite` to an earlier backup point **never** touches `access.sqlite` memberships, roles, pending invites, or revoked statuses. A removed user can never be revived by restoring a backup taken before their removal.
- **Session fence on restore:** When `primary` confirms a workspace restore (`H05`), the Operator atomically increments `session_generation` for all **other** active members (or revokes all sessions except the restoring Primary's current session), forcing all other team members to re-authenticate cleanly against the restored workspace rather than submitting stale form state.
- **Profile reconciliation after restore:** Because a restored `property-management.sqlite` may predate a member who joined after the backup point, the final restore activation step (and container startup reconciliation) idempotently upserts `workspace_member_profiles` rows from `access.sqlite` for every active member missing from the restored DB, and marks any profile whose `member_id` is `status = 'removed'` in `access.sqlite` as `status_label = 'former'`.
- **Portable exports:** Full-workspace portable export (`primary`-only) includes `workspace_member_profiles` (non-secret display names only) and excludes `access.sqlite`, emails, subjects, invites, and sessions.

### 6.3 `SUB-001`–`SUB-006` Subscription & `max_members` Enforcement
- `AdmittedWorkspacePolicy` adds `max_members` alongside `max_units` and is applied via the existing `apply_policy` command under the shared workspace guard.
- **Invite gate:** Creating or claiming an invite checks `count(active members) + count(unexpired pending invites) < max_members` inside the `IMMEDIATE` transaction on `access.sqlite`.
- **Downgrade grandfathering (`SUB-003` parity):** If a workspace has 5 active members and transitions to a plan with `max_members = 2`, existing members are **not** auto-removed or locked out. `Settings → Team` displays a clear overage banner (`5 of 2 team seats in use — remove members or upgrade before inviting new members`), and new invites are blocked (`409 seat_limit_reached`) until total active + pending drops below `max_members`.
- **Subscription expiry (`SUB-006`):** All workspace members enter the restricted read-only window; portable export remains restricted to `primary` only.

### 6.4 Workspace Data Auditing (`python -m app.workspace_audit`)
When implemented, extend the shared validator registry (`app/workspace_audit`) with read-only checks covering:
- **Standalone business store (`property-management.sqlite`):** Valid `workspace_member_profiles` rows (UUID PK, non-empty `display_name`, zero secret/email patterns), valid `operator_preferences.id` (`'workspace'` or canonical UUID), valid `operator_recovery_records.owner_member_id`, and `audit_events.actor_reference` UUID integrity.
- **Hosted cross-store check (`access.sqlite` ↔ `property-management.sqlite` ↔ `admin.sqlite`):** Exactly one active `primary` per active workspace; every active `access_sessions.member_id` references an active member with matching `session_generation`; active `workspace_members` match `workspace_member_profiles` display entries; `workspace_member_routing` agrees with `access.sqlite` active/pending members (flagging unsynced drift explicitly without failing standalone audits).

---

## 7. End-to-End UI & Acceptance Specification

Completion of `SEC-002` requires the full usable Operator UI, Admin UI updates, and Playwright browser acceptance (per `AGENTS.md`). All screens reuse existing `packages/ui` tokens, `.page-tabs`, disclosure bars, confirmation dialogs, Light/Dark themes, and WCAG 2.2 AA focus/keyboard contracts.

### 7.1 Operator Shell, Bootstrap & `Reader` Presentation
- **Typed bootstrap extension:** `GET /api/operator/bootstrap` returns `currentMember: { memberId, displayName, role, capabilities: string[], pendingPrimaryTransfer?: { transferId, direction: "incoming" | "outgoing", counterpartyName, expiresAt } }`.
- **Frontend capability gate:** Introduce a shared `useCapability(cap)` hook backed by `bootstrap.currentMember.capabilities`.
- **`Reader` UX (D18):**
  - Shell header displays a restrained **`Read-only (Reader)`** status badge with accessible label so the user immediately knows why editing controls are absent.
  - All create, edit, void, archive, approve, upload, and unfinished-draft controls are **omitted** (never left as broken/disabled buttons).
  - Direct navigation to create/edit workflow routes (e.g., `/properties/new`) displays a clear read-only access notice with a `← Back` link.
  - If a member is downgraded live from `Editor → Reader` mid-session, any in-flight write returns `403 insufficient_role`, surfaces an inline notice (*"Your workspace role changed to Reader; this action is no longer permitted."*), preserves unsaved text for copy-out, and triggers bootstrap refresh.

### 7.2 `Settings → Team` Workflow
Lives as a new Settings section/tab (`Settings → Team`, following `.page-tabs` and D35 disclosure-bar rules):
1. **Header & Seat Summary:** Shows active + pending count against `max_members` (e.g., `3 of 5 team seats used`, plus overage notice if grandfathered over cap). Visible in full detail to `Primary` and `Administrator`; `Editor` and `Reader` see only the read-only member names & roles list (no emails, no invite links).
2. **Active Members List:** Each row's summary bar shows `display_name`, role badge (`Primary`, `Administrator`, `Editor`, `Reader`), and `(You)` marker; expanding reveals joined date, last active time, and **scoped actions**:
   - `Primary`: change role (`Administrator` / `Editor` / `Reader`), edit display name, **Sign out all devices**, and **Remove member** (with confirmation dialog naming the member and stating immediate session revocation + draft discard).
   - `Administrator`: same actions strictly for `Editor` and `Reader` rows only (`Primary` and other `Administrator` rows show read-only details).
   - Non-Primary member viewing own row: edit own display name + **Leave workspace** (confirmation dialog; redirects to signed-out notice).
3. **Invite Team Member Form (`Primary` & `Administrator`):**
   - Fields: Email (required), Display name (optional), Role select (`Editor`, `Reader`, plus `Administrator` only when caller is `Primary`).
   - On success: renders a **copy-once invite link panel** with explicit notice (*"This link is shown only once and expires in 7 days. Share it securely with the invited member — they must sign in with `<email>`."*), plus email delivery status once transactional mail is enabled.
4. **Pending Invites List (`Primary` & `Administrator`):** Shows email, role, inviter, expiry date, and **Reissue link** / **Revoke invite** actions scoped to caller's role authority.
5. **Primary Custody Section (`Primary`-only) & Incoming Transfer Banner:**
   - `Primary` sees a **Transfer Primary ownership** disclosure panel selecting an eligible active `Administrator` (or active member if none), explaining that they will become an `Administrator` upon acceptance, requiring recent-auth step-up, and showing **Cancel pending transfer** while open.
   - The named transferee sees a top-of-Settings (and dismissible shell) banner: **"`<Primary Name>` has offered to transfer Primary ownership to you (expires `<time>`)"** with **Review & Accept** (triggers step-up auth + explicit consequence confirmation) and **Decline** actions.
6. **Orphaned Pending Reconciliations (`Primary` & `Administrator`):** Shown only when removed members left stuck `outcome_unknown` recovery records, offering standard **Check original result** / **Close uncommitted attempt** actions.

### 7.3 Contextual History & Conflict Attribution
- Record **History** panels and `/api/audit/events` display `"By Jane Doe"` (or `"By Jane Doe (former member)"`) instead of generic `"Hosted operator"`.
- Stale-revision `409` conflict banners display `"Updated by Jane Doe at <time> — review latest before saving."`

### 7.4 Admin Portal (`admin.epmdemo.xyz`) Updates
- Operator detail page adds a **Team & Routing** card displaying Primary identity, `active / pending / max_members` summary, and the read-only synced routing roster (`member_id`, `role`, `status`, `email_key`, `claimed_at`).
- Adds an MFA + step-up gated **Break-Glass Primary Transfer** workflow (explicitly warning of the 7-day notice cooldown and requiring written-consent ticket/reason reference recorded in `admin_audit`).

### 7.5 Isolated Local Dev/Test Fixture Harness
- Behind an explicit non-production test-fixture flag (rejected at startup if `EPM_ENV=production`), provide a dev-only member/role fixture switcher allowing developers and Playwright tests to act as seeded `Primary`, `Administrator`, `Editor`, or `Reader` identities (with step-up simulation, multi-tab downgrade testing, and Primary transfer) without Firebase network dependencies.

---

## 8. Ordered Implementation Slices

Implementation will proceed sequentially in cohesive slices after design approval and prerequisites (`H07`, `SUB-001`–`SUB-004`, `STORAGE-001`):

| Slice | Scope | Key Deliverables & Acceptance |
| --- | --- | --- |
| **Slice 1** | Schema, capabilities & store contracts | Add `workspace_members`, `workspace_member_invites`, `primary_transfer_requests`, `access_sessions` member columns, `max_members` on `access_meta` & `workspace_policies`, `workspace_member_routing` in `admin.sqlite`, `workspace_member_profiles` & per-member `operator_preferences` / `operator_recovery_records` in `property-management.sqlite`; update `docs/database/` and `workspace_audit`; implement `capabilities.py` registry. |
| **Slice 2** | Auth, Central Login routing & relay | Update `login.epmdemo.xyz` handoff issuance to read `workspace_member_routing`, enforce v1 1-workspace-per-identity guard synchronously via private relay, bind `member_id` into `access_sessions` (16/member cap), bind `member_id` into `actor_context` for `audit_events`, and enforce capability dependencies on all backend routers. |
| **Slice 3** | Team lifecycle, invites & Primary transfer | Implement invite creation/reissue/revoke/claim, role changes, immediate removal + session revocation + draft cleanup/orphan handoff, self-leave, two-step Primary transfer with dual step-up, and `max_members` enforcement/downgrade grandfathering. |
| **Slice 4** | Restore reconciliation, Admin UI & break-glass | Implement restore-time non-Primary session revocation + `workspace_member_profiles` reconciliation, Admin read-only routing roster, and audited `break_glass_primary_transfer` (`H06 D10`). |
| **Slice 5** | Operator UI (`Settings → Team`, `Reader` UX, History attribution) | Deliver `useCapability`, `Read-only (Reader)` shell presentation, `Settings → Team` (members, invites, copy-once link, Primary Custody, incoming transfer banner, orphaned reconciliations), History display names, and `409` updater attribution. |
| **Slice 6** | Dev/test harness, Playwright browser proof & docs | Deliver isolated dev/test multi-user harness, execute full validation matrix & Playwright E2E across all 4 roles (including live downgrade, removal, transfer, restore), update `manual/` and `docs/ui/interaction-test-plan.md`. |

---

## 9. Design Validation Test Matrix

Every area below must have executable automated proof before marking `SEC-002` complete:

| Validation Area | Required Proof & Edge Cases |
| --- | --- |
| **Happy paths** | Invite → copy-once link → Google/email claim → active session for `Administrator`, `Editor`, `Reader`; role upgrade/downgrade; `Primary` two-step transfer (outgoing Primary becomes `Administrator`, new Primary gains billing/restore/export); `Editor` full business writes + AI draft approval + file upload; `Reader` read-only browsing + Money Reports + attachment download (`GET /api/files/{id}`) + personal Light/Dark preference save; non-Primary self-leave; re-invite former member gets fresh `member_id`; History displays active and former member names. |
| **Invalid combinations & security boundaries** | `Administrator` attempting to invite/promote/demote/remove another `Administrator` or `Primary` → `403`; `Administrator` attempting backup restore, full portable export, billing change, or erasure → `403`; `Editor` attempting team management, AI config, provider categories, or portal grants → `403`; `Reader` attempting any POST/PUT/PATCH/DELETE business write, file upload, or draft save → `403`; `Primary` attempting self-leave/self-delete → `409`; inviting an email already active/pending in another workspace (v1 D2 guard) → `409`; claiming an invite with a mismatched verified email → `403`; claiming expired/revoked/already-claimed invite → `409`/`410`; initiating Primary transfer without recent step-up (`> 10 min`) or to a non-Admin when Admins exist → `403`/`409`; accepting expired/cancelled transfer → `409`; live downgrade `Editor → Reader` rejects in-flight write on very next request (`0s` lag); removed member's cookie immediately returns `401` on next request. |
| **Idempotency & retry behavior** | Replaying `create_member_invite`, `change_member_role`, `remove_member`, `initiate_primary_transfer`, `complete_primary_transfer`, and `break_glass_primary_transfer` with identical `idempotency_key` + payload returns the original receipt without duplicating invites/members or double-incrementing revisions; same `idempotency_key` with changed payload fails closed (`409`); invite claim replay after response loss converges safely without issuing a second raw session token or duplicate `member_id`; relay sync retries with stale `source_revision` are ignored idempotently. |
| **Transaction rollback & crash recovery** | Simulated DB failure mid-Primary-transfer rolls back both role updates and transfer state (workspace never left with 0 or 2 active Primaries); simulated failure during invite claim leaves invite `pending` and inserts no member/profile/session; relay outage during invite creation fails closed without committing a dangling invite; relay outage during member removal still commits instant local revocation in `access.sqlite` and converges `admin.sqlite` on retry; crash during member removal rolls back session revocation + draft discard atomically. |
| **Persistence / schema validation & workspace audit** | SQLite CHECK and partial UNIQUE constraints reject: 2 active `primary` rows, 2 active rows for same `(operator_id, issuer, subject)`, 2 pending invites for same `(operator_id, email_key)`, 2 pending Primary transfers, `primary` role in `workspace_member_invites`, `removed` member with `removed_at IS NULL`, email/secret leakage in `workspace_member_profiles`; `python -m app.workspace_audit` passes on valid standalone & hosted snapshots and catches drifted routing, missing `primary`, orphaned active sessions, and missing member profiles. |
| **Backup / restore & portable export** | Restore `property-management.sqlite` to a point before a member was removed → removed member remains revoked in `access.sqlite` and cannot sign in (`401`); restore revokes all non-Primary active sessions; restore to a point before a new member joined → post-restore reconciliation upserts their `workspace_member_profiles` row cleanly; `primary` full-workspace portable export contains `workspace_member_profiles` display names, renders readable History after local import, and contains zero emails, subjects, invites, or sessions. |
| **Query-budget / N+1 & performance constraints** | Authenticated request overhead adds at most **1 indexed SQLite read** (`access_sessions` JOIN `workspace_members` JOIN `access_meta`) on `access.sqlite`; History & Activity endpoints resolve `actorDisplayName` via **1 batched `IN (...)` query** on `workspace_member_profiles` (zero per-event N+1 lookups); Home (`DASH-001`) query count remains unchanged (D15 shared queue); per-member 16-session eviction and 50-draft cap execute in bounded indexed queries; `max_members` count check uses a single indexed query over active members + unexpired pending invites. |
