# Sequencing, release gates and stopping points

[Backlog](../../FEATURE_BACKLOG.md#managed-ai-delivery) · [Release qualification](evaluation-and-release.md) · [Questions for pilots](pilot-questions.md)

**Design accepted. No implementation started by this plan.** Phase 0 is the first commitment to consider when engineering resumes. Preserve existing hosting priorities. A session is three focused hours including implementation, tests, integration, documentation and operational preparation. Estimates are planning ranges, not staffing promises. The shared foundation is counted once. Component ranges from earlier explorations are not additional.

| Phase | Increment | Cumulative | Demonstration and exit gate |
|---|---:|---:|---|
| 0 · synthetic experiment | 6–10 | 6–10 | Synthetic emails, draft rubric, two-provider comparison, PII and injection experiments, cost observations and Gmail eligibility inquiry. Stop with a reproducible report if useful quality or safe egress is implausible |
| 1 · contextual draft | 15–23 | 21–33 | Hosted recovery, gateway, disclosures, metering, release gates, Admin incidents and a usable issue draft. Require offline and live qualification, audited manual use and safe outage behavior |
| 2 · manual triage | 17–28 | 38–61 | Durable work, manual evidence, matching, multi-problem review, Home, corrections and urgent attention. Prove one effect per item, receipt recovery, no lost attention and tested privacy |
| 3 · one automatic channel | 20–33 | 58–94 | Direct Gmail if eligible or independently qualified forwarding. Prove grant expiry, coverage limits, recovery, keep-warm capacity and viable recurring cost before promising monitoring |
| 4 · essential follow-through | 12–20 | 70–114 | L1 contextual chase and deterministic targets, L2 provider responses, repeated follow-ups, appointments and tenant confirmation. Verify fewer stalls and less effort against manual work |
| 5 · lease intelligence | 44–75 | 114–189 | D1–D8 below. Require cited answers, privacy and discrepancy review with no implicit financial effects |
| 6 · advanced accountability | 28–49 | 142–238 | L3 authority and quote review, L4 verification and invoice checks, L5 recipient-safe chronology. Validate manual controls and traceability independently of AI |

**First useful pilot** combines message → reviewed issue, pending response → draft, and retained evidence → decision history. Phase 4 can follow phase 2 without an automatic channel. After phase 1 use observed pain to select one major stream. Lease work can precede intake if justified. Accelerate authoritative reporting prerequisites first if owner communications dominate. No dependency on owner narratives, MCP or photos.

D1 digital PDF intake and extraction → D2 clickable citations and Lease draft → D3 approved structured answers → D4 cited full context → D5 discrepancies → D6 effective amendments → D7 local OCR → D8 retrieval experiment. D1 is internal until D2 review is safe. Gate each subrelease on its own evaluation. Explicitly block definitive unsupported bundles before D6 and unreadable pages before D7. D8 does not authorize production retrieval.

**Conditional additions** [photos](maintenance-lifecycle.md) 10–18, [owner narratives](owner-narratives.md) 8–15 and [remote MCP](external-agents.md) 23–40 total 183–311 sessions including phases 0–6 (549–933 hours). Core through phase 6 is 426–714 hours. At one session weekly this is a multi-year portfolio. Excludes assessment lead time and fees, customer recruitment, reporting prerequisites, later document types, production retrieval, substantial surprises and [read-only recovery](../SUB-011_DESIGN.md) (11–21 separate sessions). Reserve 20–30% of post-launch AI capacity for requalification, incidents, recertification and support. Review quarterly. Simplify or pause expansion when maintenance crowds out delivery.

## Release ladder

1. **Experimental** — synthetic only, including local demos. No customer data, spending or deployment authorization implied.
2. **Qualified pilot** — explicitly enrolled after applicable safety, privacy, service, restore, readiness and offline/live evaluation gates. Disposable workspaces remain synthetic. Reassess migrations and data protection before any durable customer records, even earlier than phase 2. Production-qualified phase 2 ends greenfield under [project lifecycle](../../PROJECT_LIFECYCLE.md).
3. **Limited availability** — validated pilot evidence, capacity and controlled expansion. Require measured unit economics before pricing.
4. **Generally available** — operational, commercial, privacy and support readiness plus ordinary hosted release checks. No release implies automatic activation.

## Product checkpoints

Count only decided proposals in acceptance. Report unchanged and unchanged-plus-minor rates, material corrections, decision coverage (decided/presented), abandoned items and oldest unresolved age. Amount, recipient, urgency, obligation, appointment or property changes are material. Separate preference, changed circumstances and factual errors. Compare active review, corrections, abandonment and end-to-end action time with comparable manual tasks. No raw keystrokes, screen captures or invented time savings.

| Capability | Minimum initial evidence | Continue / narrow or stop |
|---|---|---|
| Triage | 200 decided proposals across ≥3 workspaces | Target ≥80% usable and time saved. Below 60% after remediation, narrow or stop. Investigate misses separately |
| Drafts | 100 reviewed across ≥3 workspaces | Target ≥70% usable. Reconsider sustained usefulness or adoption below 40% |
| Lifecycle | 30 completed cases | Require fewer overdue obligations or measurable reduction in work without added review burden |
| Lease extraction | 50 authorized real documents across formats | Aim ≥90% without material correction. Below 75% after remediation, narrow formats or stop |
| Lease questions | 100 operator questions | Aim ≥90% useful and supported on answerable questions. Suspend on material unsafe claims |
| Owner narratives | Two cycles, multiple managers | ≥75% usable, ≥50% of participating managers use in both cycles, less work than deterministic summary, zero unsupported material claims |
| MCP | ≥3 requesting customers, concrete repeat uses, one qualified client | Defer without demand or viable authorization and support. Retire if repeat use fails |
| Photos | Qualified representative images and comparisons | Defer without safe clearance or useful observations beyond manual evidence |

Report workspace spread. Low sample counts are inconclusive. Middle results need investigation. Allow one bounded 3–5 session remediation cycle then reassess on fresh data. Safety failures require immediate containment regardless of usage. Compare automatic routes by verified coverage and support cost. No assessment quote or customer demand is assumed.

## Validation matrix for each affected slice

| Boundary | Required evidence |
|---|---|
| Happy and manual paths | End-to-end desktop/mobile operator workflow, Admin diagnostics, pause, unavailable provider, unfinished edits and recovery |
| Invalid combinations | Wrong workspace, owner, role, recipient, source, consent, stale revision, incompatible modality, malformed or malicious outputs, missing qualification |
| Retry and concurrency | Replay same key, changed reuse, competing devices, duplicate delivery, exhausted budgets, jitter and rate limits, stale worker after cancellation |
| Rollback | Fail between evidence admission, domain change, optional related effects, decision and receipt. No partial business effects. Recover charged attempts separately |
| Persistence | Current schema, constraints and indexes, valid and inconsistent retained data, runtime and offline validator parity, immutable history and staged payload expiry |
| Recovery | Crash before/after dispatch and approval, revoked grants, expired cursor, preserved deletion, missing evidence, restore fencing and no secrets or temporary payloads in backup |
| Query and host budget | Bounded pages and indexed due scans. Compare SQL counts on small and large workspaces. No per-row lookup or live DB fan-out from Admin. Measure contention, warm capacity, P95 and interactive starvation |
| Release and safety | Paired golden scores, incidents durably logged, manual fallbacks, synthetic canaries and mandatory hosted smoke gate |

### Required failure exercises

| Owner | Test and expected result |
|---|---|
| A1a–d | Run both hosted access paths through enrollment, direct saved links, pause and revoked membership. Deny probes and configuration writes. Recover only authorized original receipts |
| A1b and A2a | Logout with monitoring enabled permits scoped jobs. Revoke during processing or replace a worker and reject its commit. Reject missing service scope, exhausted storage and attempts to approve |
| A1b and A2a | Pause between gateway acceptance and transport. Cancel or restore with the same grant and prove zero old sends. If transport already began, settle once and discard stale results. Block an unprovable drain |
| A1b | Crash before send, after sending without a receipt and after staging before validation. Prove never-sent closure, uncertain charge and validation-only recovery respectively. Restart interactive and background work separately. Restore mixed definitions without retired adapters |
| A2b–A3 | Replay zero, one and two-item results, race source resolution and sibling decisions, expire staging before promotion and inspect backups and exports for temporary text. No duplicate drafts, charges or dropped warnings |
| A4–A6 | Verify property-local timers, isolated recipients and remaining repair exposure. Fail the second Lease link and recover a lost composite receipt. Confirm complete rollback or one complete result |
| AX3–4 | Disable discovery and read. Submit with an operator-issued target, race reuse, expire it and recover only the submitting grant's receipt |

Each implementation slice updates its owning plan, checkpoint, contracts, UI tests, operational guides and manual as applicable. DDL work includes database dictionaries and integrity audits. No code or schema change is part of this design.
