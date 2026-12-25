# H07 · Qualification & Candidate Status

**Status (updated 2026-12-23): H07.1–H07.8 implemented and verified in Local Docker and on `epm-h07-candidate` (`h07-20261220-r2`), and deployed to Pilot 0 (`epm-h02-host`, `stedana.com`, release `h07-20261220-r3`) with all one-time H07 host prerequisites active. Demo C was admitted with a fresh empty workspace using the existing operator and workspace IDs; the previous workspace had no user-entered data. The live `SMOKE-01`–`SMOKE-05` gate was skipped and remains unverified. Live transactional email remains disabled (`403`).**

- **Design & architecture:** [automated-provisioning.md](automated-provisioning.md)
- **Remaining production rollout gates:** [h07-8-qualification.md](../../../active/h07-8-qualification.md)
- **Local Docker & GCP qualification runbooks:** [local-dev-and-qualification.md](../../operations/local-dev-and-qualification.md) · [local-docker-test-stack.md](../../operations/local-docker-test-stack.md)
- **Pilot 0 preflight & rollout gates:** [pilot0-release-rollout.md](../../operations/pilot0-release-rollout.md#h07-read-only-qualification-and-canary)

---

## Isolated GCP replacement {#isolated-gcp-replacement}

`epm-h07-candidate` is an isolated GCE candidate host used for H07 onboarding, capacity, and recovery qualification without affecting Pilot 0 (`epm-h02-host`). Always connect via IAP SSH with OS Login and verify the instance ID and data disk UUID before any host operation.

### Candidate host inventory

| Resource | Value |
| --- | --- |
| **VM & OS** | `epm-h07-candidate` (ID `5946111602763725039`), `e2-standard-2` (2 vCPU / 8 GiB RAM), `us-west1-b`, Ubuntu 24.04 AMD64 |
| **Data disk** | `/srv/epm/data` (`ext4`, `rw,prjquota,nodev,nosuid,noexec`, UUID `acf1e7e8-3cde-4855-aab2-acd5a2ef684e`) |
| **Identity Platform** | Project `epm-h07-auth-59461116` (project number `775174471492`), Google enabled + optional TOTP MFA, email-link disabled (`POST https://login.epmdemo.xyz/auth/email-link` → `403`) |
| **Domain & Tunnel** | `epmdemo.xyz` (`admin.epmdemo.xyz`, `login.epmdemo.xyz`, `<slug>.epmdemo.xyz`), Cloudflare Tunnel `4729032d-4f2c-49a9-90a1-29e5201fe27e` |
| **Off-host Recovery** | Cloud KMS keyring `epm-h07-candidate-recovery` (`us-west1`, `admin-control-kek` & `operator-workspace-kek`) · Cloudflare R2 bucket `epm-h07-candidate-recovery` (GCP Secret `epm-h07-candidate-r2`) |
| **Candidate Onboarding Services** | `epm-h03-identity`, `epm-backup-proxy`, `epm-h07-capacity`, `epm-h07-controller`, `epm-h07-worker`, `epm-h07-test-sender` (local test inbox at `/srv/epm/data/host/h07-test-inbox/invitations.json`) |

### Latest verified candidate release (`h07-20261220-r2`)

| Artifact | Pin |
| --- | --- |
| **Admin image** | `epm-h07-admin:h07-20261220-r2` (`sha256:9c72d52820636ad785d0be382b51f3baadfa2e8f42c5be1edc4d46f872ad7b67`) |
| **Operator image** | `epm-h07-operator:h07-20261220-r2` (`sha256:f440c87d2dba6803bdb2041fe7f5cfdeb567ce56a60f1ea39dfd1add605ea3ee`) |
| **Registered catalog release ID** | `720713d1-c76d-4575-a029-9c76bbea2ca2` |
| **Sample portfolio seed** | `demo/dataset.json` + `demo/seed.py` (auto-pinned `seed_digest` `16dc4da2...` via `candidate_onboarding.py`) |

### Hosted Add Operator workflow (without live transactional email)

Use `application/scripts/epm-hosted-add-operator.sh --target candidate` to add a test operator on `epm-h07-candidate`; `--target pilot0` supports Pilot 0 (`epm-h02-host` / `stedana.com`), with VM/disk-UUID verification, a pre-restart Admin recovery point check, read-only service checks by default, and out-of-band claim URL printing. The 5-stage wizard reminds you to add the Gmail account to Google OAuth Audience, guides submission in Admin (**Empty workspace** or **Sample portfolio**), polls live `admin.sqlite` provisioning state, and prints the one-time claim URL once delivered.

---

## Verified capabilities

### 1. Local Docker qualification (`local-test/`)

- **Option A — Automated end-to-end smoke (`onboarding_smoke.py`):** Passed end to end (`1 passed in 2m19s`) covering Admin review/authorization, two dynamic operators (`oak` and `ash`), local test-inbox handoff, wrong-account switch, cross-workspace cookie/origin denial (`401`/`403`/`404`), container restarts, independent source observations, and isolated local backup/restore.
- **Option B — Interactive Compose provisioning stack:** Verified with `docker compose --profile provisioning`, loopback Admin (`http://localhost:18801`), fixture (`http://localhost:18802`), and dynamic workspaces (`http://<slug>.localhost:18803`). See [local-docker-test-stack.md](../../operations/local-docker-test-stack.md) for step-by-step instructions.

### 2. Hosted candidate end-to-end verification (`epm-h07-candidate`)

- **Authentication & hosted smoke gate:** Verified Admin Google + TOTP MFA sign-in, returning-Operator Google sign-in via default navigation (`returnTo=%2Fhome`), encoded path-traversal denial (`400`/`403`), and all **5/5 hosted smoke checks (`SMOKE-01`–`SMOKE-05`)** in 1.5m at `0.5 CPU` with `1 MiB` `/business` tmpfs.
- **End-to-end Add Operator (`h07-20261220-r2`):**
  - **Sample portfolio** (`demob`, `demoa`) and **Empty workspace** (`democ`) provisioned through all five stages (`Verify reservation` → `Prepare storage` → `Initialize workspace` → `Verify service` → `Verify recovery`), delivered to the test inbox, claimed with Google sign-in, and activated (`setup_state='active'`).
  - **Reissue claim** verified on `democ` (generation 2 invalidated generation 1 and completed first login).
  - **Off-host recovery** verified for both Operator workspaces (`operator-workspace-kek`) and Admin control (`admin-control-kek`) against Cloudflare R2 + Cloud KMS, including clean zero-operator candidate redeploy.
  - **Admin UI & worker hardening:** Descending Setup progress and Recent setup activity timelines with live **Latest**, **Pending steps**, and **Pending invitation/claim** status lines; `ProvisionChannel` RPC timeout raised to `300s` for Sample portfolio recovery verification; Admin/shared-identity containers enforce `>= 1.0 CPU` (`shared_identity_registration.py`); Operator capacity default set to `0.5 CPU` (`500m`).

---

## Capacity & reliability results {#capacity-result}

Synthetic qualification trials on `epm-h07-candidate` (`e2-standard-2`, 2 vCPU / 8 GiB RAM, `ext4 prjquota`):

| Trial | Scope | Key Result |
| --- | --- | --- |
| **Six-Operator reliability** | 12 stages, 3 consecutive concurrent fault + recovery rounds across 6 actors | Passed. Lowest fault memory `3,100 MiB`, slowest recovery actor p95 `12.13 ms`, 6/6 post-stop SQLite integrity checks passed, 0 protected daemon restarts. |
| **Sustained six-Operator load** | 6 actors × 10 consecutive 60s windows (620.7s overlap, 717 backup-heavy requests) + fault/recovery | Passed. Slowest actor-window p95 `163.31 ms`, min available memory `1,783 MiB` (`759 MiB` above 1 GiB abort floor), 6/6 benchmark + backup SQLite integrity checks passed. |
| **E2 memory ballooning observation** | Quarter-second independent monitor during ramp-up & sustained load | Observed transient `MemAvailable` dips coinciding with `nr_balloon_pages` inflation (up to `4.08 GiB` ballooned). Runner now records balloon counters alongside every memory sample and never credits ballooned memory toward capacity. |

**Capacity boundary:** Six is a tested synthetic cohort only — not operational approval for six live placements. Re-measure headroom with the actual serving stack (`>= 1.0 CPU` Admin, `0.5 CPU` per Operator) and reconcile retained quota commitments before publishing live Pilot 0 admission capacity.

---

## Pilot 0 (`epm-h02-host`) H07 deployment (`h07-20261220-r3`)

`epm-h02-host` (`stedana.com`, VM ID `6955052781247608210`, disk UUID `8d2fd2e0-274b-4535-90d5-da78aa6bd9b6`) was cleanly rebuilt and redeployed on **2026-12-20** with zero operators and all one-time H07 host prerequisites enabled (live transactional email disabled):

| Artifact / Setting | Value |
| --- | --- |
| **Admin image** | `epm-pilot0-admin:h07-20261220-r3` (`sha256:d7eb212165e75122388a76da3937b5b4fda3fa352b072bba2b34ed11560dc47d`) |
| **Operator image** | `epm-pilot0-operator:h07-20261220-r3` (`sha256:5638997c3c7203da29fc2118380b48e867499b79a6863ab37bd5a72036b3f1c5`) |
| **Registered catalog release ID** | `c98fb2c8-3a96-4e6b-897f-4ad68ef32ae2` |
| **Auth & email state** | Google-only (`/etc/epm/h07-auth/{setup,provider}.json`, `0` email budget), Admin bound to `5E3hAzSr1ZNufUoz9NrizqyK7D22` (`dctech92130@gmail.com`), `admin.stedana.com` → `200`, `POST login.stedana.com/auth/email-link` → `403` |
| **Onboarding config & services** | `/etc/epm/h07-onboarding.json` (`profile_ref: gcp-amd64-pilot0-onboarding-v1`, `host_inventory_db: /srv/epm/data/host/backup-proxy/inventory.sqlite`, `inbox_file: /srv/epm/data/host/h07-manual-inbox/invitations.json`), all 4 `epm-h07-*` units active |
| **Verified Admin control recovery** | Off-host R2 + Cloud KMS point `1608cdf3-56d4-4c86-95cc-ef0964df2f3a` (`verify_admin_control_point` OK) |

Add operators without live email using `bash application/scripts/epm-hosted-add-operator.sh --target pilot0`. Demo C was admitted using this flow; run `SMOKE-01`–`SMOKE-05` on this first canary before any further hosted admissions. The suite was skipped for this admission, so the canary gate is still open.

### Latest Pilot 0 admission

On 2026-12-23, Demo C was rolled forward to a fresh empty workspace, reusing its existing operator and workspace IDs. The previous workspace was discarded before any user data was entered. The operator was reported successfully added. The live canary smoke suite was explicitly skipped; do not treat the admission as a passed canary until all five checks pass.

---

## Next steps before general Pilot 0 expansion

Track remaining rollout gates (`SMOKE-01`–`SMOKE-05` for the admitted canary, 4-week repeat-use decision, live email/Resend qualification, and off-host key/file restore & rollback drill) in [docs/active/h07-8-qualification.md](../../../active/h07-8-qualification.md).
