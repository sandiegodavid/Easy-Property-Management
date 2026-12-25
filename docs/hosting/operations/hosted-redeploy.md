# Hosted redeploy (candidate + Pilot 0, zero operators)

Drafted 2026-12-24 at David's request. Candidate and Pilot 0 share the same
setup; this runbook adapts `pilot0-release-rollout.md` packaging/build steps
to candidate constants and adds the wipe + zero-operator end state that the
Pilot 0 doc does not cover. **Never point Pilot 0 release scripts at this VM**
(`epm-pilot0-rollout.sh`, `epm-pilot0-release-cleanup.sh` target
`epm-h02-host`).

## End state

- New release built and deployed on `epm-h07-candidate`.
- Zero operators: no live operator rows in `admin.sqlite`, no operator
  containers, no operator data trees.
- `admin_principals` preserved across the wipe.
- Synthetic demo data present only as the seed dataset ready to provision
  (Sample portfolio path), not as a provisioned operator.
- R2 bucket `epm-h07-candidate-recovery` emptied of prior recovery points.
- Obsolete release images removed, keeping the new release and the previous
  release as rollback until smoke passes.

## Candidate constants (verify before every destructive step)

| Item | Value |
| --- | --- |
| Instance | `epm-h07-candidate`, ID `5946111602763725039`, `us-west1-b` |
| Data disk | `/srv/epm/data`, ext4 prjquota, UUID `acf1e7e8-3cde-4855-aab2-acd5a2ef684e` |
| Domain | `epmdemo.xyz` (`admin.`, `login.`, `<slug>.`) |
| Identity project | `epm-h07-auth-59461116` |
| R2 bucket | `epm-h07-candidate-recovery` |
| KMS keyring | `epm-h07-candidate-recovery` (`admin-control-kek`, `operator-workspace-kek`) |
| Images | `epm-h07-operator:<tag>`, `epm-h07-admin:<tag>` |
| Previous release | `h07-20261220-r2` (rollback until smoke passes) |

Pilot 0 (`epm-h02-host`, ID `6955052781247608210`, disk UUID
`8d2fd2e0-274b-4535-90d5-da78aa6bd9b6`, `stedana.com`) must not be touched.
If any verification below returns Pilot 0 values, stop.

## 1. Build the new release

From a clean checkout of the release branch. Follow
`pilot0-release-rollout.md` sections 1-2 with candidate constants
substituted (`INSTANCE=epm-h07-candidate`, image names `epm-h07-*`, tag in
the form `h07-YYYYMMDD-rN`):

1. Fetch pinned `dependencies.lock` + `wheelhouse` from candidate.
2. `npm run build && npm run build:admin && npm run build:central`, package
   operator and admin contexts with `hosted_package.py` (use `/private/tmp`
   paths, never `/tmp`).
3. Archive, upload to candidate, verify SHA-256 on host.
4. Build offline AMD64 images on candidate; record exact image IDs.

Gate: image IDs recorded; no host state changed yet.

## 2. Preserve admin_principals

1. Verify instance ID and data-disk UUID (see constants).
2. Export `admin_principals` from candidate `admin.sqlite` to a file kept
   off-host until step 4 verifies. Record row count.
3. Record current operator rows, containers, and R2 object count so the
   wipe can be verified against them.

Gate: export file exists off-host with expected row count. Do not proceed
without it; this is the only preserved state.

## 3. Wipe candidate

Re-verify instance ID and data-disk UUID immediately before this step.

1. Stop operator containers and operator services; confirm none running.
2. Delete operator data trees under `/srv/epm/data`.
3. Delete operator rows from `admin.sqlite` (operators and dependent rows;
   leave `admin_principals` and schema intact).
4. Empty R2 bucket `epm-h07-candidate-recovery` (all objects; keep the
   bucket and its credentials).
5. Verify: zero operator containers, zero operator rows, R2 object count 0.

Gate: all three verifications read zero. Anything else, stop and inspect
before redeploying.

## 4. Redeploy

1. Point Admin `MANIFEST` (`/opt/epm/h0312/run_identity.py`) at the new
   admin image ID, following the Pilot 0 doc section 4 mechanics
   (backup the file first, verify before and after).
2. Restart `epm-h03-identity.service`; confirm host services active and
   Admin container running the new image.
3. Restore `admin_principals` if the wipe touched it; verify row count
   matches step 2.
4. Confirm Admin sign-in at `admin.epmdemo.xyz`, zero operators listed,
   and Sample portfolio seed dataset available for provisioning.
5. Register the new release for future admissions (`qualified_releases`
   insert only, never update in place) if the new operator image is to be
   used for provisioning.

Gate: Admin sign-in works, zero operators, seed dataset present.

## 5. Clean obsolete releases

Remove old `epm-h07-*` images and staging artifacts, keeping:

- the new release (operator + admin),
- `h07-20261220-r2` as rollback until step 6 passes,
- the offline-build base image and pinned dependencies.

Verify disk usage before/after (`df -B1` on root and `/srv/epm/data`
separately). After smoke passes, `h07-20261220-r2` may also be removed.

## 6. Smoke

With zero operators there is no canary workspace. Choose one:

- **Throwaway operator (full gate):** provision one synthetic operator via
  `bash application/scripts/epm-hosted-add-operator.sh --target candidate`
  (Sample portfolio), run SMOKE-01 to SMOKE-05 against it, then remove the
  operator and its data to restore the zero-operator end state, and
  re-verify zero operator rows.
- **Admin-only verification:** sign-in, services, and zero-operator checks
  from step 4 only. Record that the smoke gate was not run.

Record the outcome, release tag, and image IDs in
`docs/hosting/design/mvp/h07-8-checkpoint.md`.

## Open items to confirm during first execution

- Whether step 3 must also clear host inventory / assignment state outside
  `admin.sqlite`.

## Wizard

`application/scripts/epm-hosted-redeploy.sh` implements this runbook for
both targets. Run interactively on macOS from the repository root:

```bash
bash application/scripts/epm-hosted-redeploy.sh --target candidate inspect
bash application/scripts/epm-hosted-redeploy.sh --target candidate
bash application/scripts/epm-hosted-redeploy.sh --target pilot0
```

Stages: verify instance ID + disk UUID and inspect state; build release;
export `admin_principals` off-host (refuses to continue on zero rows); wipe
operators (typed confirmation, stops operator units/containers, deletes
operator rows and `/srv/epm/data/workspace/<operator_id>/` trees, verifies
zero operators and empty workspace directory); empty the R2 recovery bucket
(typed confirmation; Pilot 0 `epm-hosted-recovery`, candidate
`epm-h07-candidate-recovery`; aws CLI when `R2_ENDPOINT` is set, otherwise
manual confirmation); roll Admin `MANIFEST` and restart identity service
with sign-in/zero-operator gate; clean obsolete release images keeping the
new tag plus newest other as rollback.

First run on a target should be `inspect`. The wizard is syntax-checked
but not live-tested as of 2026-12-24.

## Admin image alignment (2026-12-24)

Both hosts use `EPM_ADMIN_IMAGE_SHA` in the `epm-h03-identity.service`
unit as the single Admin image selector; the wizard rewrites that value
and fails if it is absent. Candidate already had this form. Pilot 0
alignment: confirm its `run_identity.py` reads the env var, add
`Environment="EPM_ADMIN_IMAGE_SHA=<live digest>"` to the unit, daemon-reload,
restart, verify Admin. Also drop the hardcoded default digest in
`run_identity.py` so a missing env var fails fast instead of starting a
stale image.

## Correction 2026-12-24 (verified live on candidate)

Deleting operator rows from admin.sqlite breaks identity qualification
(probe fails, no listener). The supported zero-operator path is a fresh
seed: deny ingress (restart epm-ingress-projection, stop epm-tunnel),
stop epm-h03-identity, move admin.sqlite aside, seed a fresh DB in a
temp dir as uid 65532 with initialize_store (in-container seed fails:
container uid maps to host root; STORE parent chain is root-700),
copy control_meta and admin_principals rows from the moved-aside DB,
install 65532:65532 mode 600, delete operator data trees, empty R2,
swap EPM_ADMIN_IMAGE_SHA in the identity drop-in, start identity.
Identity activate() republishes open tunnel config and restarts
epm-tunnel itself; do not restart epm-ingress-projection after that
(it rewrites deny-only). Restarting epm-tunnel alone is safe: its
pre-start copies identity config over the projection.
Verified 2026-12-24: candidate zero operators, admin_principals 1,
Admin h07-20261224-r1 (1129183f11c3) live, admin/login HTTP 200.

Also copy qualified_releases rows into the fresh seed; without them Admin lists no installed release and Sample portfolio stays locked (found 2026-12-24 after rerun). Wizard updated accordingly.

Fresh seed also loses workspace_policies and capacity profile/snapshot. Copy workspace_policies with the other shared rows, then qualify the new operator image (qualified_releases row copied from prior release, new digest/ref), update /etc/epm/candidate-onboarding.json release_id/release_digest, and run candidate_onboarding.py bootstrap while identity is stopped. Verified 2026-12-24: capacity banner cleared, r1 release listed, Sample portfolio selectable. Wizard does this as stage 4b.

## Add-operator after redeploy (verified 2026-12-24)

Provisioning protect step can fail two ways after a redeploy. First, host onboarding venv skew: candidate_protection.py passes unit_counter but stale venv hosted_recovery rejects it. Sync app package from the new admin image into /opt/epm/host-agent-onboarding/lib/python3.14/site-packages/app (keep app.bak-redeploy), restart onboarding services. Wizard stage 4b does this. Note release tag prompt: typing y at tag prompt tags images y; use image ID if tag missing.

Second, stale control recovery: admin-recovery.sqlite control_backup_state points at R2 objects emptied by redeploy; verify-recovery dies with backup proxy EOFError. Copy DB aside, reset control_backup_state to unknown with null point/refs (points rows are retained records and cannot be deleted), then Admin Check again, then Retry. Wizard stage 4b resets state.

Claim: if sign-in says workspace access not ready / could not be completed after provisioning completes, reissue claim in Admin operator page. Reissued claim URL is delivered to candidate local inbox, not email. Read latest entry in terminal and open URL from there; do not paste claim token in chat:

    gcloud compute ssh epm-h07-candidate --project=project-47b72bb7-ba90-42c9-910 --zone=us-west1-b --tunnel-through-iap --command='sudo tail -c 2000 /srv/epm/data/host/h07-test-inbox/invitations.json'

Verified 2026-12-24: demo-a Sample portfolio provisioned, reissued claim from local inbox, sign-in working.

Pilot 0 note 2026-12-24: older schema has storage_policies, not workspace_policies; wizard skips absent policy tables. If copy stage errors before commit, shared-row inserts roll back; restore control_meta/admin_principals/qualified_releases from pre-wipe DB before rerunning.

Venv sync must happen before seeding: seed schema comes from host venv app + lib/database. Pilot 0 2026-12-24 seed used old schema and identity probe failed until app and database were synced from new admin image and DB reseeded. Wizard now runs qualify/venv-sync stage before wipe.

Host alignment 2026-12-24: both hosts use /etc/epm/auth and /etc/epm/onboarding.json. Verified Admin 200 both, candidate demo-a workspace loads.
Fresh seed has no workspace_policies; qualify stage seeds pilot/trial/starter/growth/professional/business if empty, then bootstrap registers capacity profile. Without both, Admin banner blocks Review assignment.

## Pilot 0 demo-a add-operator (verified 2026-12-24)

Both hosts redeployed zero-operator and demo-a Sample portfolio provisioned and claimed (candidate epmdemo.xyz, Pilot 0 stedana.com). Wizard gaps found and fixed: sync_venv merges admin + operator image database subsets into venv lib/database and schema-lib/database (either alone breaks seed: admin subset lacks sqlite-migrations, runtime workspace_id None, seed_not_authorized); wipe clears registry.json operators, inventory operator_principals, epm-op docker networks, control/scratch trees, and ensures /srv/epm/export-spool (root:epm-export-spool mode 1770) or same-slug re-add fails duplicate registry / stale subnet / missing bind mount. Onboarding scripts/demo sync via add-operator --sync-services (Pilot 0 default off). Stale control_backup_state reset must null protected_source_generation too (tuple check). Claim URL: candidate inbox /srv/epm/data/host/h07-test-inbox/invitations.json, Pilot 0 /srv/epm/data/host/h07-manual-inbox/invitations.json; open from terminal, never paste token in chat. Host debug patches to revert or accept knowingly: provision_channel.py exc_info (both hosts), entitlement_policy.py seed diagnostic (Pilot 0).
