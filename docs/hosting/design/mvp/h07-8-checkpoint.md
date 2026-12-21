# H07 · Qualification & Candidate Status

**Status (2026-12-20): H07.1–H07.8 implemented and verified in Local Docker and on the isolated GCP candidate (`epm-h07-candidate`, release `h07-20261220-r2`). Pilot 0 (`epm-h02-host`, `stedana.com`) remains untouched; live transactional email remains disabled.**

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

Use `application/scripts/epm-hosted-add-operator.sh --target candidate` (or the wrapper `epm-candidate-add-operator.sh`) to add a test operator on `epm-h07-candidate`; `--target pilot0` supports Pilot 0 (`epm-h02-host` / `stedana.com`) once H07 is enabled there, with VM/disk-UUID verification, a pre-restart Admin recovery point check, read-only service checks by default, and out-of-band claim URL printing. The 5-stage wizard reminds you to add the Gmail account to Google OAuth Audience, guides submission in Admin (**Empty workspace** or **Sample portfolio**), polls live `admin.sqlite` provisioning state, and prints the one-time claim URL once delivered.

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

## Next steps before Pilot 0 rollout

Pilot 0 (`epm-h02-host`) remains on manual Admin-lite operations until all remaining production gates in [docs/active/h07-8-qualification.md](../../../active/h07-8-qualification.md) are closed and signed off.
