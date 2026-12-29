# Hosted Redeploy Runbook (Candidate & Pilot 0, Zero Operators)

Canonical greenfield zero-operator redeploy runbook for both **`epm-h07-candidate`** (`epmdemo.xyz`) and **Pilot 0 (`epm-h02-host`, `stedana.com`)**, verified live on both hosts (2026-12-24).

For declarative release inspection, planning, convergence, zero-drift verification, and rollback (including one-time host cutover to `/opt/epm/releases/current`), see the [`epm-ctl` runbook](epm-ctl-runbook.md) and use **`application/scripts/epm-ctl`** (backed by `application/deploy/hosts/{candidate,pilot0}.json` and `/etc/epm/current-release.json`):

```bash
# Read-only inspection, diff plan, and zero-drift verification
application/scripts/epm-ctl inspect --target candidate
application/scripts/epm-ctl plan --target candidate --release release-<tag>.json
application/scripts/epm-ctl verify --target candidate
```

For destructive operator + R2 bucket wipes on zero-operator hosts, use the interactive wizard `application/scripts/epm-hosted-redeploy.sh` (which also reads `application/deploy/hosts/<target>.json` and updates `/etc/epm/current-release.json`). **Never point Pilot 0 in-place rollout scripts (`epm-pilot0-rollout.sh`, `epm-pilot0-release-cleanup.sh`) at `epm-h07-candidate`.**

```bash
# Always inspect target state first
bash application/scripts/epm-hosted-redeploy.sh --target candidate inspect
bash application/scripts/epm-hosted-redeploy.sh --target pilot0 inspect

# Execute full zero-operator redeploy
bash application/scripts/epm-hosted-redeploy.sh --target candidate
bash application/scripts/epm-hosted-redeploy.sh --target pilot0
```

---

## 1. Host Constants (Verify Before Every Destructive Step)

| Item | Candidate (`--target candidate`) | Pilot 0 (`--target pilot0`) |
| --- | --- | --- |
| **Instance & Zone** | `epm-h07-candidate` (ID `5946111602763725039`, `us-west1-b`) | `epm-h02-host` (ID `6955052781247608210`, `us-west1-b`) |
| **Data Disk** | `/srv/epm/data` (`ext4 prjquota`, UUID `acf1e7e8-3cde-4855-aab2-acd5a2ef684e`) | `/srv/epm/data` (`ext4 prjquota`, UUID `8d2fd2e0-274b-4535-90d5-da78aa6bd9b6`) |
| **Domain** | `epmdemo.xyz` (`admin.`, `login.`, `<slug>.`) | `stedana.com` (`admin.`, `login.`, `<slug>.`) |
| **Auth & Onboarding Paths** | `/etc/epm/auth/{setup,provider}.json` · `/etc/epm/onboarding.json` | `/etc/epm/auth/{setup,provider}.json` · `/etc/epm/onboarding.json` |
| **Admin Image Selector** | `Environment="EPM_ADMIN_IMAGE_SHA=..."` in `epm-h03-identity.service` | `Environment="EPM_ADMIN_IMAGE_SHA=..."` in `epm-h03-identity.service` |
| **R2 Recovery Bucket** | `epm-h07-candidate-recovery` | `epm-hosted-recovery` |
| **Local Claim Inbox** | `/srv/epm/data/host/h07-test-inbox/invitations.json` | `/srv/epm/data/host/h07-manual-inbox/invitations.json` |
| **Images** | `epm-h07-operator:<tag>`, `epm-h07-admin:<tag>` | `epm-pilot0-operator:<tag>`, `epm-pilot0-admin:<tag>` |

Both hosts use the same layout (`/etc/epm/auth`, `/etc/epm/onboarding.json`, `/srv/epm/export-spool` owned `root:epm-export-spool` mode `1770`, and `EPM_ADMIN_IMAGE_SHA` with no hardcoded fallback digest in `run_identity.py`).

---

## 2. Verified End-to-End Redeploy Sequence (`epm-hosted-redeploy.sh`)

1. **Verify host identity & inspect:** Confirm VM instance ID, data disk UUID, running containers, current `EPM_ADMIN_IMAGE_SHA`, and active operators.
2. **Build & package release (macOS → VM):**
   - Fetch pinned `dependencies.lock` + `wheelhouse` from the target host.
   - Run `npm run build && npm run build:admin && npm run build:central`, package operator and admin contexts with `hosted_package.py` (always using `/private/tmp/...` on macOS, never `/tmp`), upload with `COPYFILE_DISABLE=1 tar --no-xattrs --exclude='._*'`, verify SHA-256, and build offline AMD64 images on the host.
   - Record exact image IDs/digests (use an explicit `h07-YYYYMMDD-rN` tag — never accept a bare `y` at the tag prompt).
3. **Sync host onboarding venv & schemas BEFORE wiping/seeding:**
   - Sync `app` and merged database subsets (from **both** the new admin and operator images — either alone lacks `sqlite-migrations` or hosted migrations and breaks seeding) into `/opt/epm/host-agent-onboarding/lib/python3.14/site-packages/app`, `lib/database`, and `schema-lib/database` (keeping `app.bak-redeploy`).
   - Restart onboarding services so `candidate_protection.py` / `hosted_recovery` signatures match the new release.
4. **Export preserved Admin rows off-host:**
   - Export `control_meta`, `admin_principals` (refuses to proceed on 0 rows), `qualified_releases`, and `workspace_policies` (skipped cleanly if migrating from an older schema that lacked `workspace_policies`) before any wipe.
5. **Wipe operators, host inventory state, and R2 recovery bucket:**
   - Deny ingress (`epm-ingress-projection`), stop `epm-tunnel` and `epm-h03-identity`, stop all operator units/containers.
   - Clear operator trees under `/srv/epm/data/{workspace,control,scratch}/<operator_id>`, clear `registry.json` operators, `inventory.sqlite` `operator_principals`, and `epm-op` Docker networks, and ensure `/srv/epm/export-spool` (`root:epm-export-spool`, mode `1770`) exists.
   - Empty the target R2 recovery bucket (`epm-h07-candidate-recovery` or `epm-hosted-recovery`; keep bucket and credentials intact).
   - Reset `admin-recovery.sqlite` `control_backup_state` to `unknown` with `NULL` point/refs **and** `NULL` `protected_source_generation` (retained `control_recovery_points` rows stay untouched; failing to reset causes `verify-recovery` `EOFError` after emptying R2).
6. **Fresh-seed `admin.sqlite` & bootstrap capacity/catalog:**
   - **Never delete operator rows in place from `admin.sqlite`** (breaks identity qualification probe). Instead, move the old `admin.sqlite` aside and seed a fresh DB in a temp dir as **uid `65532`** via `initialize_store` (in-container seeding fails due to uid/root-700 parent chain), copy `control_meta`, `admin_principals`, `qualified_releases`, and `workspace_policies` (seeding `pilot`/`trial`/`starter`/`growth`/`professional`/`business` if empty), install `65532:65532` mode `0600`.
   - Register the new operator image in `qualified_releases` (insert-only, never update in place), update `/etc/epm/onboarding.json` (`release_id`/`release_digest`), and run `candidate_onboarding.py bootstrap` while identity is stopped so the capacity profile and initial snapshot are populated.
7. **Start Admin & verify zero-operator gate:**
   - Update `Environment="EPM_ADMIN_IMAGE_SHA=<new-digest>"` in `epm-h03-identity.service`, `systemctl daemon-reload`, and start `epm-h03-identity.service`.
   - Identity `activate()` republishes open tunnel config and restarts `epm-tunnel` itself. **Do not restart `epm-ingress-projection` afterward** (it rewrites deny-only config; restarting `epm-tunnel` alone is safe).
   - Verify `admin.<domain>` and `login.<domain>` return HTTP `200`, Admin sign-in works, 0 operators are listed, the capacity banner is clear, and **Sample portfolio** is selectable.
8. **Clean obsolete release images:**
   - Remove older release images and staging artifacts while retaining the new release plus the immediately preceding release as rollback until smoke verification passes. Verify `df -B1` on root and `/srv/epm/data`.

---

## 3. Post-Redeploy Provisioning & Smoke Gate

1. Provision a canary operator (e.g., `demo-a`, Sample portfolio) via:
   ```bash
   bash application/scripts/epm-hosted-add-operator.sh --target candidate   # or --target pilot0
   ```
   *(Pass `--sync-services` when onboarding scripts/demo dataset changed; Pilot 0 defaults to off.)*
2. If initial sign-in reports workspace access not ready after provisioning finishes, click **Reissue claim** in Admin and read the latest claim URL directly in your terminal (never paste claim tokens in chat):
   ```bash
   # Candidate inbox (for Pilot 0 use /srv/epm/data/host/h07-manual-inbox/invitations.json)
   gcloud compute ssh epm-h07-candidate --project=project-47b72bb7-ba90-42c9-910 \
     --zone=us-west1-b --tunnel-through-iap \
     --command='sudo tail -c 2000 /srv/epm/data/host/h07-test-inbox/invitations.json'
   ```
3. Run the mandatory live canary smoke gate (`SMOKE-01`–`SMOKE-05`, [HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md](../../active/HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md)) before admitting additional operators or removing the rollback image.
4. Record the verified release tag and image digests in [h07-8-checkpoint.md](../design/mvp/h07-8-checkpoint.md).
