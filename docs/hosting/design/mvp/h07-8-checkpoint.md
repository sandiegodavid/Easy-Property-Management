# H07.8 · Onboarding qualification

**2026-12-16 · Local rehearsal and isolated GCP infrastructure checks passed. Retained quotas reconciled. Hosted application qualification remains open.** No cutover, invitation delivery, webhook activation or hosted canary. Pilot 0 stays on its existing admission procedure.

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

## Isolated services and H07 capacity

December 16, 2026 · [Candidate procedure](../../operations/local-dev-and-qualification.md#isolated-h07-service-and-capacity-checks)

- Installed network policy, ingress projection, gateway, egress, dedicated tunnel and containment guardian on `epm-h07-candidate`. The protected host inventory is separate from the six schema fixtures. No application deployment, DNS changes, production identity, backup or delivery credentials. The earlier no-tunnel observations describe the initial bootstrap only.
- The general installer was rejected by automatic approval review because it could access live provider secrets. The new isolated installer mode accepts only a pre-staged candidate tunnel with a fresh inventory and reserved domain `h07.invalid`. It refuses backup configuration. Root-only credential, local staging copy removed. Tunnel `4729032d-4f2c-49a9-90a1-29e5201fe27e` registered four connections. Its only ingress rule returns 403. The gateway also returned 403 to the tunnel principal for an unknown host. A direct root loopback request timed out under network policy.
- Caddy 2.11.9 executable SHA-256 `a563843e11cbce39c557bd429ebb787d56f49d51d9bbb3292cd9b36b37a60cdf`, cloudflared 2026.12.1 SHA-256 `0b11d07d65a43a66da5f9a883a8defe8aa5da0d69b4cfcf461601cd32cbf7657`. Both release downloads matched published hashes.
- The capacity fixture inherits the pinned H07 Operator image above and adds one actor layer. Docker networking is disabled for each actor. Initial setup exposed a missing qualification parent directory and an import of a lab-only module excluded from the host wheel. The directory was prepared separately. Shared fixture inputs now load independently of the disk laboratory.
- **153 focused tests passed** across GCP setup, capacity, lab manifests, protected services, service runtime, networking and supervisor. Ruff lint and format checks passed for all eight changed Python files.
- Runtime bounds per actor were 250 millicores, 768 MiB RAM, 64 processes and 512 file descriptors. Workspace, control and scratch project limits were 256, 64 and 128 MiB with 8,192, 4,096 and 4,096 inodes. The candidate profile retains a 50,000,000-byte logical allowance. This workload uses synthetic SQLite data and local backup I/O. It does not establish real provider restore readiness, tier sizing margins or a production operator limit.

### Capacity result

**Measured candidate passed on the second run. Admission remains disabled.** The first trial `h02-capacity-55f6aabb8f184148adc896adb4b65ba0` crossed a host abort threshold during simultaneous faults. All actors were stopped and no profile was issued. Its collector did not distinguish memory from disk pressure. The exact cause remains unknown. The repeat used the same 1 GiB memory and 2 GiB per-filesystem abort thresholds, added per-resource diagnostics and sampled memory independently. Retain this variability as a risk before approving production capacity.

| Actors | Stage | Total successful requests | Slowest actor p95 (ms) | Minimum sampled available memory (MiB) |
| ---: | --- | ---: | ---: | ---: |
| 2 | Empty | 352 | 9.01 | 6751 |
| 2 | Loaded | 10 | 7.09 | 6674 |
| 5 | Empty | 870 | 12.69 | 6200 |
| 5 | Loaded | 17 | 31.90 | 6033 |
| 6 | Empty | 1044 | 12.19 | 6003 |
| 6 | Loaded | 16 | 8.68 | 5788 |

All four growth decisions passed fresh headroom checks. Each loaded actor completed a SQLite backup. At six concurrent faults all actors preserved acknowledged writes, enforced byte and inode limits, contained process, descriptor and memory exhaustion, and kept shared memory read-only. Slowest post-fault probe 21.16 ms. Minimum runner-observed available memory 3495 MiB. All six log bounds and stops verified. No running containers remained. The four long-running services reported zero restarts, the gateway still denied access, and the original six database hashes matched. The service inventory contained only revision and host identity. Both trials retain stopped fixtures and about 770 MiB of data each for review. Account for retained quota reservations before reuse.

The verified source bundle is under `/opt/epm-h078/trial2`. The runner retains its historical directory prefix. The validated files are under `/srv/epm/data/qualification/h02-capacity-bce94b4d7c80447abdd873f945465ec0`. Validation regenerated the candidate document from the exact progress bytes with the pinned H07 image, source manifest and runtime policy. The actor layer prefix matched the H07 base.

| Input or output | SHA-256 |
| --- | --- |
| Qualification source | `1cd2aaef758e672f87a7b512f0cafbdae50194ae26b3e48575ff191583346985` |
| Runtime policy | `9fe9dc2cfce2b513d31559bc302fe7cb9f07a68142de38cf5e503f306da786d6` |
| Actor image ID | `ea1fc0a3fbbb40654f47d3bfd9f1bc73de495e0f3b6407b8670b36bf6f917284` |
| progress.json | `1e316646ea594ac1915543677ab134d1c0d8ba9e52d9f277a1b46f9bff4cbc20` |
| candidate-profile.json | `173e7afb2dda5b9a7333ea81330dfd1f290b2b4bfbabb31b7bc7ed37f5c6e853` |

### First abort investigation

December 16, 2026 · Times in UTC, matched to the first trial directory above.

| Time | Evidence |
| --- | --- |
| 22:47:13.003–13.005 | Six scratch command files record the start of the fault stage. The preceding loaded stage had at least 5,779 MiB available memory, 13,247 MiB boot and 46,376 MiB data space in its samples. |
| 22:47:41.980 | Docker received the first termination signal during abort containment. The runner had already hit a reserve threshold. |
| 22:47:45.792–46.487 | Docker recorded six OOM events. The kernel identified each as a container memory constraint. The injected child memory kills happened after the abort. |
| 22:47:46.723–46.975 | All six scratch results were written during shutdown. The first container took the full ten-second stop timeout. The results do not override the failed host check. |
| 22:47:52–22:48:43 | All six fixtures exited. The record reports zero stop failures. |

The original runner discarded the unfinished stage and used one error for three thresholds. Sysstat samples at 22:40:07 and 22:50:09 bracket the event without measuring it. No precise attribution to memory, boot or data space is possible from the retained evidence. The runner now saves the failing resource, available bytes and threshold in `abort_reserve` before containment writes the failure record. No threshold was relaxed.

### Six-Operator reliability trial

**December 16, 2026 · Passed within the synthetic workload.** Two separate cold trials now passed after the initial abort. The third trial used the same pinned H07 Operator base, runtime policy and host reserves. It completed all 12 stages, including three consecutive concurrent fault rounds with the same six actors. Every recovery stage required application reads and SQLite backup output on every actor. The validator checked the ordered rounds, four growth decisions, original base layers, runtime policy, manifest and measurement hash.

| Round | Lowest available memory during fault (MiB) | Slowest survival probe (ms) | Recovery requests | Slowest recovery actor p95 (ms) |
| --- | ---: | ---: | ---: | ---: |
| 1 | 3344 | 36.21 | 12 | 12.13 |
| 2 | 3185 | 56.90 | 13 | 8.35 |
| 3 | 3100 | 19.49 | 13 | 10.59 |

Six read-only post-stop SQLite integrity checks passed. Each benchmark contained the three expected acknowledged rows in order. All logs stayed bounded, all actors stopped and all protected services remained active with zero restarts of the four daemons. The original six schema fixtures were unchanged. The gateway returned 403, business admission and live invitation delivery remained disabled, and both VMs remained running. Three retained trials use about 2.26 GiB on disk. Count their project reservations before placement.

**Headroom risk.** The independent quarter-second monitor observed 1,351,424 KiB available at 23:08:11 UTC during startup, only about 296 MiB above the 1 GiB abort threshold. Boot and data free space had minima of 13,802,876,928 and 46,236,073,984 bytes respectively. Available memory fell by about 2.8 GiB in 11 seconds with nearly flat anonymous memory and cache. [E2 memory ballooning](https://docs.cloud.google.com/docs/compute-area/memory) is plausible. The VM had both inflated and deflated 2,926,358 pages cumulatively. Balloon sampling began after the dip and cannot establish causation. The checkout now captures balloon counters alongside each memory observation and saves both disk samples on abort. This additional diagnostic was added after the trial bundle was pinned and was tested locally. Ballooned memory is never credited toward capacity.

Use six as a tested synthetic cohort only. Require fresh headroom checks with the actual serving stack, sustained load and attribution of any repeated reserve failures before setting an operational limit. No live deployment, admission publication or cutover occurred.

[Repeat procedure](../../operations/local-dev-and-qualification.md#repeated-six-operator-reliability-check) · 156 focused tests passed. Ruff checks and formatting passed. Source under `/opt/epm-h078/repeat3`, independent telemetry in `/opt/epm-h078/monitor3.log`, evidence under `/srv/epm/data/qualification/h02-capacity-1e5bbd92b105468ba2eb4f00d3b943e0`.

| Artifact | SHA-256 |
| --- | --- |
| Qualification source | `1ae62416102336b6de92a29a8614aa09add24f7861c57a67d51ccc699cd12430` |
| Actor image | `9339d351de96c7ffba8bb7f196ed4cf442b71ff7e7dd20c9607e6cfae84fc083` |
| progress.json | `ca08063254c694a2adb3cee03faf84645037fdc0bf727a91ea25d9516e121794` |
| candidate-profile.json | `a1061f784e835ecfd521a27c118b8dfbe49a3adee81b104b0df684c9d3cf330e` |

### Independent blockers

Serving an application still requires approved isolated origins, scoped identity and recovery credentials, registered source bindings and an authenticated canary session. The empty protected inventory and deny-only tunnel cannot serve business traffic. Real browser onboarding, source and projection acknowledgements, provider-backed file and journal recovery and release rollback remain unverified. Signed legacy disposition, preservation scope, audience eligibility and sender approval require separate decisions. Repeat-use approval alone cannot satisfy them.

## Before hosted application qualification

1. Record the Pilot 0 four-week repeat-use decision. From the Nov 24 launch the earliest four-week point is Dec 22, 2026. Passing the date alone is insufficient.
2. Obtain current Google audience and eligibility evidence, reviewed capacity publication and fresh headroom, approved origins, installed artifact pins, signed legacy dispositions and isolated preservation results. Verify protected registration, projection acknowledgements, relay identities and source claim receipts.
3. Complete the [sender qualification](h07-6-checkpoint.md#qualification-before-live-delivery) under separately approved isolated conditions. Require domain authentication, protected secrets, budget, limits, replay, bounce and suppression evidence. Keep production sends disabled.
4. Rehearse in-place continuity, separate off-host restores, journal recovery, revocation and release rollback using isolated hosted infrastructure. Verify real hosted Admin through first business session and compare unaffected operators. Record missing matrix cases separately in the [remaining plan](../../../active/h07-8-qualification.md).
5. Only after evidence review and separate authorization, protect each affected target off host before restart. Run SMOKE-01 through SMOKE-05 immediately after any hosted deployment and require all five before expansion. No local result passes this gate.

## Sustained six-Operator trial · December 16, 2026

**Passed on the isolated candidate.** `epm-h07-candidate`, instance 5946111602763725039. No cutover, live email or admission. The transient systemd unit `epm-h078-sustained4` exited successfully. Inspect `/opt/epm-h078/measure4.log`, `monitor4.log` and `/srv/epm/data/qualification/h02-capacity-69d36f79e496490ab3ff4b8ac17a6766/progress.json`. The verified source under `/opt/epm-h078/sustained4` has manifest SHA-256 `9b779a5d5bfa51798417b89faaeac1ef7a42d0ae967fdd610d8a357153ffa573`. Use the original pinned H07 base and policy above. [Run procedure](../../operations/local-dev-and-qualification.md#sustained-six-operator-load).

- 164 focused tests passed. Ruff checks and formatting passed. The trial passed the empty and loaded stages at 2, 5 and 6 and all four headroom checks. The six actors started the sustained stage around 23:24:27 UTC.
- At 23:28:41.997 UTC the monitor saw 1,825,980 KiB available with 4,277,180 KiB ballooned. At 23:28:54 it saw 6,064,928 KiB available with zero ballooned. This explains this dip without attributing the earlier failed run.
- All nine stages passed. The six synthetic actors overlapped for 620.71 seconds under continuous load. All 60 actor windows ran for at least 60 seconds and completed property reads, benchmark writes and SQLite backups. The 717 sustained requests split 115, 117, 132, 117, 118 and 118 across actors. The slowest actor-window p95 was 163.31 ms. The workload is backup-heavy and does not measure production throughput.
- Across 1,174 sustained runner samples the lowest available memory was 1,785 MiB, peak actor memory 436 MiB and no actor reported a memory kill. The independent 3,919-sample monitor measured a minimum of 1,783 MiB, about 759 MiB above the abort floor, coinciding with peak balloon inflation. The thresholds were unchanged. Do not assume this margin is guaranteed on later runs.
- The simultaneous fault stage preserved acknowledged writes and the slowest survival probe took 31.83 ms. Loaded recovery completed 12 requests with backups. After verified stops all six benchmark databases and all six backup copies passed SQLite integrity checks and contained the expected acknowledged row. All log bounds passed, zero stop failures, no containers running, no protected daemon restarts. Gateway HTTP 403, six original stores unchanged, no business bindings, both VMs RUNNING. This fixture retained 781 MiB for review.
- Profile regeneration passed against the original Operator image, runtime policy and source manifest. The measured profile keeps admission disabled. Six is a demonstrated synthetic cohort, not approval for six live placements. Review retained quota commitments and require fresh measurements with the serving stack before admission.

| Artifact | SHA-256 |
| --- | --- |
| Actor image | `dba5ee847289d728f781e231ed60fad941dd5c82b9592c4289e84765efd1e929` |
| progress.json | `5b38d2d77d8edccf776e53caa31e78eb88d30dbf1f56c3d899ca0548ce50d951` |
| candidate-profile.json | `829a8211ae3d3b94cfe4309ec2a6c96d5706fb9e3e6217d88243750e83a4676f` |

## Retained capacity and isolated canary · December 16, 2026

**Retained commitments reconciled. Serving capacity remains unverified.** Both VMs were RUNNING. Pilot 0 stayed unchanged. No application deployment, smoke run, admission, DNS change or live email.

At 00:18 UTC December 17 the four trials retained 24 stopped containers with restart disabled, including the aborted run. The recorded limits, ownership, directory project IDs and inheritance matched all 72 projects (2000001–2000072, next 2000073). No overlap or orphan was found. Keep all four trials charged until explicitly released.

| Trial suffix | Bytes used | Inodes used |
| --- | ---: | ---: |
| d3b943e0 | 803561472 | 200 |
| b4b65ba0 (aborted) | 803213312 | 158 |
| c17a6766 | 803684352 | 194 |
| 45465ec0 | 803221504 | 158 |
| Total used | 3213680640 | 710 |
| Committed | 11274289152 | 393216 |
| Unused commitments | 8060608512 | 392506 |

The data volume had 46575349760 bytes and 3275991 inodes free before subtracting unused commitments. Six simulated placements at 250 millicores, 768 MiB RAM, 64 PIDs, 448 MiB storage and 16384 inodes each fit the snapshot. A seventh exceeded CPU after the 500 millicore shared reserve. Shared memory already used 824 MiB of 1536 MiB, leaving 712 MiB for additional services within that allowance. The six original stores matched their hashes and the gateway denied access with HTTP 403. Focused capacity measurement, host capacity, private storage and service runtime tests passed (77).

### Candidate prerequisites

- Created project `epm-h07-auth-59461116` and enabled the Identity Toolkit API. Existing billing linked and Identity Platform initialized on December 17 UTC. Google sign-in still needs separate branding, test account and Web OAuth client with origin `https://login.h07.epmdemo.xyz` and redirect `https://login.h07.epmdemo.xyz/__/auth/handler`.
- In the compute project, created service account `epm-h07-candidate` with no user keys or project-wide grants. It remains unattached. Key ring `epm-h07-candidate` in us-west1 holds `operator-workspace-kek` and `admin-control-kek` with 90-day rotation and key-level encryption/decryption grants. Secret `epm-h07-candidate-r2` grants the account read access and has no versions. Supply a private WNAM bucket `epm-h07-candidate-recovery` and bucket-only Object Read & Write credentials using the [R2 JSON format](../../operations/host-provisioning-and-packaging.md#22-provision-cloudflare-r2-bucket--gcp-secret-manager).
- HTTPS handshakes failed before HTTP for login, admin and canary under `h07.epmdemo.xyz`. Obtain edge TLS coverage and verify dedicated routing to the deny-only candidate tunnel before activation. Keep Pilot 0 credentials, origins and launch scripts separate.
- Verify candidate identity, off-host recovery and an authenticated smoke fixture before serving rollout. Run SMOKE-01 through SMOKE-05 immediately after deployment. Recheck shared reserves with all services running, repeat sustained load and recovery, and retain admission holds pending evidence review.

### Canary access handoff · December 17 UTC

Before initialization, the read-only recheck confirmed both VMs running, four candidate tunnel connections, three TLS handshake failures before HTTP, zero R2 secret versions and HTTP 404 `CONFIGURATION_NOT_FOUND` from the candidate Identity Platform configuration API with explicit candidate quota project. No deployment, sign-in, delivery, DNS or Pilot 0 change. Do not use the tunnel certificate for R2.

1. In the Cloudflare zone `epmdemo.xyz`, verify edge certificate coverage for the three exact names above. If absent, review [advanced certificate](https://developers.cloudflare.com/ssl/edge-certificates/advanced-certificate-manager/manage-certificates/) cost and existing certificate coverage before ordering. Add only unused proxied CNAMEs `login.h07`, `admin.h07`, `canary.h07` targeting `4729032d-4f2c-49a9-90a1-29e5201fe27e.cfargotunnel.com`. Stop on a conflicting record. Require valid TLS and candidate HTTP 403 for all three.
2. [Identity Platform initialization](https://docs.cloud.google.com/identity-platform/docs/reference/rest/v2/projects.identityPlatform/initializeAuth) completed after approval. Verified the billing binding and read back `projects/775174471492/config` with email, anonymous and phone sign-in disabled. Both VMs remained RUNNING. No email sent. Configure External / Testing, approved synthetic test users and the Web client above. Store its downloaded JSON privately. Verify Google configuration before enabling any route.
3. Create the private recovery bucket above and [scope an R2 token](https://developers.cloudflare.com/r2/api/tokens/) to that bucket alone. Store the four-field JSON privately. Validate the endpoint and scope before adding the first secret version. Require candidate-only write, read, integrity and cleanup checks before relying on recovery.
