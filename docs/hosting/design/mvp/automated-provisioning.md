# H07 · Automated Add Operator

**Status (updated 2026-12-23): Design accepted. H07.1–H07.8 implemented and verified in Local Docker (`Option A` & `Option B`) and on `epm-h07-candidate` (`h07-20261220-r2`), and deployed to Pilot 0 (`epm-h02-host`, `stedana.com`, release `h07-20261220-r3`) with all one-time H07 host prerequisites active. Demo C was admitted with a fresh empty workspace; the live `SMOKE-01`–`SMOKE-05` gate was skipped and remains unverified. Live transactional email remains disabled (`403`).** See [H07 Qualification & Candidate Status](h07-8-checkpoint.md) and [Remaining Production Rollout Gates](../../../active/h07-8-qualification.md). Part of [HOSTED-001](../HOSTED_MVP_DESIGN.md) under the [H07 delivery gate](delivery-plan.md#implementation-slices). The [onboarding contract](onboarding.md), [access boundaries](architecture-and-access.md), [recovery rules](recovery.md) and [schema acceptance contract](implementation-contracts.md) govern this design. [Pilot 0 procedures](../../operations/pilot0-admission-and-incidents.md) remain in force until rollout.

## What changes for an Admin

An Admin reviews one assignment and selects **Create and invite**. EPM reserves capacity, builds the workspace, proves it can be recovered, and delivers the invitation through the configured channel. The operator signs in with the invited identity. EPM verifies the claim and opens the workspace. The Admin can leave immediately after submission. Routine onboarding requires no terminal, copied link, delivery confirmation or second approval.

Support both the hosted Admin portal and the local Docker Admin test portal. Start with invited Free operators on a qualified existing host. Support empty and approved synthetic workspaces. Keep the current 50,000,000-byte logical allowance, physical reservations, backup objectives and spending limits. No paid activation, automatic VM purchase, existing workspace upgrades or self-registration. An eligible third operator follows the same path as the first two.

## One workflow, two deployments

Use the same Admin build, API contracts, admission transaction, job runner, stage transitions, retry rules and claim checks. Select adapters at server startup from trusted deployment configuration. Bind the profile and deployment ID to previews, jobs, effects, receipts and recovery points. Reject mismatched evidence on replay or restore. Never accept an environment selector from the browser or fall back to test adapters on a hosted failure.

| Capability | Hosted Admin | Local Docker Admin |
| --- | --- | --- |
| Recipient | Eligible Google account | Synthetic account under a reserved test domain such as example.invalid |
| Runtime | Restricted host agent and qualified installed image | Local controller creates a real container from the approved local image ID |
| Capacity | Qualified host measurements and recovery reserves | Independent Docker resource budget, current measured headroom, existing commitments and free route slots |
| Recovery | Verified off-host operator and control protection | Separate local backup volume and verified isolated restore. Label “Local only” |
| Invitation | Transactional email | Private test inbox with simulated delivery outcomes and no external mail |
| Claim | Managed Google identity | Local test issuer with stable distinct subjects. Same binding and activation checks |

Local Docker is for development and demonstrations with synthetic data. A local pass cannot qualify hosted identity, networking, physical quota enforcement, mail delivery or disaster recovery. The standalone local desktop application remains outside this workflow.

### Service topology and trust boundaries

```mermaid
flowchart LR
  subgraph Client["Browser"]
    AdminUI["Admin Portal"]
    OpUI["Operator Workspace"]
  end

  subgraph Edge["Ingress & Gateway"]
    Gateway["Gateway & Tunnel (Caddy / Loopback)"]
  end

  subgraph ControlPlane["Admin & Central Identity (No Docker Authority)"]
    AdminSvc["Admin + Central Identity Service"]
    AdminDB[("admin.sqlite")]
    AdminRecDB[("admin-recovery.sqlite")]
  end

  subgraph Background["Supervised Background Services"]
    CapObs["Capacity Observer"]
    Worker["Provision Worker"]
    Sender["Invitation Sender (Resend / Local Inbox)"]
  end

  subgraph HostPlane["Privileged Host Plane"]
    Controller["Host Controller / Agent (Unix Socket)"]
    InvDB[("host inventory.sqlite")]
    BackupProxy["Backup Proxy (SO_PEERCRED)"]
    OpCtr["Operator Container (business + access + recovery SQLite)"]
  end

  subgraph External["External / Isolated Providers"]
    IdP["Identity Provider (Google / Local Issuer)"]
    OffHost["Off-Host Storage (R2 + Cloud KMS / Local Volume)"]
    Mail["Mail Channel (Resend / Local Inbox File)"]
  end

  AdminUI --> Gateway
  OpUI --> Gateway
  Gateway --> AdminSvc
  Gateway --> OpCtr

  AdminSvc <--> AdminDB
  AdminSvc <--> AdminRecDB
  AdminSvc <--> IdP

  CapObs --> AdminDB
  Worker <--> AdminDB
  Worker <-->|"Typed fenced RPC"| Controller
  Controller <--> InvDB
  Controller -->|"Prepare, init, launch, route"| OpCtr
  Controller -->|"Reload routes"| Gateway

  BackupProxy --> OffHost
  AdminSvc --> BackupProxy
  Controller -->|"Verify operator & control points"| BackupProxy
  OpCtr --> BackupProxy

  Sender <--> AdminDB
  Sender -->|"Unseal & deliver"| Mail
  AdminSvc <-->|"Claim & activation relay"| OpCtr
```

### H07 module map

#### Provision Worker

Supervised background state machine that drives an admitted operator from `Pending` to `Ready for claim` without holding SQLite write locks across network/host calls and without Docker authority:

- [provision_service.py](../../../../application/apps/server/app/modules/hosted_admin/infrastructure/provision_service.py): Process supervisor (`supervise()`, `open_worker()`) that polls `admin.sqlite` for due jobs and manages worker heartbeats independently of the Admin HTTP process.
- [provision_worker.py](../../../../application/apps/server/app/modules/hosted_admin/infrastructure/provision_worker.py): Stage state machine (`reserve -> prepare -> initialize -> verify -> protect -> ready`), conditional lease claiming (90s lease, monotonic fence), bounded retry backoff (`30s`, `2m`, `10m` for `Retryable` errors), and timeout reconciliation (`Checking outcome` -> `Check again` queries the original effect before retrying).
- [provision_channel.py](../../../../application/apps/server/app/modules/hosted_admin/infrastructure/provision_channel.py): Authenticated private Unix-socket RPC client/server (`Channel`, `handle`, `300s` timeout) carrying typed fenced `Effect` messages between the unprivileged Worker and the privileged Host Controller.
- [provision_ready.py](../../../../application/apps/server/app/modules/hosted_admin/infrastructure/provision_ready.py): Atomic `Ready` finalizer — verifies fresh `ProtectionProof`, converts the pending capacity reservation to an active commitment, transitions the operator to `ready_for_claim`, seals the invitation payload with the sender's X25519 public key (`sender-public`), and writes one row to `invitation_outbox`.
- [provision_progress.py](../../../../application/apps/server/app/modules/hosted_admin/infrastructure/provision_progress.py): Read-only progress projection (`GET /api/admin/operations/{id}`), stage history, and permitted recovery actions (`Check again`, `Retry`, `Reissue`).

#### Invitation Sender

Isolated delivery process that exclusively owns the X25519 private key (`sender-private`) so neither Admin HTTP nor the Provision Worker can read plaintext claim tokens once queued:

- [invitation_delivery.py](../../../../application/apps/server/app/modules/hosted_admin/infrastructure/invitation_delivery.py): Queries due `invitation_outbox` rows (`mail_query`, `latest`), enforces rolling send budgets, and coordinates controlled **Reissue** (atomically invalidating the prior generation and clearing its ciphertext).
- [mail_protection.py](../../../../application/apps/server/app/modules/hosted_admin/infrastructure/mail_protection.py): Enforces the post-Ready checkpoint barrier (`covers()`) — blocks delivery until a verified Admin control checkpoint covers the invitation's `registry_watermark`, and records dispatch intent/outcomes in an independent dispatch journal outside `admin.sqlite` so control restores cannot replay old links.
- [mail_dispatch.py](../../../../application/apps/server/app/modules/hosted_admin/infrastructure/mail_dispatch.py): Orchestrates safe dispatch, ambiguity handling (`uncertain` state -> same-key provider lookup), and suppression on bounce, expiry, claim, or disable.
- [mail_provider.py](../../../../application/apps/server/app/modules/hosted_admin/infrastructure/mail_provider.py): X25519 sealing/unsealing (`seal()` / `unseal()`) and delivery adapters — **Resend** (24h idempotency key for hosted production once qualified) and **Local/Manual Inbox** (no external mail).

#### Supporting H07 modules

| Layer | Modules | Responsibility |
| --- | --- | --- |
| **Admin Admission & Qualification** | [automation.py](../../../../application/apps/server/app/modules/hosted_admin/infrastructure/automation.py), [provisioning_admission.py](../../../../application/apps/server/app/modules/hosted_admin/infrastructure/provisioning_admission.py), [capacity_store.py](../../../../application/apps/server/app/modules/hosted_admin/infrastructure/capacity_store.py) | Validates `qualification.json` (`valid_until`, release/seed pins, eligible emails), enforces the 6 Admin setup checks, executes atomic Preview -> MFA -> Create admission (with `resolve-or-close` lost-response recovery), and stores capacity profiles/snapshots. |
| **Host Controller & Assignment Execution** | [assignment_controller.py](../../../../application/apps/server/app/modules/host_agent/infrastructure/assignment_controller.py), [assignment_workspace.py](../../../../application/apps/server/app/modules/host_agent/infrastructure/assignment_workspace.py), [assignment_recovery.py](../../../../application/apps/server/app/modules/host_agent/infrastructure/assignment_recovery.py), [assignment_host.py](../../../../application/apps/server/app/modules/host_agent/infrastructure/assignment_host.py), [assignment_native.py](../../../../application/apps/server/app/modules/host_agent/infrastructure/assignment_native.py) | Sole component with Docker/storage authority. Executes typed fenced effects, records receipts in `inventory.sqlite`, initializes `business.sqlite` + `access.sqlite` + `recovery.sqlite` (and optional Sample portfolio seed), launches containers with business access closed, and verifies off-host/local restore proofs (`HostedProtection`). |
| **Automatic Claim & Activation** | [automatic_claim.py](../../../../application/apps/server/app/modules/hosted_access/infrastructure/automatic_claim.py), [claim_grant.py](../../../../application/apps/server/app/modules/hosted_access/infrastructure/claim_grant.py), [claim_source.py](../../../../application/apps/server/app/modules/hosted_access/infrastructure/claim_source.py), [central_invitations.py](../../../../application/apps/server/app/modules/hosted_access/infrastructure/central_invitations.py) | Durable claim state machine (`Reserved -> Dispatching -> Bound -> Committed -> Active` + `Unknown` receipt recovery), fenced bind/activate relay to Operator `access.sqlite`, and single-use handoff to `/home`. |
| **GCP Onboarding & Capacity Runners** | [candidate_onboarding.py](../../../../application/deploy/hosted-mvp/gcp/candidate_onboarding.py), [candidate_protection.py](../../../../application/deploy/hosted-mvp/gcp/candidate_protection.py), [capacity_observer.py](../../../../application/deploy/hosted-mvp/gcp/capacity_observer.py), [capacity_profile.py](../../../../application/deploy/hosted-mvp/gcp/capacity_profile.py) | Host-side systemd entrypoints (`epm-h07-capacity`, `epm-h07-controller`, `epm-h07-worker`, `epm-h07-test-sender`) wiring the Worker, Controller, Backup Proxy (`SO_PEERCRED`), Caddy/Tunnel route refresh, and local-inbox delivery on GCP VMs. |
| **Admin Portal UI** | [ProvisionProgress.tsx](../../../../application/apps/web/src/admin/ProvisionProgress.tsx) | Renders descending **Setup progress** & **Recent setup activity** timelines, live **Latest** / **Pending steps** / **Pending invitation** lines, **Check again** / **Retry** / **Reissue** actions, and Local Docker **Open test inbox**. |

### Local Docker setup and isolation

The current [Compose environment](../../../../application/deploy/hosted-mvp/local-test/compose.yaml) starts Admin at http://localhost:18801 and one fixture at http://localhost:18802. Preserve both and their data. Extend the [local Admin bootstrap](../../../../application/deploy/hosted-mvp/local-test/admin_server.py) to register the actual built image and reconcile the fixture without reseeding or overwriting added assignments on restart. Count the fixture against capacity. A missing controller leaves the directory usable and creation blocked with setup guidance.

1. Start the worker, local identity service, inbox and loopback gateway with the test stack. Run Docker management in a separate development-only controller with a private authenticated command channel. Only that controller has Docker authority. Accept typed effects for this project’s registered resources only. Keep test services, credentials and fault controls out of hosted packages.
2. Preview a stable URL such as http://maple-grove.localhost:18803 on a shared loopback gateway. Check local hostname resolution and gateway availability at setup. Reserve the exact hostname at admission. Use host-only cookies, exact host and origin checks and deployment-scoped sessions. Ports alone do not isolate cookies. Reject unknown hosts and cross-workspace requests.
3. Allocate a private network and distinct persistent workspace, control and scratch volumes per assignment. Attach the gateway only to required routes. Publish no direct operator port. Disable fixture auto-login, automatic demo seeding and test-control endpoints for every new operator. Initialize through the same job and pin the image digest across retries.
4. Label resources by project, deployment, operator, workspace and operation. On restart reconcile labels with durable inventory before adopting anything. A name collision without ownership proof blocks setup. Provide a documented stack stop/start procedure that includes dynamic children. Preserve data on stop. Reviewed local retirement removes only verified project-owned resources and never deletes the original fixture or another workspace.
5. Back up operator data and control evidence separately from active volumes. Restore into disposable storage, verify manifest, schema, workspace identity and managed content, then record a local receipt. Keep the inbox and test credentials out of exports. Simulate provider failures at adapter boundaries without bypassing readiness.

### Existing local installations

Fresh local development stores are initialized directly with the H07 schemas; no migration or preservation of old local records is required. This decision does not apply to hosted stores or authorize future destructive resets. Preserve the fixture and dynamic children on restart. Verify the pinned image, assignment bindings and one capacity commitment per operator before resuming dispatch.

### Local observations and recovery

Replace the constant fixture inspector for every assignment. Resolve `workspace_slug` from the Admin registry (`operators` table), query the dedicated fixture or assigned private observation socket, verify deployment, operator, workspace and epoch against `access_meta`, and read that source’s actual access state, usage, revision and observation time. If unreachable or mismatched, return Unavailable and label prior evidence stale. Never substitute a sibling or advance a timestamp on failure.

Give each child distinct recovery IDs, key material and a dedicated backup mount outside its active control tree. Bind receipts to deployment, operator, workspace, epoch and point. A separate local Admin recovery worker captures consistent registry checkpoints and the dispatch journal on an independent control backup volume. Neither fixture keys nor fixture-local recovery paths qualify.

### Browser and canonical origins

Store a versioned exact mapping per deployment. Sign the canonical origin, browser origin, mapping revision and audience into each handoff. Display and navigate only to the browser URL. In hosted mode both origins coincide. Verify configured Admin, login, registered callback URI and exact operator host against the registry and published routes before preview and again before dispatch. The reviewed deployment uses stedana.com. A historical epmdemo.xyz projection blocks delivery.

| Local browser origin | Stored canonical origin |
| --- | --- |
| http://localhost:18801 | https://admin.epm.local |
| http://localhost:18802 | https://demo.epm.local (existing fixture) |
| http://login.localhost:18803 | https://login.epm.local |
| http://{slug}.localhost:18803 | https://{slug}.epm.local |

Reserve admin, login and demo. Before translation validate the original Host including port and the request Origin against the route and method. Require matching Origin for mutations. Permit originless top-level navigation only through the designated GET flows. Discard client forwarding headers. Use distinct cookie names for the two localhost services. The test issuer returns only to the registered login browser origin at `/callback`, mapped to the same canonical path. Validate one-time state, nonce and issuer, then return a single-use handoff only to the originally bound operator origin. Direct sign-in follows the same mapping. Reject stale maps, sibling hosts and arbitrary return URLs.

## Admin portal

Always display **Hosted** or **Local Docker** beside the portal title and on final review. Locally show “Test environment · No email leaves this machine · Backups stay on this device.” Use **Create and invite** in both. Local confirmation simulates recent MFA and must never satisfy hosted authorization.

### 1. Add operator

Use the existing Admin directory and form. Show a compact availability summary above the form with the host observation age, admission result and any blocking reason. Distinguish “Capacity check pending” from “Insufficient memory”. Offer **Refresh capacity** for stale evidence. Coalesce requests through the [host observer](../pilot0-capacity-refresh.md). A preview never reserves space.

- Collect display name, exact sign-in email, workspace slug and support contact. Preview the full URL using the deployment’s route reservation policy. Validate required fields, reserved names, uniqueness and eligibility on the server. Keep the form editable and focus the first invalid field.
- Show Free as the only plan and default to Empty. If the verified bundle is missing, disable only the sample option and explain why. Never silently change a reviewed selection. **Sample portfolio** shows a demo badge, size estimate and exclusion from adoption metrics. Resolve an approved release-specific bundle behind the scenes. Hide raw seed IDs. Default to the configured qualified installed release. Show version and allow another compatible installed release under Advanced.
- Show eligibility, recovery service, delivery channel and worker availability separately. Block new admission on missing prerequisites. On hosted, distinguish a known test-user restriction from unknown eligibility. Preserve input across refresh, conflicts and MFA renewal within the page. Never persist contact data in browser storage.

### 2. Review and authorize

Show recipient, URL, initial data, release, allowance, support contact, backup objective and applicable pilot disclosures. Explain that EPM will deliver the invitation automatically after verification by hosted email or local test inbox. **Back** edits, **Cancel** exits before admission, **Create and invite** requires recent MFA or its local test equivalent. Disable repeated submission while the outcome is unresolved. If the reviewed release, terms, capacity profile, reservation requirements or eligibility change, display the difference and require fresh review.

Return a Pending directory row and open its detail as soon as admission commits. On a lost response, show **Checking submission** and look up the original operation before offering retry. Closing this view never cancels work.

### 3. Follow progress

Example detail while the initial backup is running

> **Maple Grove · Setting up**<br>
> maple-grove.[deployment domain] · Free · Access off<br>
> ✓ Capacity reserved · ✓ Workspace prepared · ✓ Service verified<br>
> **Creating first backup** · Started 2 minutes ago<br>
> Next, EPM will verify recovery and send the invitation.<br>
> **Back to operators** · **View history**

Use existing Admin tokens and cards. Stack the timeline on narrow screens. Label each status in text, announce transitions through a polite live region, retain focus during refresh and show dates in the Admin display zone. Show elapsed time and last confirmed observation instead of a fabricated percentage. Keep completed steps visible after failure.

| Directory status | Detail and primary action |
| --- | --- |
| Pending / Setting up | Current stage, last update and next automatic attempt. **View progress** |
| Checking outcome | An effect may already have happened. **Check again** requests reconciliation only |
| Needs attention | Safe reason, affected stage and remedy. **Retry step** only when replay is proven safe |
| Ready for claim | Show delivery separately as queued, provider accepted, delivery confirmed, bounced, uncertain or expired. **Reissue invitation** when allowed |
| Activating | Invited identity verified, waiting for effective access. **View progress** |
| Active | Verified effective policy, release, usage, backup age and workspace URL |
| Access disabled | Explain the administrative hold. Never present Retry as an enable action |

Directory filters include In progress, Awaiting claim and Needs attention. Rank actionable exceptions first. Keep setup, delivery, protection and effective access separate. A mail failure must never suggest rebuilding the workspace. Use a single paginated directory read with summary fields. Poll the open operation every 3 seconds while progressing, backing off to 30 seconds when unchanged. Pause hidden tabs, refresh on return, stop at terminal outcomes and refresh awaiting-claim rows via the directory. On transport failure keep last known state with a stale label and disable unsafe actions.

### 4. Operator experience

Send the assigned URL, exact account hint, expiry, support contact and applicable disclosures. Follow [Operator sign-in](operator-sign-in.md). Opening a link alone never consumes it. Wrong account offers **Switch account** without disclosing workspace data. Expired or superseded links direct the user to support. While claim confirmation is uncertain show “We’re confirming your access” with **Check again** using the same attempt. After activation use normal session issuance and show the workspace, plan and usage. Never grant access based on a progress screen.

### Local invitation walkthrough

After local delivery show **Open test inbox** in the assignment detail. Scope inbox reads to the authenticated local Admin and selected assignment. Display recipient, generation, expiry and **Open invitation**. Use a short-lived protected handoff to the claim flow. Never return the raw token in the directory, operation history or logs. Keep the inbox copy encrypted until claim, expiry or revocation, separately from the sender’s dispatch payload.

Open the assigned hostname in a new tab. **Continue as invited test user** issues a local identity proof. Offer a different test account for mismatch testing. The claim service must still verify the proof, recipient, invitation and readiness. Admin auto-login grants no operator session. Return to Admin to observe Active without another approval. Reissue invalidates the previous inbox action. Hosted builds expose neither the inbox nor the test issuer.

## Backend contract

### Admission and reads

Extend the existing [Admin router](../../../../application/apps/server/app/modules/hosted_admin/api/router.py) and [control service](../../../../application/apps/server/app/modules/hosted_admin/infrastructure/admin_control.py). Keep privileged work outside the web process.

| Interface | Responsibility |
| --- | --- |
| GET /api/admin/bootstrap | Add read-only environment, delivery channel, verification scope, automation mode, worker health, installed defaults, available seed options and prerequisite status |
| POST /api/admin/operators/preview | Bind both attempt IDs, validate draft and return normalized review, blocking reasons and a short-lived server-bound review reference tied to actor, deployment, draft fingerprint and observed revisions |
| POST /api/admin/operators | Extend current create with review reference and explicit automatic invite authorization. Submit stable operationId and idempotencyKey. Return 201 with retained operator ID, operation ID, revision and status location |
| GET /api/admin/operations/{id} | Extend retained outcome with stage history, revision, timestamps, retry time, sanitized reason, evidence freshness and permitted actions. Keep working after the provision operation succeeds via linked delivery and claim projections |
| POST /api/admin/operations/{id}/reconcile or /retry | Enqueue one scoped action with expected revision, reason and action key. Return 202. Never execute the effect in HTTP |
| Existing invitation controls | POST /api/admin/operators/{operator_id}/invitations with action=reissue, expectedRevision and idempotencyKey through the same delivery queue. Local action=open requires the current generation. Remove manual link display and Mark delivered for automated assignments. Restrict legacy endpoints server-side |
| POST /api/admin/capacity/refresh | Request one bounded host observation. Return 202 and refresh status. Never renew timestamps without measurement |

Authenticate reads and scope them to the deployment. Require CSRF, authorized Admin, recent MFA (simulated locally) and audit for mutations. Recheck all action conditions server-side. Use 422 for invalid inputs, 409 for conflicts including exhausted capacity, 503 for unavailable evidence and the existing authentication and error conventions. Preserve field values on rejection. Rate-limit checks and reissues.

Generate both UUIDs before preview and bind them to an actor-scoped, deployment-scoped attempt with a 15-minute expiry. Store only opaque IDs in tab session storage under a key specific to the authenticated Admin principal and deployment. Authenticate and resolve retained outcomes before testing preview expiry. Reject ID conflicts and changed semantics. Exclude renewable proofs from the semantic hash. Retry the same submission only while the original body is available.

After reload, look up the operation immediately. After 10 seconds without a definitive result, call POST /api/admin/operators/attempts/{id}/resolve-or-close with both IDs. In the same serialized transaction boundary as admission, return the committed operation or permanently close the uncommitted attempt. Create must atomically consume an open, unexpired attempt. Reject delayed requests against closed, expired or missing attempts, even after cleanup. Repeat closure safely after a lost response. If offline show **Resume check** until reachable. Only a confirmed closure allows fresh entry with new IDs. Never infer absence from a 404.

Inside one short Admin write transaction validate current assignment uniqueness, policy, release, host observation, budget and ledger revisions. Persist operator, component deployment, existing capacity commitment, provision operation, job, authorization, event and audit together. A rejected request creates none. Desired enabled records intent only. Effective business access starts disabled. Never hold a database writer across host, mail, backup or network calls.

### Capacity during review

Read the active profile’s freshness limit and follow the [observer schedule](../pilot0-capacity-refresh.md). At the observed five-minute limit, collect every 100 seconds with a 50-second deadline. A missed run raises an alert. Expiry closes admission until a real measurement succeeds. During MFA, a newer sample alone does not invalidate review. Re-evaluate against the newest valid sample inside admission and record its revision. Require fresh review for changed decision inputs or eligibility, including conflicting registry or commitment revisions. Never accept an outdated client snapshot as authority.

### Execution and evidence

Run a supervised background worker independent of the Admin HTTP process and browser. Start with one provisioning effect at a time per host. Allow other jobs to progress while waiting for mail, claim or a retry deadline. Coordinate with the existing host maintenance and backup owners. The worker requests typed operations through the restricted host agent. Only the agent resolves registered host identities, local images, paths and resource limits. No arbitrary commands, Docker socket in Admin or invocation of the interactive wizard.

```mermaid
sequenceDiagram
  autonumber
  participant A as Admin Browser
  participant S as Admin Service
  participant DB as admin.sqlite
  participant W as Provision Worker
  participant C as Host Controller
  participant O as Operator Container
  participant P as Backup Proxy
  participant M as Invitation Sender

  A->>S: POST /api/admin/operators/preview
  S->>DB: Read capacity, policy, release & eligibility
  S-->>A: Review reference & blocking checks

  A->>S: POST /api/admin/operators (MFA + idempotencyKey)
  S->>DB: Atomic commit (operator, commitment, job, audit)
  S-->>A: 201 Pending (operationId)

  loop Stage lease & fenced dispatch
    W->>DB: Claim due job (lease + monotonic fence)
    W->>C: Typed effect (Reserve -> Prepare -> Initialize -> Verify)
    C->>O: Create storage, init stores, seed, start container (access closed)
    C-->>W: Verified stage receipt
    W->>DB: Record receipt & advance stage
  end

  W->>C: Protect stage (verify recovery)
  C->>P: Capture & restore-verify Operator + Admin control points
  P-->>C: Verified ProtectionProof
  C-->>W: Protection receipt

  W->>DB: Atomic Ready (convert commitment, set ready_for_claim, queue sealed outbox)
  M->>DB: Poll due outbox & verify post-Ready Admin checkpoint
  M->>M: Unseal payload with sender-private key
  M-->>DB: Record dispatch intent & delivery receipt
```

| Stage | Required evidence before advancing |
| --- | --- |
| Reserve | Committed assignment, immutable target release and seed digest, host profile, physical and recovery commitments, current access epoch and authorization |
| Prepare private storage | Inventory proves operator/workspace ownership, UID/GID, isolated mounts, quota enforcement and scratch limits. Resolve the actual installed image against the pinned digest |
| Initialize | Initialize business workspace, hosted access disabled and per-operator recovery store. Bind the correct identity and register the scoped backup principal. Seed once if requested. Validate schema, manifest, seed receipt and measured usage within the supported allowance |
| Start and verify | Publish exact-host identity and gateway projections with business access closed. Start the pinned container. Verify source workspace, release, epoch, effective policy, storage, private health, route isolation and denied pre-claim business access |
| Protect | Run the deployment-specific backup pipeline for this operator. Verify the required recovery point (off-host for hosted, isolated local copy for Docker), manifest, identity, integrity, recovery registration and current Admin protection. Retain point IDs and timestamps. A successful upload alone is insufficient |
| Ready | Recheck fresh evidence, latest disable fence and assignment revision. Atomically finalize the provision receipt, convert the reservation to an ongoing commitment without double counting, set ready_for_claim and queue one invitation generation |
| Protect dispatch | Verify the post-Ready Admin checkpoint and independent dispatch record for this generation before allowing delivery or claim. |
| Send | Ensure identity and source projections acknowledge the invitation’s assignment revision. Recheck readiness and suppression before dispatch. Record provider outcome independently |
| Claim and activate | Verify identity and single-use claim, obtain authoritative source binding and effective-access receipts, reconcile central state and confirm current routing before allowing a business session |

Replace the success shortcut in [ManualProvisioner](../../../../application/apps/server/app/modules/host_agent/infrastructure/manual_provision.py). Split reusable preparation from finalization. An absent hook, locally constructed receipt string or running container cannot satisfy automated readiness. Refactor [admission completion](../../../../application/apps/server/app/modules/hosted_admin/infrastructure/provisioning_admission.py) so no alternate automated path can publish readiness earlier. Enforce the same barrier in invitation issuance and claim. Keep the current [hosted Add Operator wizard](../../../../application/scripts/epm-hosted-add-operator.sh) as operator guidance; the provisioning worker must not invoke the interactive wizard.

When staging sample data, bind the receipt to the original workspace and bundle digest. On interruption verify a completed seed or inspect partial state. Never reinitialize a populated workspace or rerun a partially applied seed blindly. Keep new routes restricted to identity and claim until activation. Publish revision changes through acknowledged reloads. Do not routinely restart shared services or disturb existing operators.

### Persistence and concurrency

Extend the [owning stores](implementation-contracts.md). These are logical records for design review. Reuse existing equivalents and keep the business schema unchanged.

| Owner | Durable responsibilities |
| --- | --- |
| Admin registry | One job per provision operation with operator, host, mode, stage, state, expected assignment revision, epoch, attempt, next due time, lease owner, lease expiry, monotonic fence, last reason and revision. Reuse operations, events, capacity commitments, invitations and identity commands. Persist step receipts and mail outbox per generation |
| Protected inventory | Resource ownership, desired revision, highest accepted fence and original typed effect results. Return evidence for repeated matching requests and reject changed fingerprints |
| Hosted access | Disabled initialization, assignment projection acknowledgement, verified issuer/subject binding, claim and activation receipts, effective enable/disable epoch and session eligibility |
| Operator recovery and Admin recovery | Authoritative verified points and restore evidence. Admin references them without copying secrets or claiming recovery authority |

Index due jobs by state and next attempt, expired claims by lease deadline, events by operation and sequence, and directory summaries by deployment and state. Enforce unique assignment identities, one active job per target, one retained effect per operation/stage/target revision and one outbox entry per invitation generation. Keep immutable event history with actor, correlation, before/after state, safe reason and evidence references. Never log link tokens, raw provider payloads, authentication proofs or customer content.

1. Claim a due step with a conditional write. Proposed defaults are a 90-second lease renewed every 30 seconds. Increment the worker fence on takeover. Revalidate deployment, ownership, assignment revision, access epoch and superseding disable before effects and publication.
2. Use a stable effect ID independent of worker attempts. Persist intent before dispatch. The receiving authority verifies the current fence, serializes conflicting effects and returns the original matching receipt. Heartbeat loss stops new dispatch. Old workers cannot publish results.
3. Commit the verified result and next step with a revision and fence check. On crash after dispatch, query the original effect and current physical state first. Adopt matching evidence, retry proven absence, quarantine disagreement. Never infer absence from timeout.
4. For proven transient failures retry after 30 seconds, 2 minutes and 10 minutes with jitter, then alert and require review. Do not spend retry attempts waiting for a human claim. Hold commitments while resources may exist. Release only after separately reviewed ownership-verified retirement. No destructive rollback button.
5. Disable or retirement supersedes pending enables. Advance the access fence, close ingress and source access, invalidate pending invitations, stop dispatch and reconcile in-flight effects. A late email or stale receipt grants nothing. A newer enable requires its own authorization and fresh checks.

### Delivery and first sign-in

Keep the existing seven-day invitation lifetime and one active generation per assignment. Persist a token digest for verification. For asynchronous delivery retain only a short-lived encrypted dispatch payload, decryptable by the mail sender alone, and purge it on acceptance, expiry or revocation. Bind recipient, URL, deployment, generation and epoch. Reissue requires recent MFA or its local test equivalent, invalidates the old generation atomically and never repeats setup. Block reissue during an unresolved claim.

The [PR #1 recovery checkpoint](../../../pending_code_review_comments/PR_1_4E51BAD2_REVIEW_RESPONSE.txt) is implemented for development. The local Docker Admin checks refresh requests every five seconds and measures capacity at startup and every 12 hours. Failed measurements keep admission closed until a complete observation succeeds. The sender repairs a suppressed reservation only when no delivery evidence contradicts a pre-intent interruption. It defers a blocked invitation, including a projection timeout, for one minute and checks the next due invitation. After expiry, reviewed reissue suppresses the old delivery and clears its encrypted payload atomically. For an interrupted claim, serialize the original receipt lookup with source writes. Confirmed absence permits expiry and reviewed reissue. Retry unavailable lookups and retain claims with binding evidence for review.

The [local gateway and Settings checkpoint](../../../ui/local-gateway-2026-12-16.md) passed the two-child Docker test. Each gateway startup publishes a fresh generation. The controller acknowledges the gateway generation so the HTTP listener can start. Each child route remains closed until the controller verifies ownership, initialization evidence, private network and assignment digest for that generation. A stopped child retries independently. In-flight verification and protection can recover their private attachments while business access remains closed. See the [restart checkpoint](../../../ui/local-gateway-2026-12-16.md#restart-isolation). The assignment includes the reviewed support contact, which Settings uses on activation and restart. Existing disposable images and assignments must be rebuilt together because the assignment digest includes this field.

The [December 16 follow-up for findings 7 and 8](../../../pending_code_review_comments/PR_1_4E51BAD2_REVIEW_RESPONSE.txt) is implemented for development. In local Docker, a separate worker checks up to six unfinished claims per pass, waits three seconds and resumes from the last invitation ID. Recovery continues after the browser closes. Admin progress reuses an unconfirmed action key only when the operation, action, revision and trimmed reason all match. Once polling confirms absence, Retry gets a fresh key even if the operator keeps the same reason.

Resend is the selected hosted candidate. Keep live delivery disconnected until [sender qualification](../../../active/h07-8-qualification.md#open-gates-before-pilot-0-rollout). Resend returns the original result on identical same-key submission within its [24-hour window](https://resend.com/docs/dashboard/emails/idempotency-keys). This reconciliation can make the first submission if the original never arrived. It requires fresh authorization and an identical request, with a one-minute safety margin. It is not a read-only lookup. Reserve against the configured mail budget before dispatch. On ambiguous acceptance query by the same provider key within the deduplication window. If unresolved, hold for review. Never automatically generate a replacement. Authenticate and deduplicate callbacks. Distinguish provider acceptance from confirmed delivery. A bounce needs attention. Correcting a wrong identity requires a separate reviewed reassignment. Do not edit the recipient on retry.

In both environments use [central invitations](../../../../application/apps/server/app/modules/hosted_access/infrastructure/central_invitations.py) and the existing managed sign-in flow. Accept a valid matching link during pending delivery if the provider response was lost. Require verified invited email, trusted issuer, unique subject, live generation, current epoch, readiness and recovery. Use the durable claim protocol below. After central commitment request fenced activation. Open access only when central and source identities, policy, revision, epoch and ingress agree. Project Active only after verification. A lost acknowledgement resumes the same command. No direct SQL identity edits or implicit session on worker completion.

#### Protecting an invitation before dispatch

The first protection check must cover the admitted assignment and commitment. In the Ready transaction record a monotonic registry watermark covering the invitation generation, outbox, stable provider key and authorization. Repeat for every reissue. Keep delivery queued until a verified Admin checkpoint at or beyond that watermark contains those exact records. A recent timestamp alone is insufficient.

Before dispatch, the Admin recovery owner independently persists and verifies a protected journal entry outside the replaceable registry, off-host for hosted deployments. Include deployment, operator, assignment revision, generation, epoch, provider key, watermark and point reference without link secrets. Record dispatch intent before the network call and append the outcome. On uncertainty use the journal key for lookup. Never infer a failed send from a missing acknowledgement.

If restored before Ready, compare journal entries against restored generations before reopening claims or mail. Fence superseded epochs, invalidate missing or unprovable generations and prohibit replay even if the provider accepted the message. Hold for reviewed reissue after reconciling subject ownership and any source claim. If journal coverage itself is uncertain, block dispatch and old links across the affected scope until reviewed.

#### Claim reservation and recovery

```mermaid
sequenceDiagram
  autonumber
  participant U as Operator Browser
  participant L as Central Identity (login)
  participant IdP as Google / Local Issuer
  participant DB as admin.sqlite
  participant O as Operator Source (access.sqlite)

  U->>L: Open one-time invitation link
  L->>IdP: Authenticate invited account
  IdP-->>L: Verified issuer, subject & email
  L->>DB: Reserve claim (Reserved -> Dispatching, unique commandId & epoch)

  L->>O: Fenced bind command (issuer, subject, bindingId, epoch)
  alt Source confirms binding
    O-->>L: Authoritative binding receipt
    L->>DB: Mark Bound -> Committed (consume invitation, bind subject)
    L->>O: Fenced activate command (enable effective access)
    O-->>L: Authoritative activation receipt
    L->>DB: Mark Active
    L-->>U: Single-use handoff to workspace /home
    U->>O: Complete handoff & open authenticated session
  else Timeout or ambiguous response
    L->>DB: Persist Unknown (retain reservation, block competing claims/reissue)
    L-->>U: Show "We're confirming your access" with Check again
    U->>L: Check again (same commandId)
    L->>O: Query original command receipt
    O-->>L: Adopt retained receipt or confirm absence before safe retry
  end
```

The central identity authority owns one durable reservation per invitation generation and one active claim per assignment. Replace early subject publication and invitation consumption with a transaction reserving the verified issuer and subject, command ID, fingerprint, epoch and expiry. Exclude competing claimants and reissue while unresolved. Keep the operator unbound centrally and access closed.

1. Move Reserved to Dispatching before calling the source. Persist Unknown on ambiguous completion. A matching source receipt advances to Bound. Recheck current authorization and commit the central subject, consumed invitation and activation intent atomically, then mark Committed. Reconcile activation separately.
2. After interruption query the original command. Retry a still-authorized command with identical identity only after authoritative proof of absence under a source fence that excludes late earlier attempts and confirms no conflicting binding. An unavailable lookup or missing response proves nothing. Adopt a matching retained receipt without repeating binding.
3. On definitive refusal, expiry or disable, fence further effects and close as Refused, Expired or Revoked once absence or safe revocation is confirmed. Invalidate the generation. A possible partial binding stays closed in Needs attention until verified and reconciled. Require reviewed reissue for an eligible unbound assignment. A disabled assignment also requires separate authorization to enable.
4. If the browser session expires, offer **Sign in again** at the assigned URL. Reauthenticate the same issuer and subject and resume the retained command without a second consumption. For a committed claim use normal sign-in. Direct terminal failures to support.

### Failure recovery and rollout

**Legacy reconciliation.** Only positively identified H07 jobs can run. Classify all pre-H07 or unknown-provenance operations across every state before startup. Compare protected inventory, actual resource ownership, source binding and effective access with the ledger. For the observed active assignment with a pending commitment and a provision operation in Needs attention, count the reservation once and preserve history and effective access. Record a reviewed reconciliation accepting verified ownership or quarantine the discrepancy from automation and block affected placement. Never replay, reallocate, issue mail or change access from legacy job state.

**Release continuity.** On an in-place release compare assignments, commitments, pending history and valid session continuity under existing expiry and revocation policy. No release step may resurrect a revoked session.

**Disaster recovery.** On a restored copy compare assignments and commitments to the selected point and reconcile later effects separately. Advance fences, revoke historical sessions, require fresh authentication and leave historical commands inert. Reconcile pending work before any newly authorized dispatch. Old cookies must fail.

- On normal startup reconcile eligible H07 abandoned leases, partial effects, unacknowledged claims and queued mail. On control restore suspend dispatch and automatic activation until inventory, access epochs, recovery points, capacity ledger and provider history agree. Fence old workers across restore. Invalidate unprovable outstanding links and require reviewed reissue.
- Alert on stale workers, queue age, repeated failures, protection gaps, conflicting receipts and uncertain delivery. Deduplicate by operation and stage and emit recovery notices. Track time to readiness separately from time waiting for claim.
- Enable by deployment and pin mode per assignment. Exclude every legacy operation from automatic dispatch regardless of state. Keep manual tools from acting on automated jobs. For rollback stop new automated admissions, fence dispatch, preserve state and reconcile outstanding work before reviewed takeover. Keep active operators available.
- For hosted deployments, before manual container restart or recreation verify fresh off-host protection for every affected existing target. Follow the [post-deployment smoke policy](../../../active/HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md) after every hosted deployment. Qualify first in isolation, then one approved canary before expanding. This design does not authorize production changes.

## Resolved design decisions

All 12 decisions govern H07 implementation. The deployment owner must provide the qualification evidence below before enabling hosted automation.

| # | Context | Accepted decision |
| --- | --- | --- |
| 1 | Pilot 0 allows manual completion. H07 requires automatic activation and remains gated by the repeat-use evaluation. | Deliver under H07 and retain the gate. Do not silently change the live pilot. |
| 2 | The admission handbook suggests Pending for unknown capacity. The create transaction rejects insufficient or stale evidence. | Reserve Pending for accepted work. Keep rejected requests as editable drafts with a refresh action. Defer a waitlist. |
| 3 | The current provisioner can succeed without host hooks and before recovery proof. | Require verified external receipts through Protect before publishing Ready. Block legacy bypasses. |
| 4 | The assignment requests enabled access at creation. The operator has not claimed it yet. | Preserve desired intent and enforce disabled effective access until verified claim. Separate ordinary pre-claim closure from an explicit Admin disable. |
| 5 | Hosted Google OAuth testing relies on a separately maintained test-user list. | Confirm the deployed audience. Require prequalified recipients during testing or an approved production audience for arbitrary invitees. Display the restriction before submit. Never claim a portal action adds a Google test user. |
| 6 | The wizard restarts services and directly completes identity binding. | Require acknowledged projection updates and typed claim receipts. Treat lack of either capability as a rollout blocker. |
| 7 | Current invitation issuance returns a one-time link and relies on manual delivery. | Qualify a transactional sender, sender domain, key management, deduplication window, bounce handling and actual limits. Keep identity-provider quotas distinct. |
| 8 | A lost mail acknowledgement may coexist with a valid link. | Preserve single-use claim during pending delivery. Reconcile provider acceptance separately. Never show “Delivered” on API acceptance alone. |
| 9 | Sample data currently depends on manually installed assets. | Pin a verified release bundle and disable only the sample option when absent. No fallback to Empty after review. |
| 10 | A failed setup may own real disk or runtime resources. A worker lease can expire while those resources remain in use. | Allow cancellation before submit. After commit offer disable and reviewed retirement. Never expire resource ownership with a worker lease. |
| 11 | The general onboarding guide mentions proposed paid plans. Paid sizing and billing come later. | Restrict H07 to Free and exclude paid offers and grants until their gates pass. |
| 12 | The schema contract describes a greenfield baseline while live Pilot 0 stores already hold assignments. | Keep the latest baseline for development. Require separate release continuity and disaster recovery rehearsals. Preserve assignments, commitments and history in both. Revoke historical sessions and fence restored commands on restore. Never reset live stores. |

### Deployment scope

Both portals are required for H07 completion. The existing static local fixture remains available alongside dynamically provisioned operators. Local verification uses real containers, storage and restore checks with simulated identity and delivery. Hosted prerequisites remain mandatory in hosted mode. The local development profile may be exercised before the hosted rollout gate opens.

### Hosted rollout prerequisites

Before the first hosted canary, record the repeat-use gate outcome, verified Google audience and eligibility process, and the selected sender with its approved budget and tested limits. Include proof of projection acknowledgements, source claim receipts and a successful preservation rehearsal on an isolated copy of the live stores. Apply the separate continuity and restore checks in [Failure recovery and rollout](#failure-recovery-and-rollout). Require a measured capacity publication, verified origins and a signed disposition for every legacy discrepancy. Keep automation disabled if any evidence is missing. Local test results cannot substitute for these checks.

## Ordered implementation slices and acceptance

Deliver each slice in both environments. Each slice includes its Admin or operator surface, authorization, diagnostics and focused tests. Keep the automatic action off until the full path qualifies.

| Slice | Deliverable and exit proof |
| --- | --- |
| H07.1 · Implemented | Pin the two deployment profiles, adapter contracts, prerequisite checks, automation mode, job and receipt ownership, schema resources and dictionaries. Prove fresh initialization, rejection of incompatible stores, indexed reads and safe handling of legacy rows. Show prerequisite status. Verify the latest development baseline without resetting existing stores. |
| H07.2 · Implemented | Build environment labels, preview, review, hosted MFA and local test confirmation, atomic admission and Pending detail. Two racing submissions for the last slot yield one reservation. Lost response recovers the original assignment. Rejected drafts create no Pending row. Verify Free-only admission and the missing-bundle behavior. |
| H07.3 · Implemented | Add supervised worker and isolated local Docker controller, fencing, timeline, retry and reconciliation. Kill workers before and after dispatch and verify takeover without duplicate effects. |
| H07.4 · Implemented | Prove dynamic local container and URL allocation alongside hosted provisioning. Automate storage, access, seed, recovery registration, runtime and route checks. Show each stage. Prove empty and sample isolation and denial before claim. |
| H07.5 · Implemented | Integrate hosted off-host verification and local isolated restore proof and readiness publication. Failed backup blocks every invite path. Repair resumes without rebuilding. |
| H07.6 · Implemented | Deliver outbox, hosted sender, local test inbox, delivery status and controlled reissue. Prove lost acknowledgements, bounce, quota exhaustion and old-link invalidation. |
| H07.7 · Implemented | Complete projection refresh, Google and synthetic sign-in, claim, automatic activation and operator recovery screens. Verify simultaneous claims, lost source receipts, disable races and activation without manual binding or service restarts. |
| [H07.8 · Candidate verified](h07-8-checkpoint.md) | Rehearse local multi-operator onboarding and cleanup, hosted end-to-end onboarding, restore and rollback. Verify all hosted prerequisites before starting the canary. Update support procedures and manuals. Demonstrate one Admin authorization through first business session without terminal intervention. |

### Validation matrix

| Scenario | Required evidence |
| --- | --- |
| Admission and cutover | Refresh during MFA, miss one run, then expire the sample. Verify unchanged eligibility proceeds, changed terms require review and expiry blocks. Reject stale hosted origins. Restart with mixed legacy states and prove no replay, duplicate commitment or invitation |
| Submission recovery | Reload after dropped POST and dropped response. Race delayed create against closure. Exactly one committed result or a closed attempt with safe re-entry |
| Local adoption and isolation | Start twice from a preserved fixture plus children. Stop one child and verify only its evidence becomes unavailable. Restore siblings independently and reject swapped receipts. Exercise fixture, invitation, callback, direct return and cross-host rejection |
| Claim interruption | Crash before dispatch and after source binding separately. Verify fenced retry versus receipt adoption, expired browser recovery, refusal, expiry and disable |
| Control continuity | Compare in-place session continuity with mandatory logout on restore. Restore the last pre-Ready checkpoint after provider acceptance. Recover the journal key, reject the old link and prove zero duplicate sends or untracked claims |
| Local Docker end to end | From Admin create one empty and one sample operator alongside the fixture. Claim both via the test inbox. Verify separate URLs, sessions, persisted updates and volumes after restarting the stack. Confirm zero external mail or cloud calls |
| Local failure recovery | Stop the controller after container creation, exhaust capacity, corrupt a backup, simulate bounced mail and switch identities. Retry only the failed stage. Verify one container per assignment and safe retirement of just one test operator |
| Environment separation | Reject local proofs, receipts and restored jobs in hosted mode. Verify hosted packages exclude test routes and cannot select local adapters. Reject forged hosts and cross-operator cookies locally |
| Happy path and accessibility | Empty and sample runs, keyboard and narrow viewport, browser closed mid-job, refreshed detail, correct first workspace, no cross-operator exposure |
| Invalid combinations | Duplicate identity or slug, wrong Google account, expired MFA, incompatible release, stale observation, oversize seed and unavailable mail show safe remedies without unauthorized access |
| Retry and concurrency | Double-click, duplicate callback, delayed worker, concurrent reissue and claim, later disable. One assignment, one commitment, one accepted generation per send and no stale enable |
| Transaction rollback | Inject failure after each admission write. No partial registry or ledger state. After external effects preserve evidence and reconcile instead of deleting resources |
| Persistence | Restart each authority between stages. Verify constraints, schema rejection, retained history, lease recovery and no secret in logs or browser persistence |
| Backup and restore | Corrupt or stale point blocks readiness. Restore Admin and operator at different checkpoints. No duplicate mail, resurrected access or lost resource commitments |
| Query budget | Compare 1, 10 and 100 synthetic rows. Fixed query count per directory page, indexed due-job selection, bounded history and no per-row host calls. Record timings independently of capacity qualification |
| Release | Verify other operators remain available, alerts recover, automation can be paused and all five required live smoke checks pass after deployment |

## Local sender recovery checkpoint

[Finding 14 passed isolated Docker verification](../../../ui/local-gateway-2026-12-16.md#sender-crash-recovery). Local Docker restarts the sender on unexpected exit and respects deliberate stops. The health check requires HTTP 204 over the private identity socket. The gateway continues to require an active assignment response on each business request. See the [local runbook](../../operations/local-docker-test-stack.md#check-the-local-sender).
