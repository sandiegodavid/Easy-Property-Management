# SEC-002 — Multi-User Role-Based Workspace Access

Status: **Complete — All Slices 1–6 APPROVED (`0` open, `0` regressed)** (2026-12-30) · Phase 0 Design Approved (`16/16` resolved, `0` open, `0` regressed)

**Owning references:** [Feature Backlog (`SEC-002`)](../FEATURE_BACKLOG.md#now--hosted-mvp-then-tenant-and-owner-portals) · [Product Brief](../PRODUCT_BRIEF.md) · [Application Architecture](../ARCHITECTURE.md) · [Hosted Live Architecture](../hosting/ARCHITECTURE.md) · [Workspace Subscriptions](../hosting/design/mvp/workspace-subscriptions.md) · [R2 Evidence Storage (`STORAGE-001`)](../hosting/design/mvp/r2-evidence-storage.md) · [Operator Experience](../ui/operator-experience.md) · [Frontend Architecture](../ui/frontend-architecture.md) · [Database Schema Master](../database/overview.md)

---

## 1. Purpose & Design Boundary

`SEC-002` extends a hosted Stedana operator workspace (`<slug>.epmdemo.xyz`) from a single bound identity to **multiple role-based team members** sharing one portfolio (`Primary`, `Administrator`, `Editor`, `Reader`), with Primary ownership transfer, immediate server-side revocation, per-member audit attribution, and per-member UI state.

### Hard architectural boundaries preserved

1. **Hosted operator team only:** Applies exclusively to team members inside an operator workspace container (`<slug>.epmdemo.xyz`).
2. **Strict portal separation:** Tenant (`PORTAL-001`) and Client-Owner (`PORTAL-002`) portals remain completely separate surfaces with their own scoped grants and origins. Client-owners and tenants never enter the operator workspace via `SEC-002`.
3. **Standalone local mode untouched:** Standalone local mode remains single-user without sign-in. Local multi-user development and Playwright browser acceptance use an isolated **dev/test-only fixture harness** strictly excluded from production builds and runtimes.
4. **No weakening of hosted invariants:** Preserves per-workspace container + UID/GID isolation, single-writer SQLite WAL ownership, zero R2/KMS credentials in containers (`STORAGE-001`), host-only `__Host-` session cookies, no-Admin-offline-decrypt (`H05`), `WORKSPACE_FORBIDDEN_PREFIXES` / `FORBIDDEN_PREFIXES` (`/api/workspace`, `/internal` never exposed), and the invariant that restoring business data never revives revoked memberships or sessions.
5. **Pilot seats.** Current baseline is one member. [ONBOARD-001 S1](onboarding/ONBOARD-001_DESIGN.md) requires qualification of hosted teams, identity capacity and two regular seats before specialist invitations. The original completed slices below describe their baseline.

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
| **D6** | Packaging & seat caps | No per-seat billing; governed by non-null positive `max_members` on `workspace_policies`, `workspace_subscriptions.effective_max_members`, `AdmittedWorkspacePolicy`, and `access_meta` (e.g., `1` Pilot today, `2` at S1, `5` standard paid tiers, `10` Business, configurable positive integer per plan). `active + unexpired pending` members count toward `max_members`. | Per-seat metering adds billing complexity to `SUB-009` misaligned with unit-count pricing; uncapped teams risk unbounded session/draft load on single-writer SQLite. |
| **D7** | Source of truth for membership | Operator `access.sqlite` is authoritative for workspace membership, invites, roles, and request-time enforcement. `admin.sqlite` holds a synced identity-to-workspace routing index via the private `SO_PEERCRED` Unix-socket RPC relay (checked synchronously on invite reserve and invite claim to enforce D2's v1 1-workspace limit). Initial Primary binding still originates from Admin provisioning/claim. | Making `admin.sqlite` authoritative couples every team edit/revocation to Admin uptime and places workspace staff roles inside platform Admin state. |
| **D8** | Primary transfer & lost-Primary recovery | **Normal transfer:** Two-step flow to an existing active `Administrator` (or any active member if no Admin exists), 72h TTL, Google recent-auth step-up (`<= 5 min`) on both sides, atomic swap demoting outgoing Primary to `Administrator`, cancellable before acceptance. **Lost Primary:** Audited Platform Admin break-glass (`admin_audit`, H06 D10 written consent + 7-day persisted cooldown notice with Primary veto path unless emergency override) promoting an existing active `Administrator` (or fenced H03 rebind+claim if none exists), preserving no-Admin-offline-decrypt. | Instant 1-step transfer risks accidental lockout if target lost access; direct transfer to an unverified new email conflates onboarding with custody; having no break-glass permanently strands a workspace if Primary loses their Google account. |
| **D9** | Invitation & enrollment | Single-use expiring invite link pointing to `<slug>.epmdemo.xyz/auth/invite?token=...` (7-day TTL, hashed `token_hash` never stored plaintext, bound to exact normalized `email_key` + role and workspace-origin browser challenge), copyable once in UI immediately, plus optional automatic email delivery once transactional mail (`H07`/`NOTIFY-001`) is active. | Email-delivery-only blocks invites when mail is disabled or quota-limited; reusable invite links or direct `login.epmdemo.xyz` links bypass H03 browser-challenge binding. |
| **D10** | Immediate revocation & role downgrade | Member removal immediately revokes all that member's rows in `access_sessions` and increments their per-member `session_generation` (0-second lag, independent of Firebase 5-min freshness). Role downgrade/upgrade keeps sessions alive while enforcing the new role immediately on every request and inside `ManagedBusiness._commit_guards()` under `self.lock` (`403 insufficient_role` + UI capability refresh), paired with a strictly member-scoped "Sign out all devices" control. | Waiting for Firebase 5-min revocation leaves a removed user active for minutes; forcing full re-login on benign role changes disrupts active read workflows unnecessarily; workspace-wide logout on self-sign-out would kick out teammates. |
| **D11** | Audit attribution & portability | `audit_events.actor_reference` stores the acting member's stable canonical UUID (`member_id`, keeping UUID format; initial Primary uses `member_id = operator_id` so legacy single-operator rows resolve cleanly even in detached exports). `property-management.sqlite` stores a non-secret, non-authoritative `workspace_member_profiles` display table (`member_id`, `display_name`, `status_label`, `archived_at` — zero emails, subjects, or roles). | Putting emails/subjects in business SQLite leaks auth PII into portable exports; resolving names solely from `access.sqlite` leaves raw UUIDs in exported/restored business DBs. |
| **D12** | Per-user vs. shared state & concurrency | Per-member `operator_preferences` (including `Reader`); private per-member `operator_recovery_records` drafts (50 active/unknown per member, 250 workspace ceiling; on removal, crash-safe two-phase cleanup discards `active` drafts via `OperatorService` while handing off `outcome_unknown` to Primary/Admin); per-member session cap (**16 live sessions/member** retaining H03's interactive `cap_form` device-replacement flow); existing optimistic `409` revision conflicts enriched with `lastUpdatedByDisplayName` + `lastUpdatedAt`. | Shared drafts risk accidental cross-user overwrites; silent session eviction breaks H03's `SessionReceipt.replaced_device_managed_id` contract; CRDT/WebSocket locks violate single-writer simplicity. |
| **D13** | Restore & downgrade semantics | Workspace restore (`H05`) preserves H05's full `maintenance_fence -> drain -> verify_restore_binding` epoch fence (revoking **all** active sessions across all members, including the restoring Primary who re-authenticates into the new `access_epoch`), never reverts `access.sqlite` memberships or revives removed users/roles, cancels open normal Primary transfers, and reconciles active/former members into restored `workspace_member_profiles`. Plan downgrade below active count succeeds via `apply_policy` (no hard `max_members` fit refusal), grandfathers existing members, and blocks new invites (`SUB-003` model); subscription expiry puts all members into `SUB-006` read-only with portable export Primary-only. | Auto-suspending/deleting members on downgrade causes surprise lockouts; preserving pre-restore sessions breaks H05's immutable `access_epoch` trigger; reverting `access.sqlite` on restore violates H05 security invariants. |
| **D14** | Fine-grained `Reader` & `Editor` boundaries | `Reader`: reads all portfolio records, Audit History, Money Reports, individual attachments (`GET /api/files/...`), personal preferences/account, and read-only Team list (names & roles only, no emails/invite links); denied all writes, uploads, drafts, portable export, backup/restore, billing, AI/integrations. `Editor`: full operational read/write across all business domains (including lease execution/termination, financial voids/deposit settlements, archiving, file uploads/verification, AI/intake draft approval); Provider categories, AI/integrations, and portal grants stay `Primary + Administrator`. | Blocking `Reader` from record attachments makes lease/receipt review unusable; gating routine financial voids/settlements behind Admin bottlenecks day-to-day Editors. |
| **D15** | Task & issue ownership | Shared portfolio team queue in v1 (no `assigned_member_id` schema change yet; Audit History attributes creators/updaters). | Adding task assignment in v1 couples `SEC-002` to `tasks`, `maintenance`, and `DASH-001` Home query budgets prematurely; cleanly additive later. |
| **D16** | Member lifecycle invariants | Strict invariant: exactly 1 active `Primary` at all times (except during a fenced break-glass replacement-email rebind while workspace is disabled). Non-Primary members may self-leave; Primary cannot leave/delete without transfer. Re-inviting a previously removed email creates a **fresh `member_id` row** (append-only security lifecycle; DB trigger forbids `removed -> active`). Display name initialized by inviter (or sanitized Google profile on claim, falling back to `"Team Member"` if blank or email-like) and editable by member or managing Primary/Admin. Max 1 pending invite per normalized `email_key` per workspace (reissue revokes prior atomically). | Reactivating a revoked `member_id` risks subtle session/draft resurrection; allowing duplicate pending invites complicates cap accounting and claim determinism. |
| **D17** | Platform Admin visibility | `admin.epmdemo.xyz` displays Primary identity, active/pending counts vs. `max_members`, and a read-only routing roster (`routing_id`, `member_id`, `role`, `status`, `email_key`, `claimed_at`) synced via relay. Zero normal Admin team-role mutation controls; exposes only audited Primary Break-Glass Transfer (D8). | Hiding all non-Primary roster details impairs support/allowlist troubleshooting; granting Admin normal staff-edit buttons violates workspace autonomy. |
| **D18** | UI/UX & local dev harness | Hide unavailable write/admin actions for `Reader` with a subtle `Read-only (Reader)` header badge (+ server `403` defense in depth). Team management under **Settings → Team** (active members, pending invites, Primary Custody transfer/accept banner, break-glass veto banner). Isolated dev/test-only role switcher fixture excluded from production builds. | Rendering disabled forms everywhere clutters read views and violates `operator-experience.md` ("No unsupported action is surfaced as available"). |
| **D19** | Sequencing | Qualify the existing team foundation for assisted Pilot 0 after its hosting, subscription and storage prerequisites. Self-service does not require a specialist. | Verify identity allowlist headroom and access recovery independently of tenant and owner portals. |
| **D20** | DDL implementation timing (greenfield deferral) | **Defer all `SEC-002` DDL** until `SEC-002` Slice 1 starts alongside its runtime work. Do not pre-add empty tables or unused `max_members` columns into `access_0001_initial.py`, `admin_0001_initial.py`, or `0001_initial_schema.py` ahead of implementation. | Pre-seeding all 3 stores early was evaluated and rejected on KISS/YAGNI grounds: `max_members` threads through 15+ `hosted_admin`/`hosted_access` files and tests (creating ongoing churn across `SUB-004`–`SUB-008`), while `workspace_member_invites` and `workspace_member_routing` have medium rework risk once `H07`/`NOTIFY-001` outbox and `PORTAL-001`/`002` routing finalize. See [Section 4](#4-store-ownership--schema-design). |

---

### Planned exception for onboarding-purpose Editors

[ONBOARD-001 S1](onboarding/ONBOARD-001_DESIGN.md#1-request-assistance-and-grant-access) narrows D3/D5/D8–D10/D13–D16 and the matrix below for a reserved identity. Only a Primary may invite or extend it. Verify registry eligibility and MFA, deny ordinary admission and promotion, custody or recovery eligibility. Intersect Editor rights with a server allowlist at request and commit, including alternate business routes. No financial writes, lease execution or termination, approvals or archival. Seven-day access starts at acceptance, distinct from invitation expiry. Enforce the 30-day ceiling. Removal, expiry, suspension, transfer, restore and finishing assistance revoke access immediately. Keep normal memberships under D13. A fresh invitation cannot revive the previous grant. Workspace CSV export stays Primary-only.

## 3. Role Taxonomy, Capability Matrix & Runtime Enforcement

Authorization is enforced strictly server-side through a single centralized capability map (`app/modules/hosted_access/domain/capabilities.py`), never scattered ad-hoc role string checks. Every route across **both** `ManagedBusiness` routers and `DestinationHTTP` hosted-only routers declares its required capability; standalone local mode binds a `StandaloneFullCapabilityActor` returning all local capabilities without authentication.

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
| **Evidence Writes** | `files.write` (upload, link, archive link, `POST /api/hosted/settings/verify-evidence` pending integrity verification batch) | ✅ | ✅ | ✅ | ❌ (`403`) |
| **AI & Intake Draft Review** | `ai.review` (review, edit, approve, or dismiss AI/intake proposals through owning domain commands) | ✅ | ✅ | ✅ | ❌ (`403`) |
| **Personal State** | `preferences.self.write` (`PUT /api/operator/preferences` scoped to own `member_id`), `sessions.self.manage` (`SECURITY_ROUTES`: `/api/hosted/session`, `/api/hosted/session/refresh`, `/api/hosted/session/logout`, `/api/hosted/session/logout/check`, `/api/hosted/sessions` scoped strictly to own `member_id`), `profile.self.write` (edit own display name), `team.self.leave` (non-Primary self-removal) | ✅ *(except self-leave)* | ✅ | ✅ | ✅ |
| **Unfinished Drafts & Leases** | `recovery.self.write` (save/edit/prepare/reconcile/discard own incomplete forms; `POST /api/hosted/drafts/{id}/lease` on own draft) | ✅ | ✅ | ✅ | ❌ (`403`) |
| **Orphaned `outcome_unknown` Recovery** | `recovery.orphaned.reconcile` (inspect, lease, & reconcile stuck `outcome_unknown` records left by removed members) | ✅ | ✅ | ❌ | ❌ |
| **Operational Settings** | `settings.provider_categories.write` (`VEND-CAT-001`), `settings.ai_config.write` (`AI-GOV-001` config/pause), `settings.integrations.write` (future mailbox/SMS/assistant setup), `portals.grants.manage` (future `PORTAL-001`/`002` grants) | ✅ | ✅ | ❌ | ❌ |
| **Team Roster Read** | `team.read_summary` (`GET /api/hosted/team` names & roles only) | ✅ | ✅ | ✅ | ✅ |
| **Team Roster Full Read** | `team.read_details` (emails, pending invites, last active, seat cap status) | ✅ | ✅ | ❌ | ❌ |
| **Manage `Editor` / `Reader`** | `team.manage_standard` (invite, change between `editor`↔`reader`, revoke/reissue invite, edit display name, member-scoped sign out all devices, remove) | ✅ | ✅ | ❌ | ❌ |
| **Manage `Administrator`** | `team.manage_admin` (invite as `administrator`, promote/demote `administrator`, member-scoped sign out all devices, remove `administrator`) | ✅ | ❌ (`403`) | ❌ | ❌ |
| **Primary Custody** | `workspace.primary.transfer` (initiate/cancel Primary transfer, veto break-glass cooldown), `workspace.primary.accept` (only when caller is the named pending transferee) | ✅ *(initiate/cancel/veto)* | ✅ *(accept only if named)* | ✅ *(accept only if named)* | ✅ *(accept only if named)* |
| **Workspace Protection & Billing** | `workspace.subscription.manage` (view/request plan changes, cancellation), `workspace.recovery.restore` (`/api/hosted/recovery/*` backup points, preview & execute restore with step-up), `workspace.export.full` (`POST /api/hosted/settings/export`), `workspace.erasure.request` (`POST /api/hosted/settings/erasure` `STORAGE-001` true erasure) | ✅ | ❌ (`403`) | ❌ | ❌ |
| **Spreadsheet portability (planned DATA-004)** | `workspace.export.csv` covers the [CSV workflow](DATA-004_DESIGN.md#3-authority-and-lifecycle) and has its own verification policy. | ✅ | ❌ (explanation only) | ❌ | ❌ |

### 3.3 Runtime Enforcement Boundaries (All Hosted Routers + Commit Guards)

1. **`DestinationHTTP` hosted-only routers (`operator_identity_runtime.py`):**
   - All team routes mount under **`DestinationHTTP` at `/api/hosted/team/*`** alongside `/api/hosted/recovery/*`, `/api/hosted/settings`, `/api/hosted/settings/verify-evidence`, and `SECURITY_ROUTES` (`/api/hosted/session`, `/api/hosted/session/refresh`, `/api/hosted/session/logout`, `/api/hosted/session/logout/check`, `/api/hosted/sessions`). This keeps `access.sqlite` ownership unified inside the destination auth runtime and avoids adding `"team"` to `BUSINESS_ROOTS`.
   - Every `DestinationHTTP` router passes an explicit `required_capability` into `sessions.authorize_with_restore(...)`:
     - `/api/hosted/recovery/*` → `workspace.recovery.restore` (`primary`-only). `operator_recovery.py` records `authorized_subject = f"member:{actor.member_id}"` (instead of hardcoded `operator:<operator_id>`).
     - `POST /api/hosted/settings/verify-evidence` → `files.write` (`primary`, `administrator`, `editor`; `reader` receives `403`).
     - `GET /api/hosted/settings` → any active authenticated member (filtering sensitive custody/billing/export affordances by capability).
     - `POST /api/hosted/settings/export` & `POST /api/hosted/settings/erasure` → `workspace.export.full` / `workspace.erasure.request` (`primary`-only).
     - Planned DATA-004 mounts `/api/hosted/exports` under `DestinationHTTP`. Require `workspace.export.csv` for catalog, preview, admission, status, cancellation, download and deletion. Bind jobs to the initiating Primary. Recheck at publication and transfer. Revoke jobs and artifacts on custody loss. This addition is outside the completed SEC-002 slices.
     - `SECURITY_ROUTES` (`/api/hosted/session`, `/api/hosted/session/refresh`, `/api/hosted/session/logout`, `/api/hosted/session/logout/check`, `/api/hosted/sessions`) → `sessions.self.manage` (strictly scoped to `current_member.member_id`).
2. **`ManagedBusiness`, draft-lease router & commit-time role re-verification (`managed_business.py`, `draft_leases.py`):**
   - Every business FastAPI route declares its required capability dependency.
   - `POST /api/hosted/drafts/{record_id}/lease` (mounted on the main business `app` and dispatched through `ManagedBusiness`, not `DestinationHTTP`) enforces capability and ownership inside `build_draft_lease_router` / `ManagedDraftLeases.claim()`: requiring `recovery.self.write` when the target draft is owned by `current_member.member_id`, or `recovery.orphaned.reconcile` when the draft is `status = 'outcome_unknown'` and owned by a `removed` member.
   - Inside `ManagedBusiness._commit_guards()`, `validate_commit()` **re-verifies** under `self.lock` (right before SQLite commit) that `current_member` is still `status = 'active'`, `session.member_session_generation == member.session_generation`, and `current_member.role` still holds the route's required capability. This guarantees **0-second lag** even if an `Editor` is downgraded to `Reader` or removed mid-flight while a write request is waiting on the writer lock.
3. **`FORBIDDEN_PREFIXES` (`middleware.py`) & `WORKSPACE_FORBIDDEN_PREFIXES` (`auth_routes.py`):**
   - `/api/workspace` remains permanently in `FORBIDDEN_PREFIXES` so local-only workspace import/restore endpoints are never reachable in hosted mode; hosted `workspace.export.full` and `workspace.erasure.request` live exclusively under `DestinationHTTP` (`/api/hosted/settings/export`, `/api/hosted/settings/erasure`).
   - `/api/ai` stays in `FORBIDDEN_PREFIXES` until `AI-GOV-001` delivers hosted AI routes (at which point hosted AI endpoints are mounted with explicit `ai.review` / `settings.ai_config.write` capability checks).
   - `/internal` stays permanently in `WORKSPACE_FORBIDDEN_PREFIXES` (all Operator ↔ Admin/Central communication uses `SO_PEERCRED` Unix-socket RPCs, never HTTP `/internal/*`).
4. **AI triage & proposal parity:** AI drafts and external assistant proposals execute strictly through the owning domain command endpoints (`AI-GOV-001` / `INGEST-002`). A `reader` cannot approve or trigger any AI-assisted write; every approved proposal records the approving member's `member_id` as `audit_events.actor_reference`.

---

## 4. Store Ownership, Identity Contracts & Schema Design

No DDL or Alembic migrations are created in this design phase. When `SEC-002` Slice 1 begins, executable DDL will be authored in `application/database/` (`access_0001_initial.py`, `admin_0001_initial.py`, and `0001_initial_schema.py` if still greenfield, or forward-only Alembic revisions under the accepted H10 SQLite upgrade workflow if post-greenfield) together with matching updates to `docs/database/`, `schema_validation.py`, and `workspace_audit.py`. All new `access.sqlite` and `admin.sqlite` columns use `application/database/hosted_ddl.py` field helpers (`ID`, `REF`, `EMAIL`, `NAME` + `ck_safe_label`, `CODE`, `HASH`, `TIME`, `REV`, `POSITIVE`).

> **Why `SEC-002` DDL is intentionally deferred (D20 — KISS / YAGNI):**
> Adding empty `SEC-002` tables and columns early during the greenfield phase was evaluated against the live baselines (`access_0001_initial.py`, `admin_0001_initial.py`, `0001_initial_schema.py`) and intentionally deferred because: (1) `max_members` threads through 15+ `hosted_admin`/`hosted_access` files and tests across upcoming `SUB-004`–`SUB-008` slices; (2) `workspace_member_invites` and `workspace_member_routing` may share conventions with `H07`/`NOTIFY-001` and `PORTAL-001`/`002`; (3) the greenfield window stays open through AI triage; and (4) post-greenfield SQLite migrations for new tables and nullable columns are zero-rebuild (only widening single-row `operator_preferences.id` CHECK requires a trivial table rebuild).

### 4.1 Workspace `IdentityBinding` vs. Acting-Member Identity Split

The existing H03 hosted identity runtime pins a single subject into `IdentityBinding` and asserts `(managed.issuer, managed.subject) == (binding.issuer, binding.subject)` across `identity_evidence.py`, `central_attempts.py`, `central_login.py`, `central_handoffs.py`, `central_session_authority.py`, `destination_identity.py`, `source_sessions.py`, `operator_entry.py`, `shared_identity_entry.py`, and `operator_security.py`. `SEC-002` explicitly splits these two concepts:

1. **Workspace Binding (`IdentityBinding` / `access_meta` / `operators`):**
   - Identifies the **workspace** (`deployment_id`, `operator_id`, `workspace_id`, `binding_id`, `resource_generation`, `access_epoch`, `claim_assignment_revision`) plus the **Primary projection** (`primary_issuer`, `primary_subject`, `primary_email_key` — retaining `issuer`/`subject`/`email_key` column names as the Primary projection).
   - **Important `assignment_revision` separation:** `operators.assignment_revision` (mirrored as `access_meta.claim_assignment_revision`) advances **only** on initial provisioning claim or fenced break-glass rebind — NOT on normal two-step Primary transfer or non-Primary team changes — so `CurrentRegistry._current()` and `CentralHandoffs._current()` never reject live logins/relays with `ProviderDenied` after a normal Primary transfer.
2. **Acting-Member Identity (`actor_issuer`, `actor_subject`, `member_id`):**
   - Carried explicitly in `HandoffEvidence`, `SessionObservationGrant`, `RecentAuthGrant`, `SessionReceipt`, `login_handoffs`, and `access_sessions`.
   - Pydantic `model_validator`s on `HandoffEvidence`, `SessionObservationGrant`, and `RecentAuthGrant` validate `(managed.issuer, managed.subject) == (grant.actor_issuer, grant.actor_subject)` (same workspace `operator_id` + `binding_id` + `access_epoch`), while Central verifies membership against `workspace_member_routing` and the Operator verifies membership authoritatively against `workspace_members` in `access.sqlite`.
   - `OperatorSecurity.session()` hashes `(operator_id, member_id, member_session_generation)` into the opaque client `identity` cache-isolation marker so `ManagedSecurity.clearScope()` in `managed-security.tsx` resets browser caches immediately when switching members in the same browser.
3. **Member-Scoped vs. Workspace-Wide Revocation (`operator_security.py`, `source_lifecycle.py`, `central_session_authority.py`):**
   - **Member-scoped (`RevokeMemberSessions`):** Used for self-service `"Sign out all my devices"` (`sessions.self.manage`), single-device revoke (enforcing `session.member_id == current_member.member_id`), and Primary/Admin `"Sign out all devices for member X"` / member removal. Increments ONLY `workspace_members.session_generation`, sets `revoked_at` on `access_sessions WHERE member_id = :target_member_id`, filters `device_rows()` strictly to `current_member.member_id`, and calls `CentralSessionAuthority.reconcile_revocation(actor_issuer, actor_subject, ...)` targeting only that member's `managed_identity_sessions`.
   - **Workspace-wide kill-switch (`Revoke` / `Drain`):** Reserved exclusively for Admin `disable`, `rebind`, and H05 `drain`/restore; increments `access_meta.session_generation` and `access_meta.not_before` to fence every member simultaneously.

---

### 4.2 Operator `access.sqlite` (Authoritative Workspace Membership Store)

#### 1. `access_meta` (updated columns)
- Add `max_members` (`f("max_members", "POSITIVE")` — `INTEGER NOT NULL CHECK (max_members >= 1)`, applied from `AdmittedWorkspacePolicy`; Pilot 0 = `1` today, `2` at S1).
- Retain `operator_id`, `workspace_id`, `binding_id`, `resource_generation`, `claim_assignment_revision`, `access_epoch`, `effective_access`, `policy_revision`, `restore_generation`, and workspace-wide `session_generation` / `not_before`.
- Retain `issuer` / `subject` / `email_key` strictly as the Primary identity projection; **all runtime authentication and authorization resolve through `workspace_members`**.

#### 2. `workspace_members` (new table — authoritative membership)
| Column | `hosted_ddl.py` Kind | Constraints / Notes |
| --- | --- | --- |
| `member_id` | `ID` | PK. Immutable canonical UUID used in `audit_events.actor_reference` and `workspace_member_profiles`. Initial provisioned Primary sets `member_id = access_meta.operator_id` so legacy single-operator audit rows resolve cleanly. |
| `operator_id` | `ID` | NOT NULL (matches `access_meta.operator_id`). |
| `issuer` | `REF` | NOT NULL (verified realm alias, e.g. `identity-epmdemo-v1`). |
| `subject` | `TEXT` (`ck_subject`) | NOT NULL (`typeof(subject)='text' AND length(subject) BETWEEN 1 AND 1024`). |
| `email_key` | `EMAIL` | NOT NULL (provider-qualified normalized email). |
| `display_name` | `NAME` | NOT NULL (`ck_safe_label`, 1..120 chars; sanitized non-email UTF-8). |
| `role` | `CODE` | NOT NULL; `c("role", "primary administrator editor reader")`. |
| `status` | `CODE` | NOT NULL; `c("status", "active removed")`. |
| `session_generation` | `REV` | NOT NULL, starts at `1`. Incremented on removal or member-scoped "Sign out all devices". |
| `invited_by_member_id` | `ID` | Nullable, FK `workspace_members(member_id)` (`NULL` for initial provisioned Primary or break-glass Primary). |
| `joined_at` | `TIME` | NOT NULL (UTC epoch ms). |
| `removed_at` | `TIME` | Nullable (`CHECK ((status = 'active') = (removed_at IS NULL))`). |
| `removed_by_member_id` | `ID` | Nullable, FK `workspace_members(member_id)` (self-ID on self-leave; `NULL` on Admin break-glass). |
| `revision` | `REV` | NOT NULL, starts at `1` (optimistic concurrency). |

**SQLite indexes & triggers:**
- `UNIQUE (operator_id, issuer, subject) WHERE status = 'active'`
- `UNIQUE (operator_id, email_key) WHERE status = 'active'`
- `UNIQUE (operator_id) WHERE role = 'primary' AND status = 'active'`
- `BEFORE UPDATE` immutability trigger (`workspace_members_immutable`): forbids changing `member_id`, `operator_id`, `issuer`, `subject`, `email_key`, `joined_at`, or `invited_by_member_id`; forbids `OLD.status = 'removed'` → `NEW.status = 'active'` resurrection; requires `NEW.revision = OLD.revision + 1` on any mutation; forbids `DELETE`.

#### 3. `workspace_member_invites` (new table — single-use team invitations)
| Column | `hosted_ddl.py` Kind | Constraints / Notes |
| --- | --- | --- |
| `invite_id` | `ID` | PK. |
| `operator_id` | `ID` | NOT NULL. |
| `email_key` | `EMAIL` | NOT NULL. |
| `initial_display_name` | `NAME` | Nullable (`ck_safe_label` when non-null). |
| `role` | `CODE` | NOT NULL; `c("role", "administrator editor reader")` (`primary` cannot be invited via normal team invite). |
| `token_hash` | `HASH` | NOT NULL, UNIQUE (SHA-256 of high-entropy single-use invite secret; plaintext never stored). |
| `state` | `CODE` | NOT NULL; `c("state", "pending claimed revoked expired")`. |
| `invited_by_member_id` | `ID` | NOT NULL, FK `workspace_members(member_id)`. |
| `claimed_member_id` | `ID` | Nullable, FK `workspace_members(member_id)` (`CHECK ((state = 'claimed') = (claimed_member_id IS NOT NULL AND claimed_at IS NOT NULL))`). |
| `created_at` | `TIME` | NOT NULL. |
| `expires_at` | `TIME` | NOT NULL (`created_at + 7 days`; `CHECK (expires_at > created_at)`). |
| `claimed_at` | `TIME` | Nullable. |
| `revoked_at` | `TIME` | Nullable (`CHECK ((state = 'revoked') = (revoked_at IS NOT NULL))`). |
| `delivery_mode` | `CODE` | NOT NULL; `c("delivery_mode", "link_only email_queued email_sent email_failed")`. |
| `revision` | `REV` | NOT NULL. |

**SQLite indexes & triggers:**
- `UNIQUE (operator_id, email_key) WHERE state = 'pending'`
- `BEFORE UPDATE` terminal-state trigger (`workspace_member_invites_terminal`): forbids mutating `invite_id`, `operator_id`, `email_key`, `role`, `token_hash`, `created_at`, `expires_at`; forbids transitions out of terminal states (`claimed`, `revoked`, `expired`); forbids `DELETE`.

#### 4. `primary_transfer_requests` (new table — two-step Primary custody transfer)
| Column | `hosted_ddl.py` Kind | Constraints / Notes |
| --- | --- | --- |
| `transfer_id` | `ID` | PK. |
| `operator_id` | `ID` | NOT NULL. |
| `from_member_id` | `ID` | NOT NULL, FK `workspace_members(member_id)`. |
| `to_member_id` | `ID` | NOT NULL, FK `workspace_members(member_id)`; `CHECK (from_member_id != to_member_id)`. |
| `state` | `CODE` | NOT NULL; `c("state", "pending completed cancelled declined expired")`. |
| `initiated_challenge_id` | `ID` | NOT NULL, FK `source_recent_challenges(challenge_id)`. |
| `accepted_challenge_id` | `ID` | Nullable, FK `source_recent_challenges(challenge_id)` (`CHECK ((state = 'completed') = (accepted_challenge_id IS NOT NULL))`). |
| `created_at` | `TIME` | NOT NULL. |
| `expires_at` | `TIME` | NOT NULL (`created_at + 72 hours`; `CHECK (expires_at > created_at)`). |
| `resolved_at` | `TIME` | Nullable (`CHECK ((state = 'pending') = (resolved_at IS NULL))`). |
| `revision` | `REV` | NOT NULL. |

**SQLite indexes & triggers:**
- `UNIQUE (operator_id) WHERE state = 'pending'`
- `BEFORE UPDATE` terminal-state trigger (`primary_transfer_requests_terminal`): freezes immutable fields and forbids transitions out of terminal states (`completed`, `cancelled`, `declined`, `expired`); forbids `DELETE`.

#### 5. `access_break_glass_notices` (new table — Operator-side break-glass cooldown projection)
| Column | `hosted_ddl.py` Kind | Constraints / Notes |
| --- | --- | --- |
| `break_glass_id` | `ID` | PK (matches `admin.sqlite` `break_glass_primary_transfers.break_glass_id`). |
| `operator_id` | `ID` | NOT NULL. |
| `target_kind` | `CODE` | NOT NULL; `c("target_kind", "promote_admin rebind_email")`. |
| `target_member_id` | `ID` | Nullable, FK `workspace_members(member_id)`. |
| `cooldown_ends_at` | `TIME` | NOT NULL. |
| `state` | `CODE` | NOT NULL; `c("state", "cooldown_pending vetoed executed cancelled")`. |
| `veto_challenge_id` | `ID` | Nullable, FK `source_recent_challenges(challenge_id)`. |
| `created_at` | `TIME` | NOT NULL. |
| `resolved_at` | `TIME` | Nullable. |
| `revision` | `REV` | NOT NULL. |

- `UNIQUE (operator_id) WHERE state = 'cooldown_pending'` — ensures at most one active break-glass cooldown notice per workspace.

#### 6. `source_login_attempts` & `access_sessions` (updated columns, triggers & caps)
- **`source_login_attempts`:** Add nullable `invite_id ID NULL REFERENCES workspace_member_invites(invite_id)` so workspace-origin `/auth/invite` links bind the specific invite into the browser-challenged login attempt without carrying the raw invite token across redirects.
- **`access_sessions`:**
  - Add `member_id ID NOT NULL REFERENCES workspace_members(member_id)` and `member_session_generation REV NOT NULL`.
  - Extend `access_sessions_immutable` trigger to freeze `member_id` and `member_session_generation` alongside `session_hash`, `csrf_hash`, `actor_subject`, `handoff_id`, `generation`, `access_epoch`, `issued_at`, `session_id`, and `managed_session_id`.
  - Request validation checks **all** of: `access_meta.effective_access == 'enabled'`, `session.access_epoch == access_meta.access_epoch`, `session.generation == access_meta.session_generation`, `member.status == 'active'`, `session.member_session_generation == member.session_generation`, `session.revoked_at IS NULL`, `session.expires_at > now`, and `session.managed_valid_until > now`.
  - **Per-member H03 session cap (`LIVE_SESSION_CAP = 16` per `member_id`):** Retains H03's explicit interactive `cap_form` device-replacement flow (`SessionLimitReached` `409`), scoping `DestinationIdentity._issue()`, `cap_devices()`, `device_rows()`, `RenewalAdmission`, and pending login attempt bounds to `member_id`. Replacing a chosen device propagates `SessionReceipt.replaced_device_managed_id` to `CentralHandoffs.acknowledge()`, keeping `admin.sqlite` `managed_identity_sessions` strictly synchronized with zero orphaned sessions.
- **`access_receipts.kind` CHECK:** Extend with `create_member_invite`, `revoke_member_invite`, `claim_member_invite`, `change_member_role`, `remove_member`, `revoke_member_sessions`, `initiate_primary_transfer`, `cancel_primary_transfer`, `decline_primary_transfer`, `complete_primary_transfer`, `stage_break_glass_notice`, `veto_break_glass_transfer`, `break_glass_primary_transfer`.

---

### 4.3 Admin `admin.sqlite` (Central Login Routing Index, Policy & Break-Glass)

`admin.sqlite` **never** becomes the normal mutation authority for team roles (D7). Four targeted schema updates support policy caps, Central Login routing, and audited break-glass:

#### 1. `workspace_policies` & `workspace_subscriptions` (`max_members` symmetry)
- Add `f("max_members", "POSITIVE")` (`INTEGER NOT NULL CHECK (max_members >= 1)`) to `workspace_policies` (Pilot = `1` today, `2` at S1, Starter/Growth/Pro = `5`, Business = `10`, Custom = explicit positive integer).
- Add `f("effective_max_members", "POSITIVE", nullable=True)` to `workspace_subscriptions`, updating `ck_sub_effective_snapshot` and `ck_sub_confirmed` in `admin_0001_initial.py` so the effective snapshot mirrors `effective_max_units`.
- Add `max_members: PositiveInt` to `AdmittedWorkspacePolicy`, `AppliedPolicySnapshot`, and `ApplyPolicy`.

#### 2. `workspace_member_routing` (many-to-many schema, clean PK, expiry & reservation lease)
| Column | `hosted_ddl.py` Kind | Constraints / Notes |
| --- | --- | --- |
| `routing_id` | `ID` | PK (decoupled from `invite_id` and `member_id` so claim activation never mutates a PK). |
| `operator_id` | `ID` | NOT NULL, FK `operators(operator_id)`. |
| `invite_id` | `ID` | Nullable (set while `status = 'invited'`; retained for audit trace after claim). |
| `member_id` | `ID` | Nullable while `status = 'invited'`; NOT NULL when `status IN ('active', 'removed')`. |
| `issuer` | `REF` | NOT NULL. |
| `subject` | `TEXT` (`ck_subject`) | Nullable while `status = 'invited'`; NOT NULL when `status = 'active'`. |
| `email_key` | `EMAIL` | NOT NULL. |
| `role` | `CODE` | NOT NULL (`c("role", "primary administrator editor reader")`). Informational mirror; never trusted over `access.sqlite`. |
| `status` | `CODE` | NOT NULL (`c("status", "invited active removed")`). |
| `expires_at` | `TIME` | Nullable (`CHECK (status != 'invited' OR expires_at IS NOT NULL)` — mirrors invite 7-day TTL so expired invites never wedge an email). |
| `reservation_expires_at` | `TIME` | Nullable (60s lease set on `ReserveMemberRouting`, cleared to `NULL` once Operator confirms local commit via `SyncMemberRouting`; prevents post-reserve crash leaks). |
| `claimed_at` | `TIME` | Nullable. |
| `updated_at` | `TIME` | NOT NULL. |
| `source_revision` | `REV` | NOT NULL (monotonic sync fence per `(operator_id, routing_id)` from `access.sqlite`). |

**Key constraints & removable v1 single-workspace guards:**
- `CHECK ((status = 'invited' AND invite_id IS NOT NULL AND member_id IS NULL) OR (status IN ('active', 'removed') AND member_id IS NOT NULL))`
- `UNIQUE (operator_id, invite_id) WHERE invite_id IS NOT NULL`
- `UNIQUE (operator_id, member_id) WHERE member_id IS NOT NULL`
- **v1 single-workspace guards (cleanly droppable in v2 for multi-workspace membership):**
  - `UNIQUE (issuer, subject) WHERE status = 'active'`
  - `UNIQUE (email_key) WHERE status IN ('active', 'invited')` (maintained cleanly by sweeping rows with `expires_at <= now` or `reservation_expires_at <= now` inside every admission transaction before insert/update).

#### 3. `break_glass_primary_transfers` & `operations.kind`
- Add `'stage_break_glass_primary_transfer'`, `'break_glass_primary_transfer'`, and `'cancel_break_glass_primary_transfer'` to `operations.kind` CHECK in `admin_0001_initial.py`.
- Add `break_glass_primary_transfers` table (`break_glass_id ID PK`, `operator_id ID FK`, `operation_id ID FK`, `target_kind CODE`, `target_member_id ID NULL`, `target_email_key EMAIL NULL`, `reason_ref REF`, `emergency_override BOOLEAN`, `initiated_by_admin_id ID`, `cooldown_ends_at TIME`, `state CODE` in `('cooldown_pending', 'vetoed', 'pending_claim', 'completed', 'cancelled')`, `created_at TIME`, `resolved_at TIME NULL`, `revision REV`, `UNIQUE (operator_id) WHERE state IN ('cooldown_pending', 'pending_claim')`).

#### 4. `operators` & `login_handoffs`
- Add `assignment_revision REV NOT NULL` (or preserve `operators.revision` solely for assignment epochs while moving Primary projection timestamps/sync updates off `operators.revision` — see Section 4.1) so normal Primary transfers update `operators.email_key`/`subject` projection without invalidating `access_meta.claim_assignment_revision`.
- Add `actor_issuer`, `actor_subject`, and `member_id_hint` to `login_handoffs` so Central Login issues acting-member-bound handoffs for any `status IN ('active', 'invited')` row in `workspace_member_routing`.

---

### 4.4 Business `property-management.sqlite` (Portable Display Names, Per-User State & Audit)

#### 1. `workspace_member_profiles` (new non-secret display table)
| Column | Type | Constraints / Notes |
| --- | --- | --- |
| `member_id` | `TEXT` | PK (canonical 36-char lowercase UUID matching `access.sqlite` `workspace_members.member_id`). |
| `display_name` | `TEXT` | NOT NULL (1..120 chars; `CHECK (instr(display_name, '@') = 0)` + no control chars). |
| `status_label` | `TEXT` | NOT NULL; `CHECK (status_label IN ('active', 'former', 'legacy_operator'))`. |
| `created_at` | `TEXT` | NOT NULL (UTC ISO 8601). |
| `updated_at` | `TEXT` | NOT NULL (UTC ISO 8601). |
| `archived_at` | `TEXT` | Nullable (set when member is removed; row is retained forever so historical audit entries stay human-readable). |

**Strict privacy, sanitization & two-DB reconciliation rules:**
- **Zero auth PII:** Zero emails, Firebase subjects, roles, session references, or credentials ever enter `workspace_member_profiles` or any other table in `property-management.sqlite` (D11).
- **Deterministic sanitization:** Before inserting/updating `display_name` (from inviter input or Google profile on claim), trim whitespace, strip control characters, and reject/sanitize email-like strings containing `@` (falling back deterministically to `"Team Member"` if Google returns blank or an email address as display name).
- **Two-DB consistency (never pretending cross-DB atomicity):** `access.sqlite` always commits first as authoritative state; the Operator then performs an idempotent upsert into `workspace_member_profiles` in `property-management.sqlite` (skipped when `recovery_mode = True`). Container startup reconciliation and post-restore activation reconcile any missing or drifted profile rows directly from `access.sqlite`.
- **Detached portable export legacy resolution:** Provisioning sets the initial Primary's `member_id = access_meta.operator_id` (and for any pre-existing workspace with a distinct Primary UUID, reconciliation seeds a `workspace_member_profiles` row keyed by `operator_id` with `status_label = 'legacy_operator'`). Because `workspace_metadata` does not store `operator_id`, keying the initial Primary profile by `operator_id` guarantees detached local imports resolve legacy `audit_events.actor_reference = <operator_id>` to a human name with zero `access.sqlite` dependency.

#### 2. `audit_events` (unchanged schema, enriched attribution)
- Keep existing `actor_kind = 'hosted_operator'` and canonical UUID validation (`validate_actor_reference`).
- In hosted multi-user requests, `OperatorActor` (`app/platform/actor_context.py`) binds `actor_reference = current_member.member_id` (a canonical UUID) alongside hosted metadata (`member_id`, `display_name`, `role`, `capabilities`).
- `audit/api/router.py` resolves `actorDisplayName` and `actorStatus` (`"active"` | `"former"` | `"legacy_operator"`) via a **single batched `WHERE member_id IN (...)` query** on `workspace_member_profiles` (zero N+1 queries).

#### 3. `operator_preferences` (per-member key)
- Retain `id TEXT PRIMARY KEY` and widen `CHECK (id = 'workspace')` to allow `'workspace'` (standalone local mode) **or** a canonical 36-char lowercase UUID (`member_id` in hosted multi-user mode).
- Update `operator/infrastructure/schema_validation.py` (`entity_id == "workspace"` checks at L568/L618) to accept `'workspace'` or canonical UUIDs and scope `OperatorService` preference reads/writes by `actor.member_id` (falling back to `'workspace'` in standalone mode).
- `Reader` holds `preferences.self.write` for `PUT /api/operator/preferences` scoped strictly to their own `id = current_member.member_id`.

#### 4. `operator_recovery_records` & `draft_leases` (private per-member drafts & crash-safe removal)
- Add `owner_member_id TEXT NULL` to `operator_recovery_records` (`NULL` in standalone local mode; NOT NULL canonical UUID in hosted mode) and index `(owner_member_id, status, saved_at, id)`.
- Update `operator/domain/models.py` and `operator/infrastructure/schema_validation.py` from workspace-wide `MAX_ACTIVE_RECOVERY = 100` to **`MAX_ACTIVE_RECOVERY_PER_MEMBER = 50`** and **`MAX_ACTIVE_RECOVERY_WORKSPACE = 250`**.
- Ordinary members query, edit, prepare, reconcile, and discard **only** rows where `owner_member_id == current_member.member_id`.
- **`ManagedDraftLeases` updates (`managed_draft_leases.py`, `draft_leases.py`):**
  - Raise `MAX_LEASES` from `128` to **`256`** (above the `250`-draft ceiling).
  - Prune stale leases by checking `member.status = 'active'` AND `s.member_session_generation = m.session_generation` (in addition to workspace `s.generation`).
  - Enforce ownership on lease acquisition (`owner_member_id == current_member.member_id`), permitting `primary` and `administrator` (`recovery.orphaned.reconcile`) to acquire a lease on a `status = 'outcome_unknown'` draft only when `owner_member_id` is `status = 'removed'` in `access.sqlite`.
- **Crash-safe two-phase draft cleanup on member removal (preserving Tier-2 validators):**
  1. **Phase 1 (`access.sqlite`):** Atomically mark member `removed`, increment `member.session_generation`, revoke all their `access_sessions`, and cancel any open `primary_transfer_requests` involving them.
  2. **Phase 2 (`property-management.sqlite`):** Through `OperatorService` (writing correlated `operator_operations` + `audit_events` with monotonic `resulting_revision = expected_revision + 1` so Tier-2 `schema_validation.py` stays strictly valid!), discard all `status = 'active'` drafts owned by `member_id`, and expire their `draft_leases`. Leave `status = 'outcome_unknown'` drafts intact for **Orphaned Pending Reconciliations** (`recovery.orphaned.reconcile`).
  3. **Idempotent crash recovery:** If a crash interrupts between Phase 1 and Phase 2 (or occurs during `recovery_mode = True`), startup reconciliation and a lazy sweep on next recovery listing finish discarding any remaining `status = 'active'` drafts owned by `'removed'` members via `OperatorService`.
- **Uniform `409` optimistic conflict enrichment:** Add a shared backend helper (`app/platform/conflict_attribution.py`) invoked by `domain_problem(..., status_code=409)` whenever `(entity_type, entity_id)` context is supplied. It runs 1 indexed lookup on `audit_events` (`ORDER BY occurred_at DESC, id DESC LIMIT 1`) joined with `workspace_member_profiles` to attach optional `lastUpdatedByDisplayName` and `lastUpdatedAt` to the `409` JSON payload uniformly across domain routers.

---

## 5. Unix-Socket Relay Protocols & Core Lifecycles

### 5.1 Typed `SO_PEERCRED` Unix-Socket RPC Contracts (`host_agent`)

Operator ↔ Admin/Central communication uses **length-prefixed JSON RPC frames over `SO_PEERCRED`-verified Unix sockets** mediated by `host_agent/infrastructure/identity_relay.py` (strictly respecting `MAX_FRAME` bounds, Ed25519 signing, and closed Pydantic union allowlists — zero HTTP `/internal/*` endpoints):

1. **Operator → Central/Admin (`SourceReturnRelay` / `HandoffRequest` union in `handoff_channel.py`):**
   - `ReserveMemberRouting` → `ReserveMemberRoutingReply`: Synchronous admission check before committing a new/reissued invite in `access.sqlite`. Inside one `IMMEDIATE` transaction on `admin.sqlite`, Admin:
     1. Sweeps any expired routing rows (`status = 'invited' AND (expires_at <= now OR (reservation_expires_at IS NOT NULL AND reservation_expires_at <= now))`) to `status = 'removed'`.
     2. Supersedes any prior `status = 'invited'` row for the **same `(operator_id, email_key)`** (preventing self-collision on invite reissue).
     3. Rejects with `member_email_unavailable` (`409`, non-enumerating) if any other workspace holds `status IN ('active', 'invited')` for `email_key` (v1 D2 guard).
     4. Inserts/updates the `workspace_member_routing` row with `status = 'invited'`, `invite_id`, `expires_at`, and a short **60-second `reservation_expires_at` lease** (preventing permanent email wedging if Operator crashes before committing `access.sqlite`).
   - `ActivateMemberRouting` → `ActivateMemberRoutingReply`: Synchronous admission check during invite claim **BEFORE** Operator commits `workspace_members` or mints a session. Keyed by idempotency `claim:<invite_id>`, Admin atomically sweeps expired invites, verifies `UNIQUE (issuer, subject) WHERE status = 'active'` across all workspaces (v1 D2 guard — catching a user whose Google `subject` is already active in another workspace under a different email alias!), transitions the `routing_id` row from `invited` → `active` with `(member_id, issuer, subject, claimed_at)`, and clears `reservation_expires_at`.
   - `SyncMemberRouting` → `SyncMemberRoutingReply`: Monotonic `source_revision`-fenced sync used to confirm invite reservation commit (clearing `reservation_expires_at`), report invite revocation/expiry, sync role changes/member removals/normal Primary transfers, and report Primary break-glass vetoes.
2. **Admin → Operator (`IdentityRelay` / `SOURCE_ACTIONS` / `SourceCommand`):**
   - Extend `SOURCE_ACTIONS` with `"stage_break_glass_primary_transfer"`, `"break_glass_primary_transfer"`, and `"cancel_break_glass_primary_transfer"` (Ed25519-signed `SourceCommand` with `idempotency_key` and canonical `semantic_hash`).
3. **Outage failure semantics:**
   - Invite creation and invite claim **fail closed** (`503 identity_routing_unavailable`) if Admin is unreachable so D2's 1-workspace guard is never bypassed.
   - Member removal, role change, member-scoped sign-out, and normal Primary transfer **commit immediately in `access.sqlite` first** (zero Admin dependency for instant security enforcement) and push `SyncMemberRouting` asynchronously with startup/hourly watchdog reconciliation until acknowledged.

### 5.2 Invitation & Claim Lifecycle (Workspace-Origin Browser-Bound Handshake)

```mermaid
sequenceDiagram
    participant Inviter as "Primary or Admin Browser"
    participant Op as "Operator Container (DestinationHTTP + access.sqlite)"
    participant Relay as "Admin and Central (SO_PEERCRED RPC + admin.sqlite)"
    participant Invitee as "Invitee Browser"

    Inviter->>Op: "POST /api/hosted/team/invites (email, role, displayName, idempotencyKey)"
    Op->>Op: "Check capability and max_members (active + unexpired pending)"
    Op->>Relay: "RPC ReserveMemberRouting (60s lease, sweeps expired, supersedes same-workspace)"
    Relay-->>Op: "ReserveMemberRoutingReply (routing_id)"
    Op->>Op: "Commit workspace_member_invites (token_hash, 7d TTL, revoke prior) + access_audit"
    Op->>Relay: "RPC SyncMemberRouting (confirm commit, clear 60s reservation lease)"
    Op-->>Inviter: "201 Created + copy-once inviteUrl (https://slug/auth/invite?token=...)"

    Invitee->>Op: "GET https://slug/auth/invite?token=... (Referrer-Policy: no-referrer, no-store)"
    Op->>Op: "Verify token_hash unexpired, insert source_login_attempts(invite_id), set __Host-epm-source-challenge"
    Op-->>Invitee: "303 Redirect to https://login/auth/start?flow=source_attempt_id (no raw invite token in URL)"
    Invitee->>Relay: "Authenticate on login.epmdemo.xyz (Google or email-link)"
    Relay->>Relay: "Verify email_key matches workspace_member_routing + no conflicting active workspace"
    Relay-->>Invitee: "Browser-bound single-use login_handoff POST/redirect to https://slug/auth/complete"
    Invitee->>Op: "Redeem handoff + __Host-epm-source-challenge"
    Op->>Op: "Verify challenge, source_login_attempts.invite_id, email_key match, max_members"
    Op->>Relay: "RPC ActivateMemberRouting (sync issuer+subject uniqueness check, idempotent)"
    Relay-->>Op: "ActivateMemberRoutingReply (activated)"
    Op->>Op: "Commit claim invite + insert workspace_members + mint access_sessions (member_id)"
    Op->>Op: "Idempotent upsert workspace_member_profiles (sanitized display_name)"
    Op-->>Invitee: "Set __Host-epm-session cookie and redirect to Home"
```

- **Raw token hygiene:** `GET /api/hosted/team/invites` never returns raw secrets; `/auth/invite` redacts query strings in `hosted_logging`, sets `Referrer-Policy: no-referrer` and `Cache-Control: no-store`, and redirects to `login.epmdemo.xyz` carrying only the opaque `source_attempt_id` (`flow`), never the invite token.
- **Reissue & expiry:** Reissue atomically revokes the prior pending invite in `access.sqlite`, creates a new `invite_id` + `token_hash`, and supersedes the same-workspace `workspace_member_routing` row via `ReserveMemberRouting`. Expired invites (`now >= expires_at`) are rejected at claim time and excluded from `max_members` and `workspace_member_routing` immediately.
- **Re-inviting a former member:** Always inserts a **new `member_id` UUID** in `workspace_members` (`session_generation = 1`) and a new row in `workspace_member_profiles`; the removed row remains immutable (`status = 'removed'`).

### 5.3 Two-Step Primary Transfer Lifecycle

All Primary transfer mutations reuse H03/H05's two-step `SourceSessions.begin_recent()` / `consume_recent()` protocol (`<= 5 min` / `300,000 ms` `ck_recent_lifetime` bound to `exact_request_hash`). In v1, step-up requires **Google re-authentication** (matching `CentralSessionAuthority.complete_google()`); `email_link`-only accounts fail closed with `409 google_step_up_required` until `email_link` step-up is explicitly added to `CentralSessionAuthority`.

1. **Initiate Step-Up & Request:**
   - `POST /api/hosted/team/primary-transfer/begin-initiate` (caller: active `primary`, body `{toMemberId}`): validates target is an existing active `administrator` (or any existing active member if zero active `administrator`s exist), computes `exact_request_hash = sha256(canonical_json({action: "initiate_primary_transfer", operator_id, to_member_id}))`, creates `source_recent_challenges` row (`<= 5 min` TTL), and returns `{challengeId, stepUpUrl}`.
   - `POST /api/hosted/team/primary-transfer` (body `{toMemberId, challengeId, recentAuthGrant, idempotencyKey}`): calls `consume_recent(exact_request_hash)`, inserts one `primary_transfer_requests` row (`state = 'pending'`, `expires_at = now + 72h`), and writes `access_audit`.
   - `DELETE /api/hosted/team/primary-transfer/{transferId}`: `Primary` can cancel anytime before acceptance. Removing or demoting the target (when other Admins exist) cancels the pending transfer atomically in the same `access.sqlite` transaction.
2. **Accept Step-Up & Atomic Swap (or Decline):**
   - `POST /api/hosted/team/primary-transfer/{transferId}/begin-accept` (caller: `to_member_id`): computes `exact_request_hash = sha256(canonical_json({action: "complete_primary_transfer", operator_id, transfer_id}))` and returns `{challengeId, stepUpUrl}`.
   - `POST /api/hosted/team/primary-transfer/{transferId}/accept` (body `{challengeId, recentAuthGrant, revokeOutgoingOtherSessions, idempotencyKey}`) or `.../decline`:
     - In **one `IMMEDIATE` transaction** on `access.sqlite`: verify `consume_recent(exact_request_hash)`, `state == 'pending'`, `now < expires_at`, `from_member_id` still active `primary`, and `to_member_id` still active; demote `from_member_id` → `administrator` (optionally incrementing `from_member_id`'s `session_generation` & revoking their other sessions); promote `to_member_id` → `primary` (preserving `UNIQUE (operator_id) WHERE role = 'primary' AND status = 'active'`); update `access_meta` Primary projection (`email_key`/`subject`) **without** advancing `claim_assignment_revision`; mark transfer `completed` + write `access_receipts` + `access_audit`.
     - Push `SyncMemberRouting` to `admin.sqlite` updating `workspace_member_routing` and `operators` Primary projection without breaking `assignment_revision`.

### 5.4 Audited Platform Admin Primary Break-Glass (`H06 D10`)

If the `Primary` permanently loses access to their identity provider account:

1. **Out-of-band verification & staging (`stage_break_glass_primary_transfer`):**
   - Operational owner verifies ownership and records written consent per `H06 D10`.
   - Platform Admin (Google + TOTP MFA + recent auth `<= 15 min`, mounted on `ADMIN_SEC002_ROUTES` under `SharedIdentityManifest` `route_policy = "separate_exact_host_method_allowlists_v5"`) creates a `break_glass_primary_transfers` row in `admin.sqlite` naming either:
     - `target_kind = 'promote_admin'` (`target_member_id` of an existing active `administrator`, preferred), OR
     - `target_kind = 'rebind_email'` (replacement verified `target_email_key` when zero active `administrator`s exist).
   - Dispatches signed `stage_break_glass_primary_transfer` via `IdentityRelay` to insert `access_break_glass_notices` (`state = 'cooldown_pending'`, `cooldown_ends_at = now + 7 days`, or immediate execution only when explicit documented emergency justification is recorded in `admin_audit`).
2. **7-Day Workspace Banner & Primary Veto Path:**
   - While `state == 'cooldown_pending'`, the Operator workspace renders a persistent top-level banner to the active `Primary` with a **"Cancel transfer (I still have access)"** action.
   - Vetoing requires Primary step-up (`<= 5 min`), transitions `access_break_glass_notices.state` → `'vetoed'`, writes `access_audit`, and pushes `SyncMemberRouting` to mark `break_glass_primary_transfers.state = 'vetoed'` + `admin_audit` — blocking execution permanently.
3. **Execution after Cooldown (or Emergency Override):**
   - **Race guards:** Atomically cancels any open `primary_transfer_requests` row in `access.sqlite`. If a `promote_admin` target was removed or demoted during cooldown, transitions `break_glass_primary_transfers` to `'cancelled'` and fails closed.
   - **Case A (`promote_admin`):** Signed `break_glass_primary_transfer` command in one `access.sqlite` `IMMEDIATE` transaction demotes/removes the unreachable Primary (revoking all their sessions and incrementing their `session_generation`), promotes `target_member_id` → `primary`, updates `access_meta` Primary projection, marks notice `'executed'`, and writes `access_audit` + `admin_audit`.
   - **Case B (`rebind_email`, zero active Admins):** Preserves `workspace_members.subject NOT NULL` and the 1-Primary invariant by executing a **fenced H03 rebind+claim**: Admin disables/fences the workspace (revoking all sessions via `access_meta.session_generation` & advancing `operators.assignment_revision` + `access_meta.claim_assignment_revision` together), marks `break_glass_primary_transfers.state = 'pending_claim'`, and issues a single-use replacement Primary claim invitation bound to `target_email_key`. Only when the replacement Primary authenticates and claims with a verified `(issuer, subject)` does `access.sqlite` atomically mark the unreachable Primary `removed`, insert the new active `primary` row, and re-enable workspace access.
   - **No offline decrypt:** Admin never reads or decrypts business SQLite or R2 evidence blobs at any point.

---

## 6. Cross-Cutting Platform Interactions

### 6.1 `STORAGE-001` R2 Evidence Storage Compatibility
- Because `STORAGE-001` wraps evidence blobs under a per-workspace KEK (`operator-workspace-kek` in GCP Cloud KMS via `epm-blob-proxy`), **zero per-user key wrapping or re-encryption is needed** when team members join, change roles, or leave.
- Every download (`GET /api/files/{id}`, including `Range` playback) passes through session & capability validation (`files.read`, allowed for all 4 roles) before streaming decrypted bytes with `Cache-Control: no-store`.
- Uploads and `POST /api/hosted/settings/verify-evidence` require `files.write` (`primary`, `administrator`, `editor`). True workspace erasure (`POST /api/hosted/settings/erasure`) remains `primary`-only.

### 6.2 `H05` Backup, Restore & Portable Export Safety
- **Access authority preserved:** Restoring `property-management.sqlite` to an earlier backup point **never** touches `access.sqlite` `workspace_members` or `workspace_member_invites`. A removed user can never be revived by restoring a backup taken before their removal.
- **H05 all-session epoch fence preserved:** Consistent with `hosted_recovery.py` and `SourceLifecycle._drain()` / `_verify_restore_binding()`, confirming a restore (`workspace.recovery.restore`, `primary`-only) revokes **all** live sessions across **all** members (including the restoring Primary) and increments workspace-wide `access_epoch`, `session_generation`, `not_before`, and `restore_generation`. Any open `primary_transfer_requests` row is atomically cancelled on restore so custody transfers cannot race an epoch change; the Primary re-authenticates cleanly into the new `access_epoch` to accept the restore.
- **Profile reconciliation after restore:** Restore activation (and container startup reconciliation) idempotently upserts `workspace_member_profiles` rows from `access.sqlite` for every active member missing from the restored DB and sets `status_label = 'former'` for any profile whose `member_id` is `'removed'` in `access.sqlite`.
- **Hosted portable export (`POST /api/hosted/settings/export`, `primary`-only):** Mounted under `DestinationHTTP` gated by `workspace.export.full` (keeping `/api/workspace` permanently in `FORBIDDEN_PREFIXES`). Includes `workspace_member_profiles` (non-secret display names only, including initial Primary `member_id = operator_id` for legacy history readability) and excludes `access.sqlite`, emails, subjects, invites, and sessions. `StreamedPortableExporter._stream_validate_export_archive()` in `portable_export.py` validates `workspace_member_profiles` schema integrity and zero-email/zero-PII compliance before finalizing any export archive.

### 6.3 `SUB-001`–`SUB-006` Subscription & `max_members` Enforcement
- `AdmittedWorkspacePolicy`, `AppliedPolicySnapshot`, and `ApplyPolicy` carry non-null positive `max_members` alongside `max_units`, applied via `apply_policy` under the shared workspace guard.
- **No hard refusal on `max_members` downgrade:** Unlike `max_units`, `SourceLifecycle._apply_policy()` MUST NOT refuse an `apply_policy` command when `active_members > change.max_members`.
- **Invite gate:** Creating or claiming an invite checks `count(active members) + count(unexpired pending invites) < access_meta.max_members` inside the `IMMEDIATE` transaction on `access.sqlite`.
- **Downgrade grandfathering (`SUB-003` parity):** If a workspace has 5 active members and transitions to a plan with `max_members = 2`, existing members stay active; `Settings → Team` displays an overage banner (`5 of 2 team seats in use — remove members or upgrade before inviting new members`), and new invites return `409 seat_limit_reached` until total active + unexpired pending drops below `max_members`.
- **Subscription expiry (`SUB-006`):** All workspace members enter the restricted read-only window; portable export remains `primary`-only.

### 6.4 Workspace Data Auditing (`python -m app.workspace_audit`)
Extend the shared validator registry (`app/workspace_audit`) with read-only checks covering:
- **Standalone business store (`property-management.sqlite`):** Valid `workspace_member_profiles` rows (canonical UUID PK, non-empty `display_name` with zero `@`/secret patterns, valid `status_label`), valid `operator_preferences.id` (`'workspace'` or canonical UUID), valid `operator_recovery_records.owner_member_id` and per-member/workspace draft counts (`<= 50/member`, `<= 250/workspace`), and `audit_events.actor_reference` UUID integrity.
- **Hosted cross-store check (`access.sqlite` ↔ `property-management.sqlite` ↔ `admin.sqlite`):** Exactly one active `primary` per enabled workspace; every active `access_sessions.member_id` references an active member with matching `member_session_generation`; active `workspace_members` match `workspace_member_profiles`; `workspace_subscriptions.effective_max_members` matches `access_meta.max_members` when confirmed; `workspace_member_routing` agrees with `access.sqlite` active/unexpired-pending members (flagging unsynced drift explicitly without failing standalone audits).

---

### Planned owner financial capabilities

[Owner accounting authority](owner-accounting/FINANCIAL_INVARIANTS.md#4-authority-and-execution) adds explicit capabilities beyond ordinary Finance writes. Ordinary Editor may prepare, Administrator and Primary may confirm ordinary financial decisions and control statement disclosure. Primary alone handles exceptional reserve releases, excess-payment exceptions and restore clearance. Apply the onboarding restriction across all alternate routes. Recheck actor, capability, session, restore generation and reviewed selection for each financial commit. Bind recent authentication to one action or frozen batch. Require a qualified method and preserve drafts where step-up is unavailable. Generic file access cannot grant owner statement download.

## 7. End-to-End UI & Acceptance Specification

Completion of `SEC-002` requires the full usable Operator UI, Admin UI updates, and Playwright browser acceptance (per `AGENTS.md`). All screens reuse existing `packages/ui` tokens, `.page-tabs`, disclosure bars, confirmation dialogs, Light/Dark themes, and WCAG 2.2 AA focus/keyboard contracts.

### 7.1 Operator Shell, Bootstrap Seam & `Reader` Presentation
- **Backend bootstrap injection seam:** `ManagedBusiness` attaches hosted member context (`member_id`, `display_name`, `role`, `capabilities`) to `OperatorActor` (`app/platform/actor_context.py`). `OperatorService.bootstrap()` accepts an optional `HostedMemberContextProvider` (`None` in standalone mode, so `BootstrapResponse.currentMember` stays `None` while preserving `extra="forbid"`). In hosted mode, the provider returns `currentMember: { memberId, displayName, role, capabilities: string[], pendingPrimaryTransfer?: { transferId, direction: "incoming" | "outgoing", counterpartyName, expiresAt }, pendingBreakGlass?: { breakGlassId, targetKind, cooldownEndsAt } }` using the already-loaded member record + 1 indexed lookup on `primary_transfer_requests` / `access_break_glass_notices`.
- **Frontend capability gate & live `403` refresh hook:**
  - Introduce a shared `useCapability(cap)` hook backed by `bootstrap.currentMember.capabilities`.
  - Extend `checkHostedResponse()` in `application/apps/web/src/app/hosted-session-state.ts` (alongside existing `401` handling, coordinated with `managed-security.tsx`) to detect `403` with `code === "insufficient_role"`, trigger a bootstrap capability refresh, and display a non-destructive inline notice (*"Your workspace role changed; this action is no longer permitted."*) while preserving unsaved form input for copy-out.
- **`Reader` UX (D18):**
  - Shell header displays a restrained **`Read-only (Reader)`** status badge with accessible label.
  - All create, edit, void, archive, approve, upload, and unfinished-draft controls are **omitted** (never left as broken/disabled buttons).
  - Direct navigation to create/edit workflow routes (e.g., `/properties/new`) displays a clear read-only access notice with a `← Back` link.

### 7.2 `Settings → Team` Workflow
Lives as a new Settings section/tab (`Settings → Team`, following `.page-tabs` and D35 disclosure-bar rules, backed by `/api/hosted/team/*`):
1. **Header & Seat Summary:** Shows active + unexpired pending count against `max_members` (e.g., `3 of 5 team seats used`, plus overage notice if grandfathered over cap). Visible in full detail to `Primary` and `Administrator`; `Editor` and `Reader` see only the read-only member names & roles list (no emails, no invite links).
2. **Active Members List:** Each row's summary bar shows `display_name`, role badge (`Primary`, `Administrator`, `Editor`, `Reader`), and `(You)` marker; expanding reveals joined date, last active time, and **scoped actions**:
   - `Primary`: change role (`Administrator` / `Editor` / `Reader`), edit display name, **Sign out all devices** (member-scoped only), and **Remove member** (confirmation dialog naming the member and stating immediate session revocation + draft discard).
   - `Administrator`: same actions strictly for `Editor` and `Reader` rows only (`Primary` and other `Administrator` rows show read-only details).
   - Non-Primary member viewing own row: edit own display name + **Leave workspace** (confirmation dialog; redirects to signed-out notice).
3. **Invite Team Member Form (`Primary` & `Administrator`):**
   - Fields: Email (required), Display name (optional), Role select (`Editor`, `Reader`, plus `Administrator` only when caller is `Primary`).
   - On success: renders a **copy-once invite link panel** (`https://<slug>.epmdemo.xyz/auth/invite?token=...`) with explicit notice (*"This link is shown only once and expires in 7 days. Share it securely with the invited member — they must sign in with `<email>`."*), plus email delivery status once transactional mail is enabled.
4. **Pending Invites List (`Primary` & `Administrator`):** Shows email, role, inviter, expiry date, and **Reissue link** / **Revoke invite** actions scoped to caller's role authority.
5. **Primary Custody Section (`Primary`-only), Incoming Transfer Banner & Break-Glass Veto Banner:**
   - `Primary` sees a **Transfer Primary ownership** disclosure panel selecting an eligible active `Administrator` (or active member if none), explaining that they will become an `Administrator` upon acceptance, triggering Google step-up (`<= 5 min`), and showing **Cancel pending transfer** while open.
   - The named transferee sees a top-of-Settings (and dismissible shell) banner: **"`<Primary Name>` has offered to transfer Primary ownership to you (expires `<time>`)"** with **Review & Accept** (Google step-up + explicit consequence confirmation) and **Decline** actions.
   - If `pendingBreakGlass` is active, `Primary` sees a high-visibility banner showing the cooldown deadline and a step-up-gated **Cancel transfer (I still have access)** veto button.
6. **Orphaned Pending Reconciliations (`Primary` & `Administrator`):** Shown only when removed members left stuck `outcome_unknown` recovery records, offering standard **Check original result** / **Close uncommitted attempt** actions.

### 7.3 Contextual History & Conflict Attribution
- Record **History** panels and `/api/audit/events` display `"By Jane Doe"` (or `"By Jane Doe (former member)"`) instead of generic `"Hosted operator"`.
- Stale-revision `409` conflict banners display `"Updated by Jane Doe at <time> — review latest before saving."`

### 7.4 Admin Portal (`admin.epmdemo.xyz`) Updates
- Operator detail page adds a **Team & Routing** card displaying Primary identity, `active / pending / max_members` summary, and the read-only synced routing roster (`routing_id`, `member_id`, `role`, `status`, `email_key`, `claimed_at`).
- Adds an MFA + step-up gated **Break-Glass Primary Transfer** workflow (explicitly warning of the 7-day cooldown notice and veto window, requiring an `H06 D10` written-consent reference recorded in `admin_audit`, and supporting emergency override with justification).

### 7.5 Isolated Local Dev/Test Fixture Harness
- Behind an explicit non-production test-fixture flag (rejected at startup if `EPM_ENV=production`), provide a dev-only member/role fixture switcher allowing developers and Playwright tests to act as seeded `Primary`, `Administrator`, `Editor`, or `Reader` identities (with step-up simulation, multi-tab downgrade testing, and Primary transfer) without Firebase network dependencies.

---

## 8. Ordered Implementation Slices

Implementation proceeds sequentially in 6 cohesive slices after design approval and prerequisites (`H07`, `SUB-001`–`SUB-004`, `STORAGE-001`). Every slice compiles and passes all existing + new focused regression tests independently before advancing.

| Slice | Target Files & Boundaries | Deliverables & Checkable Acceptance Criteria |
| --- | --- | --- |
| **Slice 1** — Schema, single-member compatibility, capabilities & audit | `application/database/` (`access_0001_initial.py`, `admin_0001_initial.py`, `0001_initial_schema.py`), `docs/database/`, `hosted_access/domain/capabilities.py`, `hosted_access/infrastructure/source_lifecycle.py` (claim Primary seed + `max_members` no-refusal), `destination_identity.py` / `source_sessions.py` (populate `member_id` & `member_session_generation`), `hosted_admin` policy contracts (`max_members` / `effective_max_members`), `workspace_audit.py`. | Add all `SEC-002` tables, `hosted_ddl.py` constraints, immutability/terminal triggers, and `max_members` policy propagation; wire initial Primary `workspace_members` seeding (`member_id = operator_id`) on claim and populate `access_sessions.member_id` + `member_session_generation` so **all existing `hosted_access`, `hosted_admin`, `operator`, and `workspace_audit` tests stay 100% green**; implement centralized `capabilities.py` registry. |
| **Slice 2** — Multi-member auth split, member-scoped revocation, relay/ingress allowlists & backend enforcement | `hosted_access` (`identity_evidence.py`, `central_attempts.py`, `central_login.py`, `central_handoffs.py`, `central_session_authority.py`, `destination_identity.py`, `source_sessions.py`, `operator_entry.py`, `shared_identity_entry.py`, `operator_security.py`, `operator_recovery.py`, `operator_settings.py`, `draft_leases.py`, `managed_draft_leases.py`, `managed_business.py`), `host_agent` (`auth_routes.py` `route_policy` v5, `identity_relay.py` RPC allowlists, `handoff_channel.py`), `operator` (`service.py`, `models.py`, `schema_validation.py`), `platform` (`actor_context.py`, `conflict_attribution.py`), `audit/api/router.py`. | Decouple workspace `IdentityBinding` from acting-member identity; hash `member_id` into `OperatorSecurity.session()` `identity` marker; make `"Sign out all devices"` strictly member-scoped; scope H03 `cap_form` session limit to `16/member_id`; add `ReserveMemberRouting` / `ActivateMemberRouting` / `SyncMemberRouting` & break-glass RPCs to `identity_relay.py` and `ADMIN_SEC002_ROUTES` to `auth_routes.py`; enforce capabilities on all business routers, `ManagedBusiness._commit_guards()` under `self.lock`, `build_draft_lease_router`/`ManagedDraftLeases.claim()`, AND all `DestinationHTTP` routers (`recovery`, `verify-evidence`, `SECURITY_ROUTES`); update `OperatorService` / `schema_validation.py` / `ManagedDraftLeases` for per-member preferences (incl. `Reader`), 50/member & 250/workspace private drafts, and `MAX_LEASES = 256`; wire `OperatorActor` bootstrap provider, batched `audit` `actorDisplayName`, and shared `409` `lastUpdatedByDisplayName`. |
| **Slice 3** — Team lifecycle, workspace-origin invite handshake & two-step Primary transfer | `hosted_access/api/operator_team.py` (mounted under `DestinationHTTP` `/api/hosted/team/*` + `/auth/invite`), `hosted_access/infrastructure/team_service.py`, `hosted_admin/infrastructure/member_routing.py`, `operator_identity_runtime.py`. | Deliver `/auth/invite` browser-challenge handshake (redacted logging, `no-referrer`, no raw token in redirect); race-free two-phase `ReserveMemberRouting` (60s lease, expiry sweep, same-workspace reissue supersede) and synchronous `ActivateMemberRouting` (`(issuer, subject)` check before local commit); role changes; crash-safe two-phase member removal (`access.sqlite` revoke → `OperatorService` active-draft discard + startup sweep + `outcome_unknown` orphan handoff); sanitized `workspace_member_profiles` upsert + startup sync; self-leave; two-step Primary transfer with `begin-initiate`/`begin-accept` `<= 5 min` Google step-up and `assignment_revision` preservation; `max_members` enforcement & downgrade grandfathering. |
| **Slice 4** — Restore reconciliation, hosted export gate, Admin roster & break-glass | `workspace/infrastructure/hosted_recovery.py`, `workspace/infrastructure/portable_export.py`, `hosted_access/api/operator_settings.py` (`/api/hosted/settings/export`), `hosted_admin` (`admin_entry.py`, break-glass service & `break_glass_primary_transfers`), `operator_team.py` (veto endpoint). | Preserve H05 all-session epoch fence on restore, cancel open normal transfers on restore, reconcile `workspace_member_profiles` post-restore; gate `POST /api/hosted/settings/export` by `workspace.export.full` (`primary`-only) and validate `workspace_member_profiles` PII hygiene in `_stream_validate_export_archive()`; expose read-only routing roster in Admin API; implement `stage_break_glass_primary_transfer` / 7-day `access_break_glass_notices` cooldown / Primary step-up veto / `promote_admin` & fenced `rebind_email` execution. |
| **Slice 5** — Operator UI & Admin UI | `application/apps/web/` (`hosted-session-state.ts`, `managed-security.tsx`, `useCapability` hook, shell `Read-only (Reader)` badge, `Settings → Team`, copy-once invite link, Primary Custody + incoming transfer + break-glass veto banners, orphaned reconciliations, History display names, `409` updater banner, Admin `Team & Routing` card & Break-Glass dialog). | Implement all Section 7 Operator & Admin UI workflows, wire `checkHostedResponse()` in `hosted-session-state.ts` for `403 insufficient_role` live bootstrap refresh preserving unsaved input, pass `npm run lint`, `npm run format:check`, `npm run typecheck`, and frontend build cleanly. |
| **Slice 6** — Dev/test harness, Playwright E2E proof & docs | Non-production multi-user test harness, Playwright browser specs across all 4 roles, `manual/`, `docs/ui/interaction-test-plan.md`, `docs/active/SEC-002_DESIGN.md` checkpoint. | Deliver isolated dev/test role-switcher fixture (hard-blocked when `EPM_ENV=production`), verify full Section 9 Validation Test Matrix & Playwright E2E (including live downgrade, removal, member-scoped sign-out, Primary transfer, break-glass veto, restore), and update operator manual & interaction test plan. |

---

## 9. Design Validation Test Matrix

Every area below must have executable automated proof before marking `SEC-002` complete:

| Validation Area | Required Proof & Edge Cases |
| --- | --- |
| **Happy paths** | Invite → copy-once workspace-origin `/auth/invite` link → browser-challenged Google/email claim → active session for `Administrator`, `Editor`, `Reader`; role upgrade/downgrade; `Primary` two-step transfer via `begin-initiate`/`begin-accept` Google step-up (outgoing Primary becomes `Administrator`, `assignment_revision` unbroken, new Primary gains billing/restore/export); `Editor` full business writes + AI draft approval + file upload + `verify-evidence`; `Reader` read-only browsing + Money Reports + attachment download (`GET /api/files/{id}`) + personal Light/Dark preference save (`PUT /api/operator/preferences`); non-Primary self-leave; member-scoped `"Sign out all devices"` signs out only the acting member while teammates stay signed in; re-invite former member gets fresh `member_id`; History displays active, former, and legacy (`operator_id`) member names; `409` conflict shows `lastUpdatedByDisplayName`. |
| **Invalid combinations & security boundaries** | `Administrator` attempting to invite/promote/demote/remove another `Administrator` or `Primary` → `403`; `Administrator` attempting `/api/hosted/recovery/*` restore, `POST /api/hosted/settings/export`, billing change, or erasure → `403`; `Editor` attempting team management, AI config, provider categories, or portal grants → `403`; `Reader` attempting any POST/PUT/PATCH/DELETE business write, file upload, `verify-evidence`, draft save, or draft lease → `403`; Member A attempting to acquire a draft lease on Member B's draft → `403`; `Primary` attempting self-leave/self-delete → `409`; inviting an email already active/unexpired-pending in another workspace (v1 D2 guard) → `409`; claiming an invite with a Google `subject` already active in another workspace under another email → `409` before local commit; claiming with mismatched verified email → `403`; claiming expired/revoked/already-claimed invite → `409`/`410`; initiating or accepting Primary transfer with expired step-up (`> 5 min`), mismatched `exact_request_hash`, or `email_link`-only auth → `403`/`409`; initiating transfer to a non-Admin when Admins exist → `409`; live downgrade `Editor → Reader` rejects in-flight write inside `ManagedBusiness._commit_guards()` under `self.lock` (`0s` lag, `403 insufficient_role`); removed member's cookie immediately returns `401` on next request; member hitting `16` live sessions triggers H03 `cap_form` showing only that member's devices and propagates `replaced_device_managed_id`; switching members in one browser changes `OperatorSecurity.session()` `identity` marker and runs `clearScope()`. |
| **Idempotency & retry behavior** | Replaying `create_member_invite`, `change_member_role`, `remove_member`, `revoke_member_sessions`, `initiate_primary_transfer`, `complete_primary_transfer`, `stage_break_glass_primary_transfer`, and `break_glass_primary_transfer` with identical `idempotency_key` + payload returns the original receipt without duplicating invites/members or double-incrementing revisions; same `idempotency_key` with changed payload fails closed (`409`); invite reissue supersedes the same-workspace routing row without colliding on `UNIQUE(email_key)`; invite claim replay after response loss converges safely via idempotent `ActivateMemberRouting` without issuing duplicate `member_id` or raw session tokens; `SyncMemberRouting` retries with stale `source_revision` are ignored idempotently. |
| **Transaction rollback & crash recovery** | Simulated DB failure mid-Primary-transfer rolls back both role updates and transfer state (workspace never left with 0 or 2 active Primaries); simulated failure during invite claim leaves invite `pending` and inserts no member/session; post-`ReserveMemberRouting` Operator crash expires the 60s reservation lease automatically so the email is never wedged; lazy invite expiry in `access.sqlite` is swept cleanly by `expires_at <= now` in `workspace_member_routing`; relay outage during invite creation or claim fails closed (`503`) without committing a dangling invite or member; relay outage during member removal still commits instant local revocation in `access.sqlite` and converges `admin.sqlite` on retry; crash between Phase 1 (`access.sqlite` removal) and Phase 2 (`property-management.sqlite` `OperatorService` active-draft discard + profile archival) converges cleanly on startup/sweep while keeping Tier-2 `operator_operations`/`audit_events` valid and preserving `outcome_unknown` drafts for Primary/Admin; Primary veto during 7-day break-glass cooldown blocks execution cleanly; break-glass `rebind_email` fences workspace until replacement Primary claims. |
| **Persistence / schema validation & workspace audit** | SQLite CHECK, partial UNIQUE, and immutability/terminal triggers reject: 2 active `primary` rows, 2 active rows for same `(operator_id, issuer, subject)`, 2 pending invites for same `(operator_id, email_key)`, 2 pending Primary transfers, 2 active break-glass notices, `removed -> active` member resurrection, terminal invite/transfer mutation, `access_sessions.member_id` mutation, `primary` role in `workspace_member_invites`, `removed` member with `removed_at IS NULL`, email (`@`) or secret leakage in `workspace_member_profiles`, and >50/member or >250/workspace active drafts; Google profile display names containing `@` or empty strings sanitize deterministically to `"Team Member"`; `apply_policy` with `max_members < active_members` succeeds (no hard refusal) and grandfathers existing members; `python -m app.workspace_audit` passes on valid standalone & hosted snapshots and catches drifted routing, missing `primary`, orphaned active sessions, mismatched `effective_max_members`, and missing member profiles. |
| **Backup / restore & portable export** | Restore `property-management.sqlite` to a point before a member was removed → removed member remains revoked in `access.sqlite` and cannot sign in (`401`); restore runs H05's full epoch fence revoking **all** active sessions across all members (including restoring Primary, who re-authenticates into the new `access_epoch`) and cancels open normal Primary transfers; restore to a point before a new member joined → post-restore reconciliation upserts their `workspace_member_profiles` row cleanly; `POST /api/hosted/settings/export` (`primary`-only; `Administrator` → `403`) passes `_stream_validate_export_archive()` `workspace_member_profiles` PII checks, resolves both member and legacy (`operator_id`) History names after detached local import, and contains zero emails, subjects, invites, or sessions. |
| **Query-budget / N+1 & performance constraints** | Authenticated request overhead adds at most **1 indexed SQLite read** (`access_sessions` JOIN `workspace_members` JOIN `access_meta`) on `access.sqlite`; History & Activity endpoints resolve `actorDisplayName` via **1 batched `IN (...)` query** on `workspace_member_profiles` (zero per-event N+1 lookups); Home (`DASH-001`) query count remains unchanged (D15 shared queue); per-member `16`-session cap check and `50`-draft cap execute in bounded indexed queries; `max_members` count check uses a single indexed query over active members + unexpired pending invites; `409` conflict attribution executes at most 1 indexed lookup on `audit_events` + `workspace_member_profiles`. |

---

## 10. Implementation Checkpoints

### Slice 1 — Schema, single-member compatibility, capabilities & audit
- **Status:** **APPROVED** (2026-12-29) — `50d6faa5` (initial), `d84fb7d4` (Review Round 1 fixes `S1-01`–`S1-04`, **0 open, 0 regressed, 4/4 resolved**).
- **Review trail:** [SEC_002_SLICE1_50d6faa5_REVIEW_COMMENTS.txt](../pending_code_review_comments/SEC_002_SLICE1_50d6faa5_REVIEW_COMMENTS.txt) · [SEC_002_SLICE1_50d6faa5_REVIEW_RESPONSE.txt](../pending_code_review_comments/SEC_002_SLICE1_50d6faa5_REVIEW_RESPONSE.txt)
- **Delivered:**
  - `application/apps/server/app/modules/hosted_access/domain/capabilities.py`: centralized `WorkspaceRole`, `Capability` enum, `ROLE_CAPABILITIES` matrix, `capabilities_for_role`, `has_capability`, `can_manage_target_role`, `capability_names_for_role`, and `StandaloneFullCapabilityActor`.
  - `application/database/hosted-access-migrations/versions/access_0001_initial.py`: added `access_meta.max_members`, `workspace_members`, `workspace_member_invites`, `primary_transfer_requests`, `access_break_glass_notices`, `access_sessions.member_id` & `member_session_generation` (frozen in `access_sessions_immutable`), `source_login_attempts.invite_id`, expanded `access_receipts.kind`, partial unique indexes, and immutability/terminal-state triggers (13 tables total).
  - `application/database/admin-migrations/versions/admin_0001_initial.py` & `host_agent/application/build_inputs.py`: added `workspace_policies.max_members`, `workspace_subscriptions.effective_max_members` (+ `ck_sub_effective_snapshot`), `workspace_member_routing`, `break_glass_primary_transfers`, `login_handoffs` actor identity columns (`actor_issuer`, `actor_subject`, `member_id_hint`), and break-glass `operations.kind` values (30 tables total).
  - `application/database/sqlite-migrations/versions/0001_initial_schema.py`, `operator/infrastructure/sqlalchemy_models.py`, `operator/infrastructure/schema_validation.py`, `platform/product_migrations.py`: added `workspace_member_profiles`, widened `operator_preferences.id` CHECK (`'workspace'` or canonical lowercase UUID), added `operator_recovery_records.owner_member_id` + index `operator_recovery_owner_status_saved`, and wired Tier-1 `validate_workspace_member_profiles_data`.
  - `max_members` threading & single-member compatibility across `policy_bootstrap.py` (`pilot=1`, `trial/starter/growth/professional=5`, `business=10`), `initial_subscription.py`, `policy_dispatch.py`, `policy_worker.py`, `provisioning_admission.py`, `provision_worker.py`, `assignment_contracts.py`, `assignment_workspace.py`, `manual_provision.py`, `source_contracts.py`, `standalone_policy.py`, `entitlement_policy.py`, `schema_store.py`, `schema_validation.py`, `source_lifecycle.py` (Primary `workspace_members` seeding with `member_id = operator_id` on `claim`/`enable`, `rebind` replacement, and no hard `max_members` downgrade refusal), `destination_identity.py`, `source_sessions.py`, and `central_handoffs.py`.
  - `application/apps/server/app/workspace_audit.py`: extended read-only audit with `effective_max_members` parity, active `workspace_member_routing` consistency, and `workspace_member_profiles` status cross-checks.
  - Updated owning schema dictionaries in `docs/database/` (`overview.md`, `schema-resources.md`, `operator-access.md`, `admin-registry.md`, `admin-identity.md`, `admin-operations.md`, `operator-business.md`, `operator-business/files-intake-ai-and-platform.md`).
  - Added focused Slice 1 suite `application/apps/server/app/modules/hosted_access/tests/test_sec_002_slice1.py`.
- **Adjacent pre-existing note:** `test_h05_source_lifecycle_fences.py::test_admin_projection_treats_unchanged_as_protected_and_overdue_as_degraded` fails with `KeyError: 'desired_release_artifact_ref'` from pre-existing commit `1840c5d1` (outside Slice 1 scope).

### Slice 2 — Multi-member auth split, member-scoped revocation, relay/ingress allowlists & backend enforcement
- **Status:** **APPROVED** (2026-12-29) — `19899812` (initial), `c836ef4b` (Review Round 1 fixes `S2-01`–`S2-07`, **0 open, 0 regressed, 7/7 resolved**).
- **Review trail:** [SEC_002_SLICE2_19899812_REVIEW_COMMENTS.txt](../pending_code_review_comments/SEC_002_SLICE2_19899812_REVIEW_COMMENTS.txt) · [SEC_002_SLICE2_19899812_REVIEW_RESPONSE.txt](../pending_code_review_comments/SEC_002_SLICE2_19899812_REVIEW_RESPONSE.txt)
- **Delivered:**
  - Initial implementation (`19899812`):
    - Multi-member auth split (`actor_issuer`, `actor_subject`, `member_id` decoupled from workspace `IdentityBinding` Primary projection across `identity_evidence.py`, `identity_states.py`, `central_attempts.py`, `central_login.py`, `central_pairing.py`, `central_handoffs.py`, `central_session_authority.py`, `destination_identity.py`, `source_sessions.py`, `hosted_access/infrastructure/schema_validation.py`).
    - Per-member `LIVE_SESSION_CAP = 16` (`cap_devices`, `device_rows`, `DestinationIdentity._issue()`, `RenewalAdmission`) and strictly member-scoped `"Sign out all devices"` (`source_lifecycle.py` `_revoke_member()`, `operator_security.py` member-scoped `identity` hash & device list/revocation, `central_session_authority.py` `reconcile_revocation`).
    - Host-agent relay & ingress allowlists: `ADMIN_SEC002_ROUTES` + `route_policy = "separate_exact_host_method_allowlists_v5"` (`host_agent/application/auth_routes.py`), break-glass actions in `SOURCE_ACTIONS` (`host_agent/infrastructure/identity_relay.py`, `source_contracts.py`), and `ReserveMemberRouting`/`ActivateMemberRouting`/`SyncMemberRouting` typed RPCs (`handoff_channel.py`, `identity_relay.py`).
    - Backend capability enforcement across all business routers (`bootstrap/api.py`, `operator/api/router.py`, `inspections/api/router.py`), `DestinationHTTP` routers (`operator_recovery.py` `primary`-only + `member:<member_id>` subject, `operator_settings.py` `files.write` verify-evidence gate), `draft_leases.py` / `ManagedDraftLeases` (`MAX_LEASES = 256`, active-member stale lease pruning, ownership + `recovery.orphaned.reconcile`), and 0-second-lag commit-time role re-verification under `self.lock` inside `ManagedBusiness._commit_guards()`.
    - Per-member `operator_preferences` (including `Reader`), private per-member `operator_recovery_records` (`MAX_ACTIVE_RECOVERY_PER_MEMBER = 50`, `MAX_ACTIVE_RECOVERY_WORKSPACE = 250`, orphaned `outcome_unknown` reconciliation), `BootstrapResponse.currentMember` provider (`operator_identity_runtime.py`), batched `audit` `actorDisplayName`/`actorStatus` (`sqlite_repository.py`, `audit/api/router.py`), and shared `409` conflict attribution (`platform/conflict_attribution.py`, `platform/api_errors.py`).
  - Review Round 1 fixes (`S2-01`–`S2-07`): guarded `session is not None` in `OperatorSecurity.check_sign_out()`, ensured workspace-wide revocations revoke all members in `CentralSessionAuthority.reconcile_revocation()`, preserved `InsufficientRoleError` in `ManagedBusiness._verify_commit_session()`, isolated auth/capability errors in `POST /api/hosted/recovery/resume`, fixed `/api/maintenance-issues/` + added all 19 missing domain conflict routes in `conflict_attribution.py`, wired `coverage_router` to `coverage.write`, scoped `update_preferences()` idempotency replay by `entity_id`, and expanded `test_sec_002_slice2.py` with targeted regression tests (`305 passed`).

### Slice 3 — Team lifecycle, workspace-origin invite handshake & two-step Primary transfer
- **Status:** **APPROVED** (2026-12-30) — `cb480e2c` (initial), `94dd2ae7` (Review Round 1 fixes `S3-01`–`S3-09`, **0 open, 0 regressed, 9/9 resolved**).
- **Review trail:** [SEC_002_SLICE3_cb480e2c_REVIEW_COMMENTS.txt](../pending_code_review_comments/SEC_002_SLICE3_cb480e2c_REVIEW_COMMENTS.txt) · [SEC_002_SLICE3_cb480e2c_REVIEW_RESPONSE.txt](../pending_code_review_comments/SEC_002_SLICE3_cb480e2c_REVIEW_RESPONSE.txt)
- **Delivered:**
  - Initial implementation (`cb480e2c`):
    - `hosted_admin/infrastructure/member_routing.py` (`MemberRoutingService`): race-free two-phase `ReserveMemberRouting` (60s reservation lease, expired-row sweep, same-workspace reissue supersede, cross-workspace `member_email_unavailable` guard), synchronous idempotent `ActivateMemberRouting` (cross-workspace `(issuer, subject)` uniqueness check before local commit), and monotonic `source_revision`-fenced `SyncMemberRouting` (clearing leases, revoking central `managed_identity_sessions` on member removal or `revoke_sessions_before`, updating `operators` Primary projection without bumping `operators.revision`, and syncing break-glass vetoes); wired into `shared_identity_entry.py` & `CentralHandoffDispatch`/`BoundCentralRelay`.
    - `hosted_access/domain/team.py`, `hosted_access/infrastructure/destination_identity.py`, `hosted_access/api/destination_identity.py`, `hosted_access/infrastructure/central_handoffs.py`: workspace-origin `/auth/invite` browser-challenge handshake (`Referrer-Policy: no-referrer`, `Cache-Control: no-store`, zero raw token in redirect URL, email-link `ContinuationTarget.invite_id` propagation), atomic invite claim with deterministic `member_id` (safe replay, fresh UUID on former-member re-invite), email mismatch `403`, seat limit `409`, expiry/revoke `410`, synchronous `ActivateMemberRouting` pre-commit gate, and post-commit sanitized `workspace_member_profiles` upsert.
    - `hosted_access/infrastructure/team_service.py` & `hosted_access/api/operator_team.py`: full `/api/hosted/team/*` lifecycle mounted under `DestinationHTTP` (`GET /api/hosted/team` role-scoped roster, `POST /invites` copy-once link + idempotency + `max_members` enforcement & downgrade grandfathering, `POST /invites/{id}/reissue`, `DELETE /invites/{id}`, `PATCH /members/{id}/role` with transfer demotion cancellation, `PATCH /members/{id}/display-name` with sanitization, `POST /members/{id}/revoke-sessions`, crash-safe two-phase `DELETE /members/{id}` & `POST /leave`, and two-step Primary transfer `begin-initiate`/`initiate`/`cancel`/`begin-accept`/`accept`/`decline` with `<= 5 min` Google step-up & `claim_assignment_revision` preservation).
    - `operator/infrastructure/unit_of_work.py`, `operator/application/service.py`, `hosted_access/infrastructure/operator_identity_runtime.py`: `BusinessTeamBridge` source-fenced `OperatorService.sync_member_profile` & `discard_active_recovery_for_removed_member` (preserving Tier-2 `operator_operations`/`audit_events` and `outcome_unknown` drafts), startup `reconcile_workspace_team()`, and lazy removed-member draft sweep on recovery listing.
  - Review Round 1 fixes (`S3-01`–`S3-09`): recognized `TEAM_RECEIPT_KINDS` in `schema_validation.py:_source_receipts()`, protected terminal `'removed'` routing rows from `UPDATE` trigger aborts and synced revoked/expired invites in `reconcile_workspace_team()`, blocked Administrator overwrite of Primary's pending `administrator` invite, included `main.operators` in v1 D2 single-workspace guards, revoked outgoing Primary's `draft_leases` & central `managed_identity_sessions` on transfer, enabled stale-observation refresh + threadpool auth on `GET /api/hosted/team`, added `_team_sync_watchdog` background retry/hourly reconciliation, added read-only pre-check in `sweep_removed_member_drafts()`, hardened `/api/hosted/team/*` streaming JSON & query checks, and expanded `test_sec_002_slice3.py` (`303 passed`).

### Slice 4 — Restore reconciliation, hosted export gate, Admin roster & break-glass
- **Status:** **APPROVED** (2026-12-30) — `9a7e40c5` (initial), `6a2431cd` (Review Round 1 fixes `S4-01`–`S4-05`, **0 open, 0 regressed, 5/5 resolved**).
- **Review trail:** [SEC_002_SLICE4_9a7e40c5_REVIEW_COMMENTS.txt](../pending_code_review_comments/SEC_002_SLICE4_9a7e40c5_REVIEW_COMMENTS.txt) · [SEC_002_SLICE4_9a7e40c5_REVIEW_RESPONSE.txt](../pending_code_review_comments/SEC_002_SLICE4_9a7e40c5_REVIEW_RESPONSE.txt)
- **Delivered:**
  - `hosted_access/infrastructure/source_lifecycle.py`: preserved H05 all-session epoch fence across all members during `_drain()` and `_verify_restore_binding()` while atomically cancelling open `primary_transfer_requests` and clearing `draft_leases` without touching `workspace_members` / `workspace_member_invites`; added break-glass `RECEIPT_KINDS` and `_break_glass()` handlers for `stage_break_glass_primary_transfer`, `cancel_break_glass_primary_transfer`, and `break_glass_primary_transfer` (`promote_admin` atomic Primary swap + old Primary removal/session revocation + transfer cancellation; `rebind_email` fenced disable + epoch bump + all-session revocation).
  - `workspace/infrastructure/hosted_recovery.py`: added `reconcile_restored_member_profiles()` invoked in `_finish_switch()` and `accept_restore()` to idempotently align restored `workspace_member_profiles` (`active`/`former`/`legacy_operator`) with authoritative `access.sqlite`.
  - `workspace/infrastructure/portable_export.py`: extended `_validate_detached_file_schema()` and `_stream_validate_export_archive()` to validate `workspace_member_profiles` PII/schema hygiene (`validate_workspace_member_profiles_data`) and reject any hosted auth/control tables or `access.sqlite`/`recovery.sqlite`/`admin.sqlite` archive entries.
  - `hosted_access/api/operator_settings.py` & `hosted_access/infrastructure/operator_identity_runtime.py`: added `POST /api/hosted/settings/export` under `DestinationHTTP` gated strictly by `Capability.WORKSPACE_EXPORT_FULL` (`primary`-only; keeping `/api/workspace` permanently forbidden), streaming `.epmb` with `Cache-Control: no-store`, `Referrer-Policy: no-referrer`, and `BackgroundTask` temp cleanup, plus `canExportWorkspace` in `GET /api/hosted/settings`.
  - `hosted_access/infrastructure/team_service.py` & `hosted_access/api/operator_team.py`: added Primary Google step-up veto (`POST /api/hosted/team/break-glass/{break_glass_id}/begin-veto` & `.../veto`), syncing `vetoed_break_glass_id` via `SyncMemberRouting` with startup/watchdog convergence.
  - `hosted_admin/infrastructure/break_glass.py`, `hosted_admin/infrastructure/admin_control.py`, `hosted_access/infrastructure/handoff_channel.py`, `hosted_admin/api/router.py`: implemented `AdminBreakGlassService` and mounted all 4 `ADMIN_SEC002_ROUTES` (`GET /api/admin/operators/{operator_id}/team`, `POST .../break-glass/stage`, `POST .../break-glass/{break_glass_id}/execute`, `POST .../break-glass/{break_glass_id}/cancel`) with MFA `<= 15 min`, 7-day cooldown, veto blocking, demotion race auto-cancel, `promote_admin`, fenced `rebind_email` + replacement claim invitation, and full `admin_audit`/`operations` recording.
  - Added focused Slice 4 suite `application/apps/server/app/modules/hosted_access/tests/test_sec_002_slice4.py` (`154 passed, 1 skipped` across Slice 1–4, `hosted_admin`, `workspace`, `storage_001_3`, and `workspace_audit`).

### Slice 5 — Operator UI & Admin UI
- **Status:** **APPROVED** (2026-12-30) — `185efc15` (initial), `ebf5a0b7` (Review Round 1 fixes `S5-01`–`S5-05`, **0 open, 0 regressed, 5/5 resolved**).
- **Review trail:** [SEC_002_SLICE5_185efc15_REVIEW_COMMENTS.txt](../pending_code_review_comments/SEC_002_SLICE5_185efc15_REVIEW_COMMENTS.txt) · [SEC_002_SLICE5_185efc15_REVIEW_RESPONSE.txt](../pending_code_review_comments/SEC_002_SLICE5_185efc15_REVIEW_RESPONSE.txt)
- **Delivered:**
  - Regenerated OpenAPI snapshot and TypeScript contracts (`application/packages/contracts/openapi.json`, `application/packages/contracts/src/generated/schema.ts`) exposing `BootstrapResponse.currentMember`, `CurrentMemberSummary`, `PendingPrimaryTransferSummary`, `PendingBreakGlassSummary`, and `GET /api/operator/recovery?orphaned=true` (fixed missing `Request` type annotation on `_ai_governance_capability` in `application/apps/server/app/bootstrap/api.py`).
  - `application/apps/web/src/app/capabilities.ts`, `hosted-session-state.ts`, `workspace-scope.ts`, `workspace-gate.tsx`, `shared/recovery.ts`: introduced `useCapability(cap)`, `useCurrentMember()`, and `useIsReader()` hooks; extended `checkHostedResponse()` to detect `403 insufficient_role`, dispatch non-destructive `epm-role-changed`, refetch `operator-bootstrap` in place, display inline `role-changed-banner`, and keep form inputs mounted for copy-out (preventing `403 insufficient_role` from collapsing forms into `outcome_unknown`).
  - `application/apps/web/src/app/shell.tsx`, `mobile-navigation.tsx`, `preferences.tsx`, `workflows/portfolio.tsx`, `workflows/command.tsx`, `style.css`: added restrained `Read-only (Reader)` status badge across desktop/tablet/mobile headers, omitted `Unfinished forms` and create/edit actions when capabilities are absent, gated direct `/properties/new`, `/settings/recovery`, and `?workflow=` navigation with clean read-only notices and `← Back` links while preserving `Reader` personal preferences (`preferences.self.write`), added top-of-shell banners for incoming Primary transfers and Primary break-glass vetoes, mounted `/settings/team` + `Settings` Team link, and exempted banner-present desktop Property views from `100dvh` overflow clipping.
  - `application/apps/web/src/app/hosted-team.tsx` & `hosted-settings.tsx`: built `Settings → Team` covering seat summary & overage banner, disclosure-row active members with role-scoped actions (edit display name, change role, member-scoped sign-out all devices, native `<dialog>` confirmation for remove member / leave workspace), invite form + copy-once link panel, pending invites (reissue/revoke), Primary Custody transfer & incoming transfer accept/decline with Google step-up (`hosted-step-up.ts`), Primary break-glass veto with Google step-up, and `Primary`/`Administrator` Orphaned Pending Reconciliations; added `Primary`-only **Portable workspace export** (`.epmb` download via `POST /api/hosted/settings/export`) and gated `HostedRecovery` by `workspace.recovery.restore`.
  - `application/apps/web/src/workflows/reads.tsx` & `shared/mutations.ts`: displayed `"By <actorDisplayName>"` / `"By <actorDisplayName> (former member)"` in record History panels and enriched `409` optimistic conflict messages with `"Updated by <lastUpdatedByDisplayName> at <time> — review latest before saving."`.
  - `application/apps/web/src/admin/admin-api.ts`, `AdminTeamBreakGlass.tsx`, `AdminWorkspace.tsx`, `admin/style.css`: added **Team & Routing** card (Primary identity, `active / pending / maxMembers` seats, read-only routing roster table, break-glass history) and MFA/step-up-audited native `<dialog>` **Break-Glass Primary Transfer** workflow (`stage`, `execute`, `cancel`, `H06 D10` written-consent reference, `promote_admin` vs `rebind_email`, emergency override, and one-time replacement claim token box).
  - Added focused Slice 5 Playwright component suite `application/apps/web/component-tests/sec-002-team-ui.spec.ts` (`52 passed` across `sec-002-team-ui`, `hosted-settings`, `admin-lite`, and `managed-security`).
  - Review Round 1 fixes (`S5-01`–`S5-05`): exposed outer `refetchBootstrap` on `Workspace` context so team custody/veto mutations refresh `bootstrap.currentMember` and shell banners immediately; added `pending_claim` Cancel, `401`/`403` `#renew-mfa` session refresh, and `formatWorkspaceUrl()` to `AdminTeamBreakGlass`; omitted ungated/disabled write & upload links/buttons across Money, Maintenance, Work Journal, Property/Space, Leases, Coverage, and Provider Categories (`settings.provider_categories.write` for `Editor`); synced `nameDrafts`/`roleDrafts` on explicit refresh and post-save; and aligned `OrphanedReconciliationsSection` with `RecoveryPage` revision/committed/hostedMode checks.

### Slice 6 — Dev/test harness, Playwright E2E proof & docs
- **Status:** **APPROVED** (2026-12-30) — `67f52131` (initial), `b77d3ae4` (Review Round 1 fixes `S6-01`–`S6-02`, **0 open, 0 regressed, 2/2 resolved**).
- **Review trail:** [SEC_002_SLICE6_67f52131_REVIEW_COMMENTS.txt](../pending_code_review_comments/SEC_002_SLICE6_67f52131_REVIEW_COMMENTS.txt) · [SEC_002_SLICE6_67f52131_REVIEW_RESPONSE.txt](../pending_code_review_comments/SEC_002_SLICE6_67f52131_REVIEW_RESPONSE.txt)
- **Delivered:**
  - `application/apps/server/app/modules/hosted_access/infrastructure/dev_team_harness.py` & `application/scripts/multi_user_harness_server.py`: isolated non-production multi-user fixture harness hard-blocked whenever `EPM_ENV=production` and requiring explicit `EPM_ENABLE_MULTI_USER_FIXTURE_HARNESS=1` opt-in; seeds an immutable `starter` workspace policy (`max_members=10`), real `access.sqlite` / `admin.sqlite` / `property-management.sqlite` stores, real `MemberRoutingService` / `AdminBreakGlassService` / `StreamedPortableExporter`, all 4 seeded roles (`Primary Owner`, `Alex Admin`, `Sam Editor`, `Pat Reader`), live role switching (`/__test__/switch/{role}`), real Ed25519 step-up grant issuance (`/__test__/step-up`), real `DestinationIdentity.begin_invite` + `ActivateMemberRouting` + `redeem` invite claiming (`/__test__/invite-claim`), real break-glass staging (`/__test__/stage-break-glass`), and restore fence simulation (`/__test__/simulate-restore`).
  - `application/playwright.multi-user.config.ts`, `application/package.json` (`npm run test:multi-user`), `application/apps/web/tests-hosted/multi-user.spec.ts`, and `application/apps/server/app/modules/hosted_access/tests/test_sec_002_slice6_harness.py`: live end-to-end Playwright suite (zero mocked APIs) proving all 4 roles, Reader UX & personal preferences, Editor/Admin boundaries, History display names & `(former member)` retention, live `Editor -> Reader` downgrade (`403 insufficient_role`) preserving unsaved input, member-scoped `"Sign out all devices"` session isolation, copy-once invite creation + real claim handshake + native `<dialog>` removal, two-step Primary transfer & custody shift (including `Primary`-only portable export), break-glass staging + Primary veto, and restore epoch fencing.
  - **Live E2E defect fixes caught during Slice 6 verification:**
    - `application/apps/server/app/platform/web_delivery.py` & `application/apps/server/app/platform/tests/test_web_delivery.py`: added `"team"` to `SETTINGS_SECTIONS` and `"/properties/new"` to `ROOT_ROUTES` so direct browser deep-links/reloads to `/settings/team` and `/properties/new` serve the packaged SPA instead of `404`.
    - `application/apps/web/src/app/capabilities.ts`, `hosted-team.tsx`, and `component-tests/sec-002-team-ui.spec.ts`: fixed capability-string mismatch (`"team.manage.standard"` → `"team.manage_standard"` matching backend `Capability.TEAM_MANAGE_STANDARD`) and locked `useCapability` / `hasMemberCapability` to a closed `MemberCapability` union mirroring `hosted_access/domain/capabilities.py`.
  - Updated user manual & acceptance docs: `manual/settings-and-ai.md`, `manual/data-and-recovery.md`, `docs/ui/interaction-test-plan.md` (`MU-01`–`MU-06`), `docs/active/README.md`, and `docs/FEATURE_BACKLOG.md`.
  - Review Round 1 fixes (`S6-01`–`S6-02`): updated `multi-user.spec.ts` to assert live Reader `PUT /api/operator/preferences` HTTP `200`, `"Preferences saved."`, and post-reload persistence; removed `os.environ.setdefault(HARNESS_OPT_IN_ENV, "1")` from `multi_user_harness_server.py` and added a fail-closed regression test in `test_sec_002_slice6_harness.py`.
