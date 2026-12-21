# H07 · Remaining Production Rollout Gates

**Status (2026-12-20):** Local Docker (`Option A` & `Option B`) and isolated GCP candidate (`epm-h07-candidate`, release `h07-20261220-r2`) qualification are **complete** — including Admin Google + TOTP MFA, returning-Operator Google sign-in, 5/5 hosted smoke (`SMOKE-01`–`SMOKE-05`), end-to-end Add Operator (**Empty workspace**, **Sample portfolio**, **Reissue claim**), off-host R2 + Cloud KMS recovery, and 6-Operator reliability/sustained synthetic capacity trials. See [h07-8-checkpoint.md](../hosting/design/mvp/h07-8-checkpoint.md).

Pilot 0 (`epm-h02-host`, `stedana.com`) remains **untouched** and live transactional email remains **disabled**. The gates below must be completed and approved before rolling H07 onto Pilot 0.

## Open gates before Pilot 0 rollout

| Priority | Gate | Required Action | Exit Criterion |
| --- | --- | --- | --- |
| **P0** | **Pilot 0 4-week repeat-use decision** | Complete the 4-week Pilot 0 repeat-use evaluation (earliest date: `2026-12-22`, 4 weeks from Nov 24 launch) and record explicit rollout authorization. | Written GO decision meeting repeat-use, stability, and `$250/mo` spend targets. |
| **P0** | **Pilot 0 read-only preflight & reconciliation** | Run `application/scripts/h07_preflight.py` against `epm-h02-host` (see [pilot0-release-rollout.md](../hosting/operations/pilot0-release-rollout.md#h07-read-only-qualification-and-canary)). Reconcile live capacity commitments, signed host inventory, Google OAuth audience/domains (`stedana.com`), and legacy domain disposition (`epmdemo.xyz`). | Exit `0` with zero unresolved holds, fresh serving headroom measurement (`>= 1.0 CPU` Admin, `0.5 CPU` per Operator), and signed legacy disposition. |
| **P0** | **Live transactional email / sender qualification** | Qualify the production transactional mail provider under isolated conditions: domain auth (SPF/DKIM/DMARC), protected provider secrets, rate/budget ceilings, replay/idempotency, bounce handling, and suppression. | Signed sender qualification report with live production sends remaining disabled until explicit cutover approval. |
| **P1** | **Off-host key/file restore & rollback drill** | Rehearse full off-host restore (database + retained files + KMS key recovery + Admin control reconstruction) and release rollback on isolated hosted infrastructure. | Verified independent control and operator restores with zero data loss, zero sibling impact, and confirmed rollback compatibility. |
| **P1** | **Approved single-canary Pilot 0 rollout** | Capture and verify fresh off-host backups for Admin (`admin-recovery.sqlite`) and every affected Operator before any container restart. Deploy H07 to one approved canary on `epm-h02-host` and immediately run [SMOKE-01 through SMOKE-05](HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md). | All 5/5 live canary smoke checks pass, unaffected peers remain healthy, and alerts stay clear before expanding. |

## Deferred follow-ups (non-blocking for H07 candidate)

- **Admin operator-detail action buttons** (`Refresh source`, `Repair runtime`, `Inspect integrity`, `Re-check live` on the Admin operator detail view): tracked as a separate follow-up.
- **Operator manual review:** Review and update `manual/` once H07 is approved for Pilot 0 rollout.
