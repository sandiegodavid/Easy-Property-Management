# H07.8 · Onboarding qualification

**2026-12-16 · Local rehearsal and isolated GCP infrastructure checks passed. Hosted application qualification remains open.** No cutover, invitation delivery, webhook activation or hosted canary. Pilot 0 stays on its existing admission procedure.

[Design and validation matrix](automated-provisioning.md#validation-matrix) · [Run the rehearsal](../../../../application/deploy/hosted-mvp/local-test/README.md#isolated-onboarding-rehearsal) · [Browser results](../../../ui/h07-8-onboarding-validation.md) · [Remaining gates](../../../active/h07-8-qualification.md)

## Evidence

| Check | Result |
| --- | --- |
| Admin through first business write | Disposable Docker Desktop and Chromium passed. One review and authorization per operator. Empty and sample workspaces use synthetic identities and the local test inbox. No manual provisioning step. |
| Local source isolation | Fixture and assigned sources expose separate private observation sockets. Admin resolves `workspace_slug` from the Admin registry (`operators` table), queries the dedicated fixture or assigned observation socket, verifies deployment, operator, workspace and epoch against `access_meta`, and reads access state, usage and revision. A stopped source fails independently. Cross-workspace cookies were rejected. |
| Pause and resume | Worker and controller stopped while existing operators retained service. Both assigned business listeners recovered from protected state and the original browser sessions reopened distinct drafts. The sender restarted. This tests dispatch interruption, not a hosted release rollback. |
| Two full local restarts | Admin, fixture, gateway, worker, controller, sender and both children restarted twice. Registry assignments, access epochs, commitments, release bindings and invitation states matched the original snapshot after each restart. The repeat runs used disposable volumes. |
| Control restoration | Six SQLite copy tests passed for an interrupted worker, pending and sent invitations, interrupted activation and completed assignment. The restored registry fences jobs, suppresses old pending delivery, preserves commitments and requires a fresh qualification bound to the latest hold. [Restore procedure](recovery.md#automated-onboarding-after-control-restore). |
| Focused backend | 63 passed across restore, claims, sender, worker, reviewed admission, directory query budget, control recovery, assignment host and workspace audit. One additional Admin review HTTP test passed. Hosted adapters used test doubles. |
| Static validation | Ruff check and format check passed for 15 changed Python files. Module complexity reported zero findings. No frontend source, schema, business data invariant or workspace validator changed. Restore rules operate on Admin records only. |

## Additional qualification on December 16

- Focused backend runs passed 69, 15, 35 and 1 tests respectively (115 distinct cases after removing five repeats). The first group covered Admin admission, claims, workers, delivery, recovery, host assignments and workspace initialization. The second covered restore, relay identity, tunnel registration and backup alerts. The third covered capacity, gateway projection and Admin disaster recovery. The last replayed startup twice against all six legacy operation states. Each remained blocked with its single reservation and no invitations.
- The local directory used four queries at 1, 10 and 100 operators. One instrumented first-page read took 0.955, 0.746 and 1.450 ms respectively with a limit of 20. These are single observations on synthetic capacity, unsuitable for sizing a host.
- Two sibling recovery points restored independently to scratch. Each rejected the other's assignment. After deliberate corruption of the first backup, only its restore failed. The second remained usable.
- A control copy from immediately before Ready was restored after test inbox delivery. The independent sender journal detected missing history, the old handoff failed, no invitation was recreated, and the reservation remained held. The journal was read from a separate local directory. Off-host key recovery remains unverified.
- The controller interruption Docker test passed in 55.85 seconds. Both containers existed before route publication. A new controller inspected and reused each original container ID. Unknown hosts, cross-origin requests and wrong-account sign-in were rejected. The separate 390 × 844 Chromium rehearsal passed in 134.11 seconds with keyboard activation, no horizontal page overflow at review or progress, closing the Admin tab mid-job and returning via **View progress**.
- The hosted-profile test exercises protection, dispatch and automatic sign-in with simulated dependencies. Relay, registered origin, capacity, gateway and backup-alert checks are isolated contract evidence only. They do not prove current cloud configuration, production alert delivery or provider acceptance.

## Local Docker reset · passed

The approved greenfield reset replaces the local adoption requirement. Only Docker Desktop's `epm-local-hosting-test_epm_local_admin_data` and `epm-local-hosting-test_epm_local_operator_data` volumes were deleted. No old records were migrated. The new local image is `sha256:0f9dbf025365698c9aae4441008ca413246823aa1fa713a56c60d55875734d4a`.

- Fresh Admin, hosted access and recovery stores passed the application schema validators. The synthetic demo contains 14 properties.
- Chromium completed one Admin authorization, returned via View progress, opened the local test invitation and signed into Oak. The empty workspace had zero properties. Both authenticated bootstrap reads succeeded.
- After removing the temporary qualification mount and recreating local Admin, demo and oak remained active with two active commitments, a single successful Ready job and an active claim. The consumed invitation outbox entry was suppressed. The synthetic sender has no network. Further automatic admission is disabled by default.
- Both local workspaces remain available for testing. The hosted stores, rollout gates and live delivery settings were untouched.

## Pre-gate review · December 16, 2026 · 17:04 UTC

**Blocked for admission.** Read-only inspection of Pilot 0 instance 6955052781247608210. No hosted deployment, backup capture, ledger write, restart or email. The following results supersede historical host counts for this review only.

| Section 1 item | Evidence and disposition |
| --- | --- |
| 1 · Identity | Identity Platform Google provider enabled, client project number matched. Runtime project, token audience, issuer, no tenant, login/admin origins and Google callback matched. Authorized domains include stedana.com and both subdomains, plus historical epmdemo.xyz login and Admin. The existing source subject matches its registered binding. Google Auth Platform publishing audience and test-user membership were **not independently verified**. The documented Testing policy requires exact-account approval. |
| 2 · Capacity | Two vCPUs, 8,319,676,416 bytes RAM, 6,497,742,848 available. Data mount ext4 with project quotas, 49,810,518,016 bytes and 3,276,733 inodes available. Boot volume 12,632,580,096 bytes and 2,349,487 inodes available. Dec 8 snapshot exceeded its five-minute validity and reports 4,000 vs 2,000 actual millicores. **Zero verified additional slots**. Physical free space does not authorize placement. |
| 3 · Inventory | One active enabled Operator, one pending commitment (500 millicores, 256 MiB RAM), one provision and one component deployment in needs_attention. Observed release absent. Docker reported no explicit memory, CPU quota or PID limit on this Operator. Preserve its access, count once and block placement pending signed reconciliation. |
| 4 · Recovery | Operator unchanged, verified Dec 11 20:05 UTC, assessment Dec 15 20:04, retain through Dec 18 20:05. Protected business revision, files and generation match catalog point. Admin healthy, verified Dec 16 00:51, retain through Dec 23 00:51. Both have nonempty bytes, manifest hashes and zero consecutive failures. Backup timer active. Catalog checks passed at observation time only. Off-host bytes, keys, coordinated restore and fresh restart points remain separate gates. |
| 5 · Routes | Active gateway config and tunnel include login, admin and demo-a.stedana.com. Admin root and callback returned 200. Login root 403, Operator root and /home 404, unauthenticated bootstrap 401 and auth start 303. Protected peer, deployment, identity, epoch, access and private socket UID/mode matched. Neither inspected inventory database had ingress or resource bindings. Require authoritative projection acknowledgements and signed reconciliation before rollout. |
| 6 · Faults | 19 focused network-disabled Docker tests passed including provider uncertainty, worker recovery, rollback, restore, upload failure, deduplicated overdue alerts and recovery notices. One dependency deprecation warning. [Five local smoke checks](../../../ui/h07-8-onboarding-validation.md) passed. Live alert transport was not exercised. |
| 7 · Automation | [Read-only preflight](../../../../application/scripts/h07_preflight.py) returned blocked on stale capacity, unmatched reservation, unresolved operation and release drift. Identity, registered hosts, services, source, sockets and catalog checks passed. 19 focused preflight tests passed. Ruff check and format passed for 17 Python files, with zero module complexity findings. No Operator workspace schema or validation rules changed. |
| 8 · Procedures | [Canary and rollback](../../operations/pilot0-release-rollout.md#h07-read-only-qualification-and-canary) and [support triage](../../operations/pilot0-admission-and-incidents.md#h07-preflight-triage) updated. |

Running image observations, not approved rollback pins, were Admin `sha256:fbd748d8c3ffbbb230337f27672b8479bb841ce2dc8ff4f5772144816c9ea7f8` and Operator `sha256:aa1ed43778281d3848c605925b38ebc19bd00f74e8d8061d6f09064a5c3990ff`. The live registry has no H07 invitation outbox. Existing Pilot 0 email-link authentication was configured enabled and left unchanged. No H07 transport was enabled.

## Isolated GCP replacement

On 2026-12-16 both VMs were RUNNING in us-west1-b, project `project-47b72bb7-ba90-42c9-910`. Pilot 0 remains on `epm-h02-host` (6955052781247608210). No changes to its resources, identities, stored data, email settings or routing. The parallel VM incurs compute and disk charges.

| Candidate check | Observed evidence |
| --- | --- |
| Identity and isolation | `epm-h07-candidate` (5946111602763725039), e2-standard-2, 2 CPUs, 8,124,652 KiB RAM. OS Login through IAP, no VM service account, Shielded secure boot, vTPM and integrity monitoring enabled. Only SSH and loopback DNS listening after validation. No tunnel, serving containers, sender credentials or queued invites. |
| Bootstrap | Repository-based startup and verified public packages. Ubuntu 24.04.5, patched GCP kernel 7.0.0-1021, Docker 29.9.3. During reboot OS Config agent shutdown took over a minute. Allow for delayed SSH availability. No failed units after boot. |
| Persistence | Separate 20 GB boot and retained 50 GB balanced PD `epm-h07-candidate-data` with guest device name `epm-h02-data`. UUID `acf1e7e8-3cde-4855-aab2-acd5a2ef684e` mounted automatically at `/srv/epm/data` with ext4, nosuid, nodev, noexec and prjquota. Docker started automatically. |
| Limits | Disposable project 2099001 returned EDQUOT for bytes and inodes before and after reboot. Scratch limits 1 MiB and 16 inodes, removed after the checks. Free after reboot 49,816,596,480 bytes and 3,276,775 inodes on data, 14,093,860,864 bytes on boot. Idle measurements do not establish placement capacity. |
| Fresh databases | Packaged initializers and validators under `/srv/epm/data/h078` passed for host inventory, Admin, Admin recovery, access, Operator recovery and workspace. No operators, commitments, jobs, admission attempts or outbox entries. All six revisions and file hashes matched across reboot. SHA-256 of the six-line manifest `aeac035cba6f75d16ba7e7dada21523a7b3b7607b3b2b961a703805003ad7088`. |
| Recovery | Each empty database was independently backed up through SQLite and restored to disposable files on the same disk. All six passed integrity, foreign keys and logical dump equality. Scratch removed. See the synthetic off-host checks below. Provider-backed recovery remains open. |
| Focused local tests | 192 passed across test_hosted_gcp, test_h06_image_schema_qualification, test_hosted_schema and test_h07_preflight. Five more passed in test_assignment_host and test_assignment_recovery. |

Candidate SHA-256 pins for offline qualification only

- Transferred package archive `07279935766b29129bf253df94ae7d0937e249097c6ab84e3306a3a642441dca`
- Admin image ID `c89329f91f9d68530d910ee3355e2df567331b6ad4558227a91de54015211ce2`
- Operator image ID `698f1df1deef263918dfbc9cbf0fb293cb2f81a247531f93c6ff4a51cbcf50cd`
- Host agent wheel `eeb9dccab1391319371e2adbce6c75259bf333b627ff214ab27e0ea4d59c094d`
- Host agent lock `f412c378238462c445be5af708b4db23d4fa734dee72b768bb62d3433aeb23bc`

The validation containers ran with networking disabled and exited. No hosted application deployment took place. The empty stores are qualification fixtures only. Require dedicated isolated identity, recovery and routing configuration before service rehearsal. Leave the pilot running and do not switch traffic or retire its disks without explicit approval.

## Candidate isolated rehearsal

December 16, 2026

**Offline checks passed. No deployment or cutover.** Both instance IDs above remained RUNNING at the final check. Pilot 0 was not restarted or modified. No real mail, webhook or external provider action. The candidate still had only SSH and loopback DNS listeners, no containers and six unchanged persistent database hashes after cleanup.

### Focused evidence

- **89 distinct tests passed on GCP.** Ran the Admin image with the packaged agent Python modules, combined migration resources, focused test helpers and synthetic fixtures. Non-root, read-only container, no network, dropped capabilities, separate disposable data-disk scratch. This exercises packaged logic with test adapters. It does not validate a serving image or real external integrations.
- The first bundle lacked a recovery fixture. After supplying it, 83 tests passed and six were rejected because mounting the application at `/test` made its repository root `/`. Mounting at `/sandbox/application` kept scratch outside the repository. All 13 tests in the assignment and pre-Ready rerun passed, including the six failures. No safety check was changed. Starlette warned about the test client's httpx dependency.
- Admin control, provisioning worker, automatic claim, mail dispatch and provision restore covered stale review and expiry, delayed submission, recovery fences, conditional retry, role and claim races, disable, generation and dispatch uncertainty. Pre-Ready control restore after simulated delivery detected journal divergence, preserved one commitment and blocked the old link and repeat dispatch.
- Assignment host, workspace and recovery covered hosted-profile protection through claim with simulated dependencies, empty and sample initialization, refusal to replay partial seed, swapped sibling evidence and isolated backup corruption. H05 control recovery and backup runner tests covered damaged stores, failed uploads, restart reconciliation, retention, independent alerts and recovery. No protected pilot data entered the harness.
- **93 local checks passed** across capacity measurement and planning (38) and registration, identity relay and gateway (55). One relay case required a rerun outside the local sandbox to bind its temporary socket.
- With a 20-row limit, 1, 10 and 100 operators each used four queries on the candidate. One first-page read took 3.938, 3.860 and 6.910 ms respectively versus 0.955, 0.746 and 1.450 ms locally. These single samples establish bounded query counts only.

### Independent synthetic database restores

SQLite backups from the disposable tests went over pinned IAP SSH to private temporary storage on the development host. Each was restored separately. Matching SHA-256 hashes, integrity, foreign keys and current schemas passed. Both Operator audits passed with manifest and local content explicitly skipped for database-only input. Source points, local copies, test harness and disposable scratch were removed. These checks cannot establish object-store, key or full file recovery.

| Point | Verified restored state | SHA-256 |
| --- | --- | --- |
| Admin before Ready | One commitment, zero invitations | `46d38d25bde05192b9f26cf1e5cf42518e03427d9548033799f2d79b1c2bc945` |
| Empty Operator | Zero properties, distinct workspace ID | `e0c90dbc7ca89cc65746a3eb19c8dd0261c8d502a39794b7e1118d656723e629` |
| Sample Operator | 14 properties, distinct workspace ID | `a77a12c2fe7c0d6377fea87313f0bc493a25e058ee281568a85298c7adba79c8` |

### Independent blockers

The [capacity runner](../../../../application/deploy/hosted-mvp/gcp/measure_capacity.py) checks for active gateway, egress, tunnel and guardian services. All four were inactive. Its fixed H02 Operator digest also differs from the H07 candidate build. Requalify with an approved matching base and the real shared-service footprint before publishing capacity. Never use idle readings or bypass these checks.

Protected service rehearsal requires isolated registered origins, scoped identity and recovery credentials, approved routing, a protected inventory and a canary session. No such services or credentials were attached to this candidate. Real browser onboarding, source and projection acknowledgements, provider-backed file and journal recovery and release rollback remain unverified. Signed legacy disposition, preservation scope, audience eligibility and sender approval require separate decisions. Repeat-use approval alone cannot satisfy them.

## Before hosted application qualification

1. Record the Pilot 0 four-week repeat-use decision. From the Nov 24 launch the earliest four-week point is Dec 22, 2026. Passing the date alone is insufficient.
2. Obtain current Google audience and eligibility evidence, measured capacity, approved origins, installed artifact pins, signed legacy dispositions and isolated preservation results. Verify protected registration, projection acknowledgements, relay identities and source claim receipts.
3. Complete the [sender qualification](h07-6-checkpoint.md#qualification-before-live-delivery) under separately approved isolated conditions. Require domain authentication, protected secrets, budget, limits, replay, bounce and suppression evidence. Keep production sends disabled.
4. Rehearse in-place continuity, separate off-host restores, journal recovery, revocation and release rollback using isolated hosted infrastructure. Verify real hosted Admin through first business session and compare unaffected operators. Record missing matrix cases separately in the [remaining plan](../../../active/h07-8-qualification.md).
5. Only after evidence review and separate authorization, protect each affected target off host before restart. Run SMOKE-01 through SMOKE-05 immediately after any hosted deployment and require all five before expansion. No local result passes this gate.
