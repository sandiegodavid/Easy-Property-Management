# H07 · Remaining Production Rollout Gates

**Status (updated 2026-12-23):** Local Docker (`Option A` & `Option B`) and isolated GCP candidate (`epm-h07-candidate`, `h07-20261220-r2`) qualification are **complete**. Pilot 0 (`epm-h02-host`, `stedana.com`) is deployed on **`h07-20261220-r3`** with all one-time H07 host prerequisites active, a verified off-host Admin control recovery point (`1608cdf3-56d4-4c86-95cc-ef0964df2f3a`), and live transactional email **disabled (`403`)**. Demo C was admitted with a fresh empty workspace; the live `SMOKE-01`–`SMOKE-05` suite was skipped and remains unverified. See [h07-8-checkpoint.md](../hosting/design/mvp/h07-8-checkpoint.md).

## Open gates before general Pilot 0 expansion & live email

| Priority | Gate | Required Action | Exit Criterion |
| --- | --- | --- | --- |
| **P0** | **Pilot 0 canary & live smoke gate (`SMOKE-01`–`SMOKE-05`)** | Run [SMOKE-01 through SMOKE-05](HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md) against the admitted Demo C canary. | All 5/5 live canary smoke checks pass, off-host backup + `h07_preflight.py` pass, and alerts stay clear before admitting additional operators. The suite was skipped during admission and is still pending. |
| **P0** | **Pilot 0 4-week repeat-use decision** | Complete the 4-week Pilot 0 repeat-use evaluation (earliest date: `2026-12-22`, 4 weeks from Nov 24 launch) and record explicit expansion authorization. | Written GO decision meeting repeat-use, stability, and `$250/mo` spend targets. |
| **P0** | **Live transactional email / sender qualification** | *(Required only before enabling automated email delivery; out-of-band claim handoff via `epm-hosted-add-operator.sh --target pilot0` works with live email disabled.)* Qualify Resend under isolated conditions: SPF/DKIM/DMARC, protected secrets, rate/budget ceilings, replay/idempotency, bounce handling, and suppression. | Signed sender qualification report with live production sends remaining disabled until explicit cutover approval. |
| **P1** | **Off-host key/file restore & rollback drill** | Rehearse full off-host restore (database + retained files + KMS key recovery + Admin control reconstruction) and release rollback on isolated hosted infrastructure. | Verified independent control and operator restores with zero data loss, zero sibling impact, and confirmed rollback compatibility. |

## Deferred follow-ups (non-blocking)

- **Admin operator-detail action buttons** (`Refresh source`, `Repair runtime`, `Inspect integrity`, `Re-check live` on the Admin operator detail view): tracked as a separate follow-up.
- **Operator manual review:** Review and update `manual/` once H07 Pilot 0 canary verification completes.
