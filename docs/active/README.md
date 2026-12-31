# Active designs and remaining work

This index lists active designs, open rollout gates, and remaining planned work. The [backlog](../FEATURE_BACKLOG.md) is authoritative for status and dependencies. Shipped operator workflows are documented directly in the [module guides](../modules/finance.md), [UI guides](../ui/operator-experience.md), and [operator manual](../../manual/README.md).

Start with the [accepted AI architecture](ai/README.md), [phased delivery gates](ai/delivery-plan.md) and [decision log](ai/decisions.md). These are designs, not deployed capabilities. The separate [SUB-011 continuity reader](SUB-011_DESIGN.md) is future work.

## Immediate hosted and portal delivery

[Subscription design](../hosting/design/mvp/workspace-subscriptions.md) · `SUB-001`–`SUB-003` foundation implemented & locally verified ([hosted qualification pending](h07-8-qualification.md)); `SUB-004`–`SUB-011` planned.

- [H07 remaining production rollout gates](h07-8-qualification.md) — `H07` is deployed on both `epm-h07-candidate` (`epmdemo.xyz`) and Pilot 0 (`epm-h02-host`, `stedana.com`, zero-op redeployed & `demo-a` provisioned/claimed 2026-12-24); live `SMOKE-01`–`SMOKE-05` canary verification, live transactional email qualification, 4-week repeat-use decision, and off-host restore/rollback drill remain open (see [H07 Qualification & Candidate Status](../hosting/design/mvp/h07-8-checkpoint.md)).
- [STORAGE-001 R2 evidence storage](../hosting/design/mvp/r2-evidence-storage.md) ([checkpoint](../hosting/design/mvp/storage-001-checkpoint.md)) — `STORAGE-001.1`–`STORAGE-001.5` implemented and locally verified; live Cloudflare Create-Only Evidence Worker + GCP disposable-bucket & `r2-sqlite-v1` rollout pending.
- [Hosted Live Architecture](../hosting/ARCHITECTURE.md) and [database schema master](../database/overview.md): live hosted architecture, 6-store schema, and accepted decisions.
- [HOSTED-001 ordered slices](../hosting/design/mvp/delivery-plan.md#implementation-slices): Pilot 0 (`H01–H06`) is LIVE / GO; `H07` is deployed (live smoke & email pending); `STORAGE-001` & `SUB-001`–`SUB-003` are locally verified; remaining `H08` (`SUB-004`–`SUB-008`) and `H09–H12` stay gated on the 4-week Pilot 0 repeat-use evaluation.
- [Hosted Operator Post-Deployment Smoke Tests Design](HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md): mandatory 5-check, self-cleaning Operator workflow smoke gate (`SMOKE-01`..`SMOKE-05`) run after every hosted deployment.
- [PORTAL-001/002 plan](PORTALS_IMPLEMENTATION_PLAN.md): tenant/owner workflows using the delivered Finance late-fee source contract.
- [PAY-001](PAY-001_DESIGN.md): accepted hosted premium tenant rent-payment design (tenant/operator UI, identity/entitlement, processor qualification, Finance extensions, lifecycle/recovery, nine ordered slices; design only).
- [SEC-002 Multi-User Role-Based Workspace Access](SEC-002_DESIGN.md): **Completed (Slices 1–6 Approved, 0 open / 0 regressed)** (2026-12-30; Phase 0 Design Approved `16/16` resolved; Slices 1–6 implemented, locally verified via live multi-user Playwright E2E & pytest, and Approved by independent Review; current Pilot cap 1, target 2 at onboarding S1 after hosted qualification) for hosted portfolio teams (`Primary`, `Administrator`, `Editor`, `Reader`), two-step Primary transfer, immediate revocation, `max_members` policy caps, per-member audit/state, and UI/acceptance across 6 cohesive slices.

## Active operator & reporting proposals

- [DATA-004 workspace CSV export](DATA-004_DESIGN.md) and [CSV contract](DATA-004_CSV_CONTRACT.md) — Full records implemented and independently approved through B4. See the [qualification checkpoint](DATA-004_CHECKPOINT.md) for review results and rollout checks.

Each functional backlog includes its own UI and browser acceptance. Completed mobile/tablet UI work (`UI-MOBILE-001`–`UI-MOBILE-003`) is documented directly in [operator-experience.md](../ui/operator-experience.md) and [frontend-architecture.md](../ui/frontend-architecture.md); product feedback & invite forms are documented in [google-forms-setup.md](../hosting/operations/google-forms-setup.md).

- [Operator tablet experience improvements (`UI-TABLET-001`)](OPERATOR_TABLET_EXPERIENCE_IMPROVEMENTS_DESIGN.md) ([checkpoint](OPERATOR_TABLET_EXPERIENCE_IMPROVEMENTS_CHECKPOINT.md)): **Completed (Slices 1–4 Approved, 0 open / 0 regressed)** — 4-slice delivery upgrading the `768px–1199px` tablet experience with a unified compact top bar, accessible overlay drawer (`inert` + swipe-left + `hover: hover` tooltip gating + safe-area insets), `@container workspace` adaptive detail/form/quote layouts, tablet table scroll hints & definite `<= 34%` sticky-column caps, sticky tablet field inspection walkthrough bar & full-page `StickyActionBar`, touch-ready viewport-clamped `DisclosureHelp`, orientation/container-aware tablet Home split, balanced filter grids, and Admin/Central tablet polish.
- [Owner accounting · ordered delivery and release gates](owner-accounting/README.md). Planned [foundation](owner-accounting/OWNER-007_DESIGN.md), [fees](owner-accounting/OWNER-005_DESIGN.md), [disbursements](owner-accounting/OWNER-002_DESIGN.md) and [statements](owner-accounting/OWNER-001_DESIGN.md). See [invariants](owner-accounting/FINANCIAL_INVARIANTS.md) and [qualification](owner-accounting/QUALIFICATION_SCENARIOS.md). [Current Money reports](../modules/finance.md#reporting-semantics) remain delivered.

## Proposed domain and integration changes

These retain their domain contracts. Stedana is **hosted-first** (December 11, 2026; see [system boundaries](ai/architecture.md)): HOSTED-001 and the portals above have immediate priority; other statuses/dependencies remain in the backlog. Local-first transport, file-bridge, and local-installation assumptions in October 2026 designs are superseded for production; any feature requires explicit hosted actor, secret/storage, source-fence, and recovery qualification before availability there. Imports remain all-tier when delivered. Older baseline observations are design-time context.

- [Shared notification service and delivery plan](NOTIFY-001_DESIGN.md) and [automated rent notices](RENT_NOTICES_DESIGN.md) cover planned paid hosted delivery and lease workflows.
- [Hosted onboarding and implementation sequence](onboarding/README.md) · [001 portfolio and assistance](onboarding/ONBOARD-001_DESIGN.md) · [002 tenancies and rent](onboarding/ONBOARD-002_DESIGN.md) · [003 financial cutover](onboarding/ONBOARD-003_DESIGN.md).
- [HOA-001](HOA-001_DESIGN.md).
- [HOA-002](HOA-002_DESIGN.md).
- [INGEST-002](INGEST-002_DESIGN.md).
- [LEGAL-001](LEGAL-001_DESIGN.md).
- [AI-DRAFT-001](AI-DRAFT-001_DESIGN.md): contextual draft from an EPM-invoked model, without assistant pairing.
- [Managed intake and lifecycle](ai/maintenance-intake.md), [lease intelligence](ai/document-intelligence.md), [owner updates](ai/owner-narratives.md) and [future external interoperability](ai/external-agents.md).
- [OBS-001](OBS-001_DESIGN.md): local diagnostics and opt-in usage aggregation (hosted operational observability is owned by HOSTED-001).

[Universal Reader](../research/universal-reader/README.md) is suspended research. [Onboarding](onboarding/README.md) supersedes the standalone spreadsheet designs.

## Open validation & revalidation follow-ups

- [UI interaction test remediation (2026-12-26)](INTERACTION_TEST_REMEDIATION_2026-12-26.md): prioritized 3-batch remediation plan from the [2026-12-26 live hosted test report](../ui/live-interaction-test-results-2026-12-26.md) on `https://demo-a.epmdemo.xyz/` (verifies prior `2026-12-22` fixes live and tracks 1 Medium + 9 Low/minor remaining items).

Dashboard snapshots and independent cron remain conditional post-MVP work. The measured live-read gate skipped snapshot Slices 19–20; the [completed Dashboard design](../archive/designs/DASH-001_DESIGN_COMPLETED_2026-10-14.md#post-mvp-optional-independent-dashboard-snapshot-cron-job) retains the separate performance gate and worker/maintenance requirements for any future proposal.

Verify retained criteria against implementation and focused tests, update the current guide and backlog, then retire or archive the fulfilled design. Final UI acceptance and pending review findings remain explicit. Historical test counts do not establish a new test run.

## Historical hosted references

Earlier October 2026 hosted-demo proposals are superseded; use [HOSTED-001](../hosting/README.md) and the [Hosted MVP design](../hosting/design/HOSTED_MVP_DESIGN.md) for current hosting scope and status.
