# H07 · Remaining Production Rollout Gates

**Status (updated 2026-12-24):** Local Docker (`Option A` & `Option B`) and isolated GCP candidate (`epm-h07-candidate`, `epmdemo.xyz`) qualification are **complete**. On **2026-12-24**, both `epm-h07-candidate` and Pilot 0 (`epm-h02-host`, `stedana.com`) were cleanly redeployed zero-operator via `epm-hosted-redeploy.sh` with live transactional email **disabled (`403`)**, and `demo-a` (Sample portfolio) was provisioned and claimed on both hosts. `STORAGE-001` (`e7ae0391`) and `SUB-001`–`SUB-003` (`03a8bce1`) are implemented and locally verified, awaiting live GCP/Cloudflare rollout and hosted qualification. See [h07-8-checkpoint.md](../hosting/design/mvp/h07-8-checkpoint.md) and [hosted-redeploy.md](../hosting/operations/hosted-redeploy.md).

## Open gates before general Pilot 0 expansion & live email

| Priority | Gate | Required Action | Exit Criterion |
| --- | --- | --- | --- |
| **P0** | **Pilot 0 canary & live smoke gate (`SMOKE-01`–`SMOKE-05`)** | Run [SMOKE-01 through SMOKE-05](HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md) against the admitted Pilot 0 canary (`demo-a.stedana.com`). | All 5/5 live canary smoke checks pass, off-host backup + `h07_preflight.py` pass, and alerts stay clear before admitting additional operators. |
| **P0** | **Pilot 0 4-week repeat-use decision** | Complete the 4-week Pilot 0 repeat-use evaluation (4 weeks from Nov 24 launch elapsed `2026-12-22`) and record explicit expansion authorization. | Written GO decision meeting repeat-use, stability, and `$250/mo` spend targets. |
| **P0** | **Live transactional email / sender qualification** | *(Required only before enabling automated email delivery; out-of-band claim handoff via `epm-hosted-add-operator.sh --target pilot0` works with live email disabled.)* Qualify Resend under isolated conditions: SPF/DKIM/DMARC, protected secrets, rate/budget ceilings, replay/idempotency, bounce handling, and suppression. | Signed sender qualification report with live production sends remaining disabled until explicit cutover approval. |
| **P1** | **Off-host key/file restore & rollback drill** | Rehearse full off-host restore (database + retained files + KMS key recovery + Admin control reconstruction) and release rollback on isolated hosted infrastructure. | Verified independent control and operator restores with zero data loss, zero sibling impact, and confirmed rollback compatibility. |
| **P1** | **`STORAGE-001` & `SUB-001`–`SUB-003` live hosted qualification** | Deploy the Cloudflare Create-Only Evidence Worker, run `qualify_storage_001_1_live.py`, `qualify_r2_sqlite_v1.py`, and `qualify_export_spool.py` on GCP, and qualify `SUB-001`–`SUB-003` live. | All live R2/Worker/unit-subscription qualification gates pass before commercial `SUB-004+` enablement. |

## Deferred follow-ups (non-blocking)

- **Admin operator-detail action buttons** (`Refresh source`, `Repair runtime`, `Inspect integrity`, `Re-check live` on the Admin operator detail view): tracked as a separate follow-up.
- **Operator manual review:** Review and update `manual/` once H07 Pilot 0 canary verification completes.
