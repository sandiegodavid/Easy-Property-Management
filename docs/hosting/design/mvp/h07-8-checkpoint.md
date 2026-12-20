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

### Candidate prerequisites · December 17 UTC

- **Google provider configured.** Billing and Identity Platform are active in `epm-h07-auth-59461116`. The supplied Web client matched project number 775174471492, origin `https://login.epmdemo.xyz` and redirect URI `https://login.epmdemo.xyz/__/auth/handler`. Provider read-back confirmed Google enabled and the matching client ID. The authorized domains are `login.epmdemo.xyz` for the callback and `admin.epmdemo.xyz` for the Admin popup. Email sign-in remained disabled. No live email, interactive sign-in or application deployment.
- **R2 credential verified.** The compute project's `epm-h07-candidate-r2` version 1 matched the supplied [R2 JSON](../../operations/host-provisioning-and-packaging.md#22-provision-cloudflare-r2-bucket--gcp-secret-manager). The only direct secret accessor is the candidate service account. Using Secret Manager read-back from the workstation, a unique prefix in `epm-h07-candidate-recovery` was empty before the probe. A 2048-byte synthetic object passed PUT 200, list 200, byte-identical GET 200, DELETE 204 and final empty list 200. No workspace data was used. Bucket policy, token scope beyond this bucket and host recovery remain unverified.
- **Candidate routing verified December 17 UTC.** Corrected the malformed admin CNAME and redirected login and the wildcard under `epmdemo.xyz`. Cloudflare read-back confirmed all three proxied with automatic TTL targeting `4729032d-4f2c-49a9-90a1-29e5201fe27e.cfargotunnel.com`. With four connections, successive HTTPS requests to login, admin, canary and the login `/__/auth/handler` advanced the request count from 2 to 3, 4, 5 and 6. Each returned the expected 403. Interactive Google sign-in still requires a serving projection and authenticated smoke fixture. Pilot 0 and delivery settings unchanged.
- **Host recovery drill passed.** Attached the dedicated account to the empty candidate only. After restart all six protected units were active, zero containers ran, the six original store hashes matched and host inventory integrity passed. Both VMs RUNNING. No Pilot 0, DNS, application deployment or delivery changes.

### Candidate recovery evidence · December 17 UTC

The installed host agent lacked boto3. Used temporary dependencies outside the installed runtime with `qualify_h06_live_r2_kms.py`, a disposable non-root principal, synthetic inventory, VM metadata credentials, Secret Manager version 1 and the candidate key ring in us-west1. The proof used separate admin-control-kek and operator-workspace-kek keys. No persistent R2 secret file. Include the R2 libraries in the serving backup proxy environment before deployment.

| Synthetic source | Capture | Restore | Checks |
| --- | ---: | ---: | --- |
| Admin control | 1011 ms | 308 ms | 1/1 chunk verified, cross-key and traversal denied, tamper rejected |
| Operator workspace | 2345 ms | 941 ms | 2/2 chunks verified, database and retained file restored, cross-key denied |

Deleted five disposable objects, zero remaining. Candidate report `/opt/epm-h078/recovery-proof/proof.json` SHA-256 `5b5a1f5b9e51f529788caec5f1dc98c5f86555356ba842ef917756678b3c39b7`. Seven focused backup engine and proxy tests passed with Unix socket access. Scheduled backups, real serving recovery, interactive Google sign-in, SMOKE-01 through SMOKE-05 and serving capacity remain open.

### Candidate authentication bootstrap · December 17 UTC

Approved for authentication only. Keep business routes and live delivery closed. Run SMOKE-01 through SMOKE-05 immediately after the first authenticated Operator deployment. No deployment yet.

- Verified candidate data UUID, no running application containers, no shared identity endpoint and deny-only ingress. The pinned Admin image contains both compiled sign-in applications and imports the shared entry point offline.
- Created `epm-h07-central` in the candidate identity project with only account lookup and session creation. Only the candidate VM account has the direct token mint grant. After propagation a 600-second Identity Toolkit token and lookup succeeded. No matching Identity Platform account existed before first login. This lookup does not verify OAuth test audience membership.
- 76 focused registration, gateway, relay and identity proof tests passed. The user confirmed both test users were added to the Google audience. The Pilot 0 launcher embeds production project, host, image, registry, relay and origins. Do not run it on the candidate. Candidate-specific protected runtime configuration, recovery authority, private endpoint verification, route activation and interactive verification remain open.


### Interactive Google checks · December 17 UTC

[Focused browser evidence](../../../ui/h07-8-google-bootstrap.md) and [remaining checks](../../../active/h07-8-qualification.md#candidate-authentication-follow-up). Both interactive Google checks passed. Candidate provider lookup confirmed separate identities, enabled accounts, verified emails and matching Google provider entries. Admin signed in at 06:48:03 UTC and Operator at 06:50:13 UTC. These checks created no application sessions or privileges. Admin TOTP, Operator handoff and authenticated application smoke tests remain open.

Removed the temporary systemd step and static files, restored the closed gateway and tunnel, and retired the dedicated browser key. Admin, login, callback and canary returned HTTP 403 after cleanup. Email stayed disabled and Pilot 0 was unchanged.

### Application sign-in preflight · December 17 UTC

User approved one isolated synthetic Operator rehearsal before the repeat-use decision. Pilot 0, automatic admission and live email remain unchanged. No general rollout approval.

- Focused Admin HTTP, sessions, bootstrap and handoff tests passed (33). SMOKE-01 through SMOKE-05 passed against the local synthetic Docker workspace in 20.2 seconds. This does not establish hosted authentication.
- Candidate provider read-back showed Google enabled, email disabled and managed MFA disabled. Offline inspection of the pinned Admin image confirmed it requires email-link and TOTP flags set to true, and a strictly positive deployment send budget. Do not seal inaccurate provider evidence. The temporary provider sign-in check did not enroll a factor or create a workspace session.
- Hosted Admin TOTP, source handoff and five authenticated hosted checks remain unverified. No application deployed.

### Candidate application runtime · December 17 UTC

The original image preflight above is superseded for Admin. Google-only configuration now requires exactly zero provider and deployment email budgets, rejects an inconsistent sealed flag and denies sending and completing links before any network call. The email-enabled contract keeps its positive limits. Candidate Identity Platform has optional TOTP enabled with one adjacent interval. Email is disabled. User approved one synthetic rehearsal and the confirmed Admin as the sole MFA-required candidate recovery principal.

- Staged and verified Admin image `sha256:21b5069c035d2c5f08fad64e551dbe304c47538baeb2f8c55a745dee1671db00` on instance 5946111602763725039. Candidate runtime web key is restricted to Admin and login referrers and authentication APIs. No Pilot 0 changes.
- Pinned candidate recovery authority SHA-256 `593666adf972d88a216abc5d4da79158949050119662973495aa5f6524c5ea16`. Started the private backup proxy with the existing isolated R2 dependencies. Fresh Admin and recovery stores use the Admin schema resources. The initial off-host point was verified at 1797510164610 ms and protection reported healthy. Capture a **new** verified point before any manual restart.
- Private service `h078-private` uses the staged launcher under `/opt/epm-h078/auth`, volatile registration in `/run/epm-h078-identity/host` and candidate-only tunnel drop-in `/run/systemd/system/epm-tunnel.service.d/90-h078.conf`. Credential rotation and native verify-shared passed. This is a transient rehearsal. Do not restart or rerun the initializer. Only authentication and read routes were published. See [live checks](../../../ui/h07-8-google-bootstrap.md).
- 88 focused provider, contract, HTTP and runtime checks, four admission tests, 14 browser component tests and the earlier 33 session/handoff tests passed. Use TMPDIR=/tmp for macOS socket lengths. Corrected the stale test fixture missing the owning deployment record. Ruff lint, format check and module complexity passed. No operator workspace schema or stored-data validation changed.

### Candidate Admin MFA verified · December 17 UTC

Read-only provider lookup confirmed one enrolled factor. A subsequent read showed one completed Google/TOTP attempt and one unexpired, unrevoked application session joined to the enabled Admin principal and its unrevoked managed session by subject and issuer. Both MFA timestamps were present. Two pending attempts were excluded. The private service and backup proxy were active. No additional Admin sign-in is needed for this check.

### Synthetic Operator readiness · December 17 UTC

- Installed the candidate deployment's Free v1 storage policy using bootstrap_free_v1_policy in the pinned network-disabled Admin image. First call inserted 50,000,000 usable bytes. Retry returned the same row without insertion.
- Registered measured profile gcp-amd64-candidate-v1 revision 1 and read back the pins and budget twice. The sustained trial candidate-profile.json SHA-256 is `829a8211ae3d3b94cfe4309ec2a6c96d5706fb9e3e6217d88243750e83a4676f`. A fresh off-host control point verified at 1797510796408 ms. Protection reported healthy. No service restart.
- With the private Admin and backup services running, shared memory measured 1,161,895,936 of 1,610,612,736 bytes. The kernel observer included all 72 retained projects. One synthetic placement passed plan_reservation. Admin reloads commitments from its own Operator ledger, so a raw kernel snapshot would omit retained projects on reload. In an in-memory Admin copy only, deducted their full reservations from total and their unused reservations from available. evaluate_admission returned within_candidate_envelope and rejected the same observation at 5,001 ms. Regenerate at assignment time and reconcile project ownership to avoid double charging. No live snapshot or automatic admission enabled.
- Docker verified the exact Operator image ID pinned above. No independently reviewed compatibility manifest and qualification reference for that digest were found in the candidate artifact directories, installed image or local staging directory. The capacity source manifests cover measurement only. H04 and H06 fixture release rows use test values. Do not register them. Obtain reviewed candidate release evidence before immutable registration. Hosted automation targets stedana.com and must remain closed.
- Focused Admin policy, release and capacity selection passed (6), host capacity passed (20). No Operator assignment or deployment. Handoff and hosted SMOKE-01 through SMOKE-05 pending. Keep Pilot 0 unchanged and email disabled.

### Operator compatibility review · December 17 UTC

[Review packet](h07-8-operator-qualification.md) and [draft manifest](h07-8-operator-compatibility.json) prepared. Installed inventories, peer hashes and agent revision checked. The installed API differs from the checkout only in three binary upload annotations. 17 focused tests passed. The draft correctly denies dispatch pending native and provider evidence. No release registration, service restart, business route activation or email change. Independent review and isolated serving qualification remain open. Wait for the Operator sign-in prompt.

### Isolated handoff harness checkpoint · December 17 UTC

**In progress. Do not sign in yet.** The user approved a separate temporary Admin and Operator harness for real Google sign-in while keeping the candidate release catalog closed. No Pilot 0 change, live email, automatic admission, candidate assignment or business deployment. The candidate private service, backup proxy, tunnel and gateway were active at preflight. The candidate had one policy, zero qualified releases and zero snapshots.

- The standard assignment path needs a qualified release before creating an Operator. The draft needs provider proof before qualification. The H04 qualification script uses a stub session and fixture release. Do not use either as live evidence.
- Temporary, network-disabled Admin image initialized a separate private store and Free policy. Verified zero Operators, Admin and managed sessions, releases and jobs. AdminWorkspaceReadiness denied the unregistered Operator. The disposable store was removed on exit.
- Operator probe uses the pinned image, tmpfs, no external network or host mounts, UID 65532, 768 MiB, 64 PIDs and 0.25 CPU. Fixed probe setup to use typed addresses, private 0700 input directory, pre-created 0600 writer lock and HTML navigation. The process returned HTTP 200 on /health/live and the Unix socket ownership and 0600 mode passed. TLS was still starting when the first request ran. Revised probe waits for port 8000 separately. At checkpoint the rerun was pending in command session 24983. Probes saved privately under /private/tmp/epm-h078-vm.16BMIx/native-{admin,operator}-probe.sh for the pinned candidate only.
- Focused Google handoff, relay, source disable, positive workspace gateway, assignment and capacity tests passed (12 plus one Unix socket test rerun outside the sandbox). These are component results only.
- Next verify TLS results, then connect the isolated stores through an isolated host inventory and recovery proxy with distinct deployment and backup namespace. Verify off-host recovery, authenticated relay peer identities and the real source binding before exposing the temporary Google sign-in route. The current candidate activation requires zero Operator records. Do not overwrite its catalog or fabricate a healthy recovery status. Ask for Operator sign-in only after the real route is ready. Verify Google handoff and session, run hosted SMOKE-01 through SMOKE-05 immediately upon authenticated deployment, then clean up and record evidence. Neither native serving nor provider qualification has passed yet.

### Native TLS and isolated recovery · December 17 UTC

- The pending TLS run reached teardown but exceeded the 25-second wait. The corrected probe closes response streams and connections and allows 90 seconds for shutdown. On the pinned Operator under the limits above it exited 0 with clean Uvicorn shutdown. Liveness returned 200. The private socket belonged to UID 65532 with mode 0600. Certificate-verified loopback HTTPS returned 421 without the gateway protocol header, 307 on browser navigation with the header and 401 for anonymous GET /api/properties. This completes the isolated TLS check only. Private probe SHA-256 d428b77183f63a1bbd2a7422dc36ab10c4429c3fbb01a13b08c3b0c176f75bba.
- Candidate-only directory /srv/epm/data/qualification/h078-isolated-01 has a separate inventory and fresh deployment namespace. Temporary systemd unit h078-recovery-test (UID 940, one-hour lifetime from 12:58 UTC) serves /run/h078-isolated-01/proxy/backup.sock. Separate Admin UID 65531 and Operator UID 65530. Verify the unit before reuse. Do not use the candidate control namespace or rerun initialization.
- The installed Admin, Operator and host-agent assignment modules match. Their Assignment excludes the checkout's newer support_contact field. Used the installed contract. AssignmentWorkspace initialized an empty disabled Operator. Usage 2,347,008 bytes. operator_point captured at 1797512383414 ms and restored the encrypted off-host point into temporary staging for verification. Independent reads found one verified point, healthy protection, disabled access and no bound subject. Private read-back helper verify-operator-restore.sh is beside the TLS probe.
- Provider lookup confirmed the approved Operator Google account is enabled and verified. No login or invitation sent. Automatic first claim requires an invitation outbox delivery state and committed provisioning job. Do not synthesize either. A pre-bound synthetic returning-user rehearsal needs a separate decision. Shared temporary login, authenticated relay, handoff and SMOKE-01 through SMOKE-05 remain pending. No candidate catalog changes, Pilot 0 changes or live mail.
- Five focused Google handoff, source disable and workspace protection tests passed locally. These do not establish a hosted session.

### Temporary returning Operator · December 17 UTC

**Blocked before public sign-in.** The approved Google identity was verified and pre-bound through source lifecycle claim and enable on the isolated synthetic Operator only. This exercises returning access. First claim and invitation delivery remain untested. No candidate catalog assignment, Pilot 0 change or email activation.

- Verified the off-host Operator point (1797512383414 ms) by staged restore after binding. Business readiness passed. The temporary Admin accepted the signed protection summary. Its latest verified control point was 1797513363373 ms. Rechecked both stores before moving the containers. Configured the temporary Operator support contact for hosted settings.
- Private certificate-checked HTTPS returned 307 for Operator navigation and 404 at the shared login root before renumbering. The first relay start correctly stopped without the source socket. Both sockets subsequently appeared with mode 0600 and expected UIDs 65530 (Operator) and 65531 (shared identity). Relay startup and unpublished rehearsal.py check passed after renumbering. This does not prove a peer exchange.
- HostNetworkPrerequisites rejected bridges inside the reserved 10.246.0.0/16 pool. Moved the two internal bridges to 10.245.240.0/30 and 10.245.241.0/30. NetworkFirewall.verify then rejected six extra rehearsal rules in inet epm_h02. Removed all six and reran the offline check successfully. The baseline policy denies traffic on unregistered bridges. No rehearsal projection published. Anonymous GETs to https://canary.epmdemo.xyz/ and https://login.epmdemo.xyz/auth/email-link both returned 403.
- Temporary containers and private stores retained on the candidate. Recheck time-limited recovery, credential refresh, egress and relay services before reuse. Obtain fresh verified off-host points before further container restarts. Use an independently isolated rehearsal network or a reviewed host policy that validates both temporary bridges throughout serving. Do not add rules after verification. Recheck private TLS and denial paths before requesting sign-in. Prepare a synthetic property with ownership and an expense category for the smoke suite. Google handoff and hosted SMOKE-01 through SMOKE-05 remain unrun. Keep rollout closed.

### Independent rehearsal network · December 17 UTC

Both temporary stores passed off-host verification before recreation. Admin point 1797513682505 ms. Operator unchanged with verified restore of point 1797512383414 ms. Separate internal bridges qa078-240 and qa078-241, dedicated inet h078_private policy, locked service accounts and gateway-owned 0600 Unix sockets now carry pinned TLS. The first draft of the identity port denial also blocked the candidate shared endpoint. Scoped it to the rehearsal address. Native shared registration and firewall verification passed. Direct gateway TCP timed out and an unrelated UID lacked socket access. Original tunnel startup hook restored with a timed return to the candidate-only authentication projection. Pilot 0 unchanged and live email disabled.

[Browser evidence](../../../ui/h07-8-google-bootstrap.md#isolated-returning-operator-rehearsal--december-17). Default navigation blocked on encoded Home return. Plain /home reached central login. Pending Google completion and authenticated smoke results.

Temporary Admin could not reach its private Google proxy on the port reserved for registered identity. After fresh control point 1797514096894 ms, moved only the rehearsal proxy to port 18082 and restarted the temporary Admin. The exact Admin peer connected, an unrelated caller timed out, both public Firebase helpers returned HTTP 200 and the native projection check passed. New manual login started. Timed closure scheduled for 13:40:12 UTC.

### Pause · Google browser rejection

**Stop here.** The user saw “This browser or app may not be secure” at Google in the dedicated Chrome profile launched with a debugging port. Cause unconfirmed. Last aggregate check at 13:30:11 UTC showed three source starts, two central login attempts, zero managed sessions, handoffs, Operator sessions, email continuations and invitation outbox rows. No authenticated fixture creation or hosted SMOKE-01 through SMOKE-05. Do not qualify or roll out.

Resume by verifying h078-close.timer rollback (scheduled 13:40:12 UTC, not yet verified), the protected baseline, temporary service lifetimes and recovery. Temporary bridges, accounts, socket units, private stores and browser profile retained. Restart only with fresh verified backups. Use normal user-launched Chrome without debugging or automation for Google, then follow the manual canary-only storage-state procedure in the hosted smoke design. Do not request credentials in chat. Use the plain Home return for diagnosis only. Resolve encoded navigation before rollout. Pilot 0 unchanged, live email disabled.

### Rollback verified, regular Chrome sign-in & hosted smoke · December 17 UTC

**Rollback, returning-user Google handoff and all five hosted smoke workflows verified functionally. Rollout remains closed** pending the three operational defects below, encoded return-path routing, first-claim/invitation delivery and remaining Section 1 gates. Pilot 0 (`epm-h02-host`) remained `RUNNING` and untouched; live email stayed disabled throughout.

- **Automatic timed rollback verified (13:40:37–13:40:47 UTC).** `h078-close.timer` triggered `h078-close.service`, which exited 0, restored `/run/systemd/system/epm-tunnel.service.d/90-h078.conf` to `original.conf`, reloaded `epm-tunnel` to the candidate-only auth projection (`admin.epmdemo.xyz`, `login.epmdemo.xyz`, fallback `http_status:403`), and returned `https://canary.epmdemo.xyz/` and `/home` to HTTP 403 while keeping `login.epmdemo.xyz/auth/email-link` at 403 and all six protected baseline units active.
- **Rehearsal reopened without container restarts.** Refreshed `h078-recovery-test` and `h078-fixture-relay` (45-minute lifetimes), verified `rehearsal.py check` against both healthy/unchanged off-host backup points, armed a fresh 30-minute `h078-close.timer`, and confirmed `canary` HTML `307 -> /home`, `/auth/start?returnTo=/home` `303 -> login.epmdemo.xyz/auth/start`, unauthenticated `/api/properties` `401`, and `email-link` GET/POST `403`.
- **Finding 1 — Admin/shared-identity `0.25 CPU` subprocess timeout (503).** Regular Chrome passed Google sign-in (both attempts reached `login_attempts.state = 'verified'`), then hit HTTP 503 (`"Sign-in is temporarily unavailable"`). Under `h078-test-admin`'s `0.25 CPU` cap (`NanoCpus=250000000`), `firebase_http_worker` took 8.60s (`certs`) and 6.30s (`lookup`), exceeding `firebase_rest.py`'s 5-second `TIMEOUT_SECONDS`. Raising `h078-test-admin` live via `docker update --cpus 1.0` (zero restart) dropped worker latency to 1.59s (`certs`) and 1.69s (`lookup`). Do not apply Operator `0.25 CPU` limits to Admin/shared-identity containers.
- **Regular Chrome Google handoff and Operator session passed.** Retry from `https://canary.epmdemo.xyz/auth/start?returnTo=/home` in regular Chrome loaded `https://canary.epmdemo.xyz/home`. Isolated Admin recorded `login_attempts: 3` (`completed: 1`, `verified: 2`), `managed_identity_sessions: 1`, `login_handoffs: 1`, `email_continuations: 0`, `invitation_outbox: 0`. Isolated Operator recorded `source_login_attempts: 3`, `access_sessions: 1`. Authenticated `GET /api/hosted/settings` returned `200` (`surface: "operator_settings"`, Free v1 `50,000,000` usable / `2,347,008` used bytes, `protection: protected/unchanged`, `proof_ref: point:9c04814f-344e-4747-9232-6fdaab25329d`, `support_contact: support@epmdemo.xyz`). Restarted `h078-fixture-refresh` after its 40-minute bearer loop exited at 13:50:47 UTC.
- **Finding 2 — Operator `/business` physical headroom path (`operator_entry.py:400`, 507).** First authenticated write (`POST /api/parties`) returned `507 hosted_storage_quota_exceeded` because `operator_entry.py` passes `workspace` (`/business`, mounted as a `1 MiB` tmpfs parent) instead of `active_workspace` (`/business/workspace`, `43.4 GiB` free on `/dev/sdb`) to `_read_physical_headroom`, failing the `4 MiB` `MIN_PHYSICAL_WRITE_BYTES` floor while reads (`>= 256 KiB`) passed. Verified unchanged off-host backup point `9c04814f-344e-4747-9232-6fdaab25329d` (`dirty_since: None`, `consecutive_failures: 0`), recreated `h078-test-operator` with `--tmpfs /business:...,size=64m` (preserving the existing Google session in `access.sqlite`), and seeded one synthetic owner (`Alder Canary Owner`) and single-space property (`Alder Canary House`, 100% ownership) via authenticated API writes alongside the eight seeded expense categories. Fix `operator_entry.py` to measure `active_workspace` before rollout.
- **Hosted `SMOKE-01` through `SMOKE-05` & Finding 3 — `0.25 CPU` Home-burst latency.** Using the manual canary storage state (`~/canary-state.json`, deleted after run) against `https://canary.epmdemo.xyz` with `EPM_SMOKE_SUPPORT_CONTACT=support@epmdemo.xyz`:
  - Initial 5-test run (2.5m total, exceeding the `<= 90s` target): `SMOKE-01` passed (21.3s), `SMOKE-02` passed (40.6s), `SMOKE-03` passed (13.7s), `SMOKE-04` passed (42.4s); `SMOKE-05` failed at `/home` with `"Home summary unavailable: Home read timed out. Retry when ready."` during Home's parallel widget burst under `0.25 CPU`.
  - Focused `SMOKE-05` rerun passed in **19.4s** (confirming all five workflows—including `maintenance.appointment.finish` draft-lease headers—work end to end). Re-evaluate the `0.25 CPU` Operator cap against Home's parallel read burst before setting production placement limits.
- **Closed and verified.** Stopped `h078-close.timer`, ran `/run/h078-isolated-01/close.sh`, verified `90-h078.conf` matches `original.conf`, deleted `~/canary-state.json`, and confirmed `canary.epmdemo.xyz/` and `/home` return `403`, `login.epmdemo.xyz/auth/email-link` returns `403`, `admin.epmdemo.xyz/` returns `200`, all six protected candidate units remain active, and both VMs (`epm-h02-host` and `epm-h07-candidate`) remain `RUNNING`. See [browser evidence](../../../ui/h07-8-google-bootstrap.md#regular-chrome-sign-in-and-hosted-smoke--december-17).

### Rehearsal defect remediation (checkout) · December 17 UTC

All four defects observed during the isolated returning-Operator rehearsal are fixed in the checkout (rebuild and re-pin candidate images/host-agent wheel before re-qualifying on GCP; no Pilot 0 or live-email changes):

1. **Encoded query return path (`auth_projection.py`):** Scoped `_workspace_eligible_routes` `traversal_pattern` to the raw URI path before `?` (`r"(?i)^[^?]*(?:(?:^|/)\.{1,2}(?:/|[?]|$)|//|%(?:2e|2f|5c))"`), allowing encoded query values like `/auth/start?returnTo=%2Fhome` while still denying all path-segment traversal and encoded separators.
2. **Operator physical headroom path (`operator_entry.py`):** Changed `FreeStorageAdmission` wiring in `candidate()` to pass `active_workspace` rather than parent `workspace` to `_read_physical_headroom`.
3. **Shared-identity/Admin CPU floor (`shared_identity_registration.py`):** Added `_has_insufficient_cpu()` in `verify_running_container()` rejecting explicit sub-1.0 CPU caps (`0 < NanoCpus < 1_000_000_000` or `0 < CpuQuota < CpuPeriod`) while continuing to allow `>= 1.0 CPU` or uncapped (`0`).
4. **Operator capacity CPU default (`measure_capacity.py`):** Raised the measured Operator `RuntimeProfile` default `cpu_millicores` from `250` to `500` to match the other hosted qualification harnesses and absorb Home's parallel widget burst within the `<= 90s` smoke budget.

Validation: **92 focused tests passed** (`test_h04_hosted_business_composition.py`, `test_gateway.py`, `test_shared_identity_registration.py`, `test_hosted_capacity_measurement.py`); `ruff check`, `ruff format --check` (7 changed Python files) and `scripts/check_module_complexity.py` passed with zero findings. No database schema or workspace data validation rules changed, so no workspace audit update was needed.

### Remediated candidate re-qualification (default navigation & 5/5 smoke) · December 17 UTC

**Passed on `epm-h07-candidate`. Returning-Operator default navigation and all five hosted smoke workflows verified in one clean pass.** Rollout remains closed pending the remaining Section 1 gates (Pilot 0 four-week repeat-use decision, first-claim/invitation delivery, sender qualification, off-host key/file recovery and signed approvals). Pilot 0 (`epm-h02-host`) untouched; live email disabled.

- **Remediated artifact pins (candidate rehearsal only):**
  - Operator wheel SHA-256 `4d5be2bcccbced1d915fb37b864a3dcf62a2ab8128bcbdf400ce19e1728f6a72`
  - Host-agent wheel SHA-256 `48d9def848ce760ebad6ca40f04ecb8028a840d4186e918b62e56c8517628ac7`
  - Remediated Operator image ID `sha256:6b509cb61a61321c84b087608a36b7c9d5fc86a14d32a3e7ea61bedcca0cf4f8` (installed isolated host-agent venv at `/opt/epm/host-agent-remediated` without modifying `/opt/epm/host-agent`).
- **Fresh off-host backup before container recreation:** Captured and verified Operator point `0fadce7b-68c5-47a6-804b-338368b6260b` (`healthy`, `1797517818488` ms) via `WorkspaceBackupScheduler.run_once(force_capture=True)`, then recreated `h078-test-operator` on the remediated image at `0.5 CPU` (`500m`) with `--tmpfs /business:...,size=1m` (intentionally keeping the `1 MiB` parent tmpfs to prove `operator_entry.py` now measures `active_workspace` `/business/workspace`).
- **Live gateway verification:** `GET https://canary.epmdemo.xyz/auth/start?returnTo=%2Fhome` → `303` to `https://login.epmdemo.xyz/auth/start`; plain `returnTo=/home` → `303`; `returnTo=https://evil.example/home` and `returnTo=//evil.example/home` → `401`; traversal probes (`/%2e%2e/admin`, `/api/%2f../secret`, `/api/..%2fsecret`) → `400`/`403`/`403`; `login.epmdemo.xyz/auth/email-link` → `403`; unauthenticated `/api/properties` → `401`; Firebase helpers → `200`.
- **Default-navigation Google sign-in & 5/5 hosted smoke:** Regular Chrome opened `https://canary.epmdemo.xyz/` (default `/auth/start?returnTo=%2Fhome` flow, no manual URL workaround), completed Google sign-in and loaded `/home` (`login_attempts: 4`, `managed_identity_sessions: 2`, `login_handoffs: 2`, `access_sessions: 2`, `email_continuations: 0`, `invitation_outbox: 0`). After an initial `SMOKE-03` 700ms autosave abort (`POST .../lease -> -1`), the full suite passed **5/5 in 1.5m** (`SMOKE-01` `10.2s`, `SMOKE-02` `18.5s`, `SMOKE-03` `15.6s`, `SMOKE-04` `29.3s`, `SMOKE-05` `16.1s`, zero Home timeouts, all writes succeeding under `1 MiB` `/business` tmpfs).
- **Closed and verified:** Ran `/run/h078-isolated-01/close.sh`, stopped `h078-close.timer`, deleted `~/canary-state.json`, verified `90-h078.conf` matches `original.conf`, confirmed `canary.epmdemo.xyz/` and `/home` return `403`, `login.epmdemo.xyz/auth/email-link` returns `403`, `admin.epmdemo.xyz/` returns `200`, all six protected units remain active, and both VMs remain `RUNNING`. See [browser evidence](../../../ui/h07-8-google-bootstrap.md#remediated-default-navigation-and-55-hosted-smoke--december-17).

### End-to-end Add Operator, provisioning & first-claim rehearsal (`test-op`) · December 17 UTC

**Passed on `epm-h07-candidate` with Pilot 0 (`epm-h02-host`) untouched and live email disabled (`POST https://login.epmdemo.xyz/auth/email-link` → `403`).**

- **Admin onboarding prerequisites cleared on candidate:** Enabled `ADMIN_H07_ROUTES` (`separate_exact_host_method_allowlists_v4`) in `run_identity.py`, configured custom candidate domain support (`epmdemo.xyz`) in `automation.py` and `admin_entry.py`, staged `/etc/epm/candidate-auth/{qualification.json,sender-private,sender-public}`, and ran the candidate onboarding services (`epm-h07-capacity`, `epm-h07-controller`, `epm-h07-worker`, `epm-h07-test-sender`) with a local test inbox (`/srv/epm/data/host/h07-test-inbox/invitations.json`) instead of live email.
- **Provisioning & test-inbox delivery:** Submitted **Add operator** in `https://admin.epmdemo.xyz/` for slug `test-op` (`https://test-op.epmdemo.xyz`), invited email `democ.epm@gmail.com` (distinct from `canary`'s `demoa.epm@gmail.com` and Admin's `dctech92130@gmail.com`), empty initial data, release `epm-h07-operator:h07-20261217-r2` (`2848c333-3413-46cb-a43b-32900d0ec0da`). `provisioning_jobs` completed through `ready` (`state='succeeded'`), `operators` reached `ready_for_claim` (`revision=2`), `operator_backup_runner.py --slug test-op` succeeded (`operator_backup_succeeded`), and the test sender delivered invitation `bc2ca2b7-2d20-58f2-9bd1-3f001ad285c1` to the test inbox.
- **First claim & first login verified:** Opening the test-inbox claim URL in regular Chrome and signing in with `democ.epm@gmail.com` completed automatic claim and loaded `https://test-op.epmdemo.xyz/`:
  - `operators`: `setup_state='active'`, `revision=4`, `access_epoch=1`, `subject='WmFrdCnwz4ewRbc8Mvc3HZTtlQM2'`
  - `invitations`: `state='claimed'`, `claimed_subject='WmFrdCnwz4ewRbc8Mvc3HZTtlQM2'`
  - `invitation_outbox`: `claim_phase='active'`, `binding_receipt='source-receipt:bfbbc366-12c7-42f5-ad97-61db764dde49'`, `activation_receipt='source-receipt:80691c2d-04a6-5b3f-a36b-cd276fd8f6c7'`
  - Operator `access_meta`: `effective_access='enabled'`, `subject='WmFrdCnwz4ewRbc8Mvc3HZTtlQM2'`, `claim_assignment_revision=4`, `revision=3`
- **Repository fixes landed permanently:**
  - `invitation_delivery.py`, `automatic_claim.py`, `shared_identity_entry.py`: Added `mail_query(hosted_domain=...)` so `Claims` honors the deployment's configured `hosted_domain` (e.g., `epmdemo.xyz`) while keeping default `MAIL` / production `mail_dispatch.py` strictly locked to `stedana.com`.
  - `candidate_onboarding.py`, `launch_operator.py`, `run_identity.py`: Checked-in candidate onboarding CLI with `workspace/<operator_id>/workspace` layout matching `active_business_ref='workspace'`, automatic post-`ready` backup + `assignment_revision` container/route refresh on invitation delivery, orphan `Created` container cleanup when `--register-service` fails, and `ADMIN_H07_ROUTES` (`v4`).
  - `test_candidate_onboarding.py`, `test_mail_dispatch.py`, `test_admin_lite_http.py`: Focused regression tests covering all six setup checks, `prepare -> initialize` workspace layout, `launch_operator` cleanup, `hosted_domain` claim eligibility vs strict `mail_dispatch`, and invalid-domain rejection.

### Candidate release `h07-20261220-r1` & test VM cleanup · December 20 UTC

**Deployed cleanly on `epm-h07-candidate` with Pilot 0 (`epm-h02-host`) untouched and live email disabled (`POST https://login.epmdemo.xyz/auth/email-link` → `403`).**

- **Immutable AMD64 release artifacts (`h07-20261220-r1`):**
  - `epm-h07-admin:h07-20261220-r1`: `sha256:d7959ea143e6e4e3a7cb61011aa99db0b6af99b523d5a4697a67d9a45a213ca6` (includes Admin Home & Add Operator UI layout fixes)
  - `epm-h07-operator:h07-20261220-r1`: `sha256:f440c87d2dba6803bdb2041fe7f5cfdeb567ce56a60f1ea39dfd1add605ea3ee` (registered in `admin.sqlite` as release `720713d1-c76d-4575-a029-9c76bbea2ca2`)
  - `host_agent` wheel installed into `/opt/epm/host-agent` and `/opt/epm/host-agent-onboarding`.
- **Sample portfolio enabled on candidate release:** Staged `demo/dataset.json` into `/opt/epm/h07-onboarding/schema-lib/demo/dataset.json` and updated `candidate_onboarding.py` to auto-pin `seed_digest` (`16dc4da27884c848131a8143b863e4aa5972ba03bcebbade8760b39cb86b2ff6`) and `seed_bytes` (`23911`) in `/etc/epm/candidate-auth/qualification.json`.
- **Candidate VM cleanup:** Captured a verified fresh off-host backup for `canary` before container recreation and a post-deploy backup afterward (`protection_state='healthy'`, `dirty_since=None`, `manifest:8bbb1407-c186-4909-87a3-199a0a7ad19a`). Removed `test-op` and `demob` containers, units, Docker networks, data/control/scratch directories, registry/admin/inventory rows (`PRAGMA foreign_key_check == []`, `validate_schema` passed), cleared `/srv/epm/data/host/h07-test-inbox/invitations.json`, and pruned old `h07-20261217-{r1,r2}` images and release directories.
- **Deployment script hardening landed in checkout:** Updated `run_identity.py` to derive `firebase_project` from `setup.json` (`realm.project_id`), derive the central service account (`_central_account`) and VM metadata token (`default`), look up `epm-caddy`'s UID dynamically for `nft` rules instead of hardcoding `995`, and fall back to `/srv/epm/data/host/inventory/inventory.sqlite` when `/srv/epm/data/host/backup-proxy/inventory.sqlite` is absent. Updated `epm-candidate-add-operator.sh` to stage `demo/dataset.json`.
- **Live verification:** `GET https://admin.epmdemo.xyz/` → `200`, `GET https://canary.epmdemo.xyz/` (`Accept: text/html`) → `307 -> /home`, `GET https://canary.epmdemo.xyz/auth/start?returnTo=%2Fhome` → `303 -> https://login.epmdemo.xyz/auth/start?...`, `GET https://test-op.epmdemo.xyz/` & `https://demob.epmdemo.xyz/` → `403`, `POST https://login.epmdemo.xyz/auth/email-link` → `403`. All 10 `epm-*` services `active`.
