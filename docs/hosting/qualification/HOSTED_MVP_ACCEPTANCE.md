# Hosted MVP Acceptance Register (`HOSTED-001`)

**Updated:** 2026-12-24 · **Pilot 0 (`H01–H06`) Status: GO (6/6 live GCP launch-day gates complete)** · **H07 deployed on candidate & Pilot 0** (`demo-a` provisioned/claimed 2026-12-24; live `SMOKE-01`–`SMOKE-05` & transactional email pending) · **`STORAGE-001` & `H08` (`SUB-001`–`SUB-003`) implemented and locally verified** (live Worker/GCP rollout & hosted qualification pending) · **Remaining `H08` (`SUB-004`–`SUB-008`) and `H09–H12`: gated on 4-week Pilot 0 evaluation**

This register tracks actual qualification evidence separately from design requirements ([HOSTED_MVP_DESIGN.md](../design/HOSTED_MVP_DESIGN.md)). A skipped test is never a passing gate; new code or configuration requires fresh proof rather than relabeling old runs.

---

## Stage-Specific Release Gates

| Stage | Required Evidence | Status |
| --- | --- | --- |
| **H01–H05 Preparation** | Private container/storage/ext4 `prjquota` isolation, managed identity & Admin MFA, Admin-lite manual provisioning/retry, historical Free 50 MB logical + physical sizing (later retired by `STORAGE-001`), encrypted off-host R2 + Cloud KMS recovery (`SO_PEERCRED` `epm-backup-proxy`), and rehearsed operator/control-plane restore. | **Complete** |
| **H06 — Pilot 0** | Immutable `docker_linux` 6-store OCI images, live GCP observability (3 log-based metrics, 7 alert policies, uptime check, `$250/mo` before-credit budget, Ops Agent), live GCP 17-case `recovery.json` + live R2/KMS proxy proof, deployed 4-browser positive `identity_handoff.json`, live GCP 9-case `operations_economics.json`, and sealed operational owner/worksheet. | **GO (6/6 live GCP gates complete, 2026-11-24)** — see [H06.10 Exit Review](reports/HOSTED_MVP_H06_10_EXIT_REVIEW.md) |
| **H07 — Automated Add Operator** | Durable provisioning jobs/reservations, periodic capacity publisher (`epm-h07-capacity`), deduplicated invites, automatic claim activation, and Admin retry/reconciliation UI. | **Deployed on candidate & Pilot 0** (`demo-a` provisioned/claimed 2026-12-24); live `SMOKE-01`–`SMOKE-05` canary verification and live transactional email remain open. |
| **STORAGE-001 — R2 Evidence Storage** | `epm-r2-cred-issuer`, Create-Only Evidence Worker, `epm-blob-proxy`, container-side `epm-evidence-cse-v1`, reference-only backups, fenced GC/true erasure, flat `r2-sqlite-v1` `ext4 prjquota`, and quota-bar retirement (`unmetered_fair_use`). | **Implemented & locally verified (`STORAGE-001.1`–`STORAGE-001.5`)** — live Cloudflare Worker + GCP disposable-bucket & `r2-sqlite-v1` rollout qualification pending ([checkpoint](../design/mvp/storage-001-checkpoint.md)). |
| **H08–H12 — Subscriptions & Scale** | `H08` unit-based subscriptions (`SUB-001`–`SUB-008`) & common 6-hour commercial recovery; `H09` Stripe billing (`SUB-009`); `H10` independent release scheduling; `H11` Trial idle suspension/wake; `H12` paid pilot & 100-operator qualification. | **`SUB-001`–`SUB-003` implemented & locally verified** (hosted qualification pending); `SUB-004`–`SUB-008` and `H09–H12` remain gated on the 4-week Pilot 0 repeat-use evaluation. |
| **Portal Follow-Up** | `PORTAL-001/002` and `PAY-001/002` authorization, payment and browser gates. [FIN-009](../../modules/late-fees.md) supplies the GA Finance contract. | **Not established** |

---

## Pilot 0 Live Launch-Day Gates (`H06.10` — 6/6 Complete)

All six live GCP launch-day gates passed on `epm-h02-host` (`epmdemo.xyz`) with 47/47 H06 code-review findings closed:

1. **Owner & Economics Baseline:** [PILOT_0_COST_AND_OPS_WORKSHEET.md](reports/PILOT_0_COST_AND_OPS_WORKSHEET.md) (`DC Technology`, `dctech92130@gmail.com`, GCP credits expiry `January 22, 2027`, baseline estimate `~$56–$62/mo` vs `$250/mo` ceiling).
2. **Immutable Production OCI Images & Zero-Checkout 6-Store Proof:** [HOSTED_MVP_H06_10_DOCKER_LINUX_IMAGE_SCHEMA.json](reports/HOSTED_MVP_H06_10_DOCKER_LINUX_IMAGE_SCHEMA.json) (`epm-pilot0-admin:h0610`, `epm-pilot0-operator:h0610`, `host-agent.tar.gz`).
3. **Live GCP Observability, Alerts, Budget & Ops Agent:** [HOSTED_MVP_H06_10_LIVE_OBSERVABILITY.json](reports/HOSTED_MVP_H06_10_LIVE_OBSERVABILITY.json) (channel `10994584444383148615`, 7/7 alert policies, 3 log-based metrics, uptime check, `$250/mo` budget, Ops Agent active).
4. **Live GCP 17-Case `recovery.json` + Live R2/Cloud KMS Proof:** [HOSTED_MVP_H06_10_GCP_RECOVERY_17.json](reports/HOSTED_MVP_H06_10_GCP_RECOVERY_17.json) + [HOSTED_MVP_H06_6_LIVE_R2_KMS_RECOVERY.json](reports/HOSTED_MVP_H06_6_LIVE_R2_KMS_RECOVERY.json) + [HOSTED_MVP_H05_9_RECOVERY_SIZING.json](reports/HOSTED_MVP_H05_9_RECOVERY_SIZING.json).
5. **Live Deployed 4-Browser Positive `identity_handoff.json`:** [HOSTED_MVP_H06_10_DEPLOYED_BROWSER_IDENTITY.json](reports/HOSTED_MVP_H06_10_DEPLOYED_BROWSER_IDENTITY.json) (Google + TOTP MFA on `admin.epmdemo.xyz` & `login.epmdemo.xyz`, logout revocation, uninvited denial).
6. **Live GCP Linux 9-Case `operations_economics.json`:** [HOSTED_MVP_H06_10_GCP_OPERATIONS_ECONOMICS.json](reports/HOSTED_MVP_H06_10_GCP_OPERATIONS_ECONOMICS.json) + [HOSTED_MVP_H04_9_FREE_SIZING.json](reports/HOSTED_MVP_H04_9_FREE_SIZING.json).

---

## Remaining Gates Before General Pilot 0 Expansion

| Gate | Required Result | Status |
| --- | --- | --- |
| **Pilot 0 4-Week Demand Gate** | `>= 5` genuine invited Free operators, `>= 3` weekly recurring users for 4 consecutive weeks, 0 unresolved critical isolation/data-loss defects, verified nightly backup + live restore drill, gross spend `<= $250/mo` before credits. | **In progress** (tracked in [PILOT_0_COST_AND_OPS_WORKSHEET.md](reports/PILOT_0_COST_AND_OPS_WORKSHEET.md)) |
| **H07 Pilot 0 Canary & live email** | Complete the first canary qualification by passing `SMOKE-01`–`SMOKE-05` on `demo-a.stedana.com` and qualifying transactional email before enabling live delivery. | Open (`demo-a` provisioned/claimed 2026-12-24; live smoke & transactional email pending). See [H07 qualification status](../design/mvp/h07-8-checkpoint.md) and [remaining rollout gates](../../active/h07-8-qualification.md). |
| **STORAGE-001 Live Worker & GCP Rollout** | Deploy Cloudflare Create-Only Evidence Worker, pass `qualify_storage_001_1_live.py`, `qualify_r2_sqlite_v1.py`, and `qualify_export_spool.py` on GCP, and verify live R2 evidence backup/restore/GC. | Implemented & locally verified; live GCP/Worker rollout pending. |
| **Unit Subscriptions & Commercial Recovery (`H08`)** | Hosted qualification of `SUB-001`–`SUB-003` (unit policy, reporting, transactional capacity & restore overage), `SUB-004`–`SUB-008` commercial admin/operator flows, verified export, and common 6-hour commercial recovery (4 intraday + 7 nightly points) over flat `r2-sqlite-v1` sizing. | `SUB-001`–`SUB-003` locally verified; hosted qualification & `SUB-004`–`SUB-008` pending. |
| **Stripe Billing (`H09`)** | Verified webhook inbox, confirmed payment before paid benefits, prorated upgrades, scheduled downgrade/cancel, 7-day renewal grace (`SUB-009`). | Not established |
| **Independent Releases (`H10`)** | Canary/bounded batches, per-operator update window/timezone/deferral, forward-only schema evolution without recreating Pilot 0 stores. | Not established |
| **Trial Idle Suspension & Wake (`H11`)** | All-device activity tracking, polling-free idle detection (~15 min), deduplicated gateway wake, safe waking UX for trials and expired runtime archival. | Not established |
| **Paid Pilot & 100-Operator Scale (`H12`)** | Google OAuth Production verification, `>= 1` informed paid subscriber, ~20 active of 100 burst/cost qualification within `$300/mo` gross target. | Not established |

Apply the [design validation matrix](../design/mvp/validation.md#required-validation-matrix) across every future gate. Keep secrets and customer data outside all reports.
