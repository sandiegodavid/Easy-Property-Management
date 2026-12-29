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
- [`epm-ctl` Declarative Host Release & Configuration Reconciler Design](EPM_CTL_DECLARATIVE_HOST_RECONCILER_DESIGN.md): 4-PR design (2026-12-25; **PR 1–PR 4 complete & review-verified**) replacing imperative rollout/redeploy bash wizards with per-host JSON inventories, an atomic `/etc/epm/current-release.json` pointer, Artifact Registry builds, versioned `/opt/epm/releases/<tag>` symlinks, and an idempotent `epm-ctl` (`inspect`/`plan`/`apply`/`verify`/`rollback`/`cleanup`) reconciler with enforced backup-before-restart and `SMOKE-01`–`05` gates.
- [Admin Portal Operator Release Visibility Design](ADMIN_OPERATOR_RELEASE_VISIBILITY_DESIGN.md): **Complete & review-verified** (2026-12-29; Design + Slices 1–3 approved with `0 open, 0 regressed`) — surfaces human-readable desired/observed operator release tags, short digests, and deployment state in `hosted_admin` API, syncs `component_deployments` on `epm-ctl apply`/`rollback`/catch-up, and displays release status in the Admin portal Operators table and detail card.
- [Module-Scoped Integrity & Support-Approved Remediation Design](MODULE_SCOPED_INTEGRITY_AND_SUPPORT_REMEDIATION_DESIGN.md): Slices 1–6 implemented & verified (Tier 1 DDL-only vs. Tier 2 per-module isolation, Admin MFA/Host-Agent-relay remediation, local backup-first repair, Operator/Admin UI, and greenfield Slice 6 `operator_recovery_records` `'quarantined'` status + `operator.reconcile_or_quarantine_recovery_record` remediation action).
- [PORTAL-001/002 plan](PORTALS_IMPLEMENTATION_PLAN.md): tenant/owner workflows using the delivered Finance late-fee source contract.
- [PAY-001](PAY-001_DESIGN.md): accepted hosted premium tenant rent-payment design (tenant/operator UI, identity/entitlement, processor qualification, Finance extensions, lifecycle/recovery, nine ordered slices; design only).
- [SEC-002 Multi-User Role-Based Workspace Access](SEC-002_DESIGN.md): proposed design (2026-12-24; DDL and implementation deferred) for hosted portfolio teams (`Primary`, `Administrator`, `Editor`, `Reader`), two-step Primary transfer, immediate revocation, `max_members` policy caps, per-member audit/state, and UI/acceptance — scheduled after `H07`, `SUB-001`–`SUB-004`, and `STORAGE-001` (independent of portals).

## Active operator & reporting proposals

Each functional backlog includes its own UI and browser acceptance. The former UI-002/003/004 plans are archived as superseded allocation history, not separate delivery gates.

- [Operator product feedback](OPERATOR_FEEDBACK_DESIGN.md): in-app product feedback form, private Google Sheets intake, and email alerts (code implemented; awaiting live hosted deployment/sheet configuration).
- [Money snapshot, Reports, and OWNER-005](OWNER-005_AND_MONEY_REPORTS_DESIGN.md): delivered Home/Reports foundation plus the planned `OWNER-005` management fee collection workflows.
- [Operator mobile & tablet UI (`UI-MOBILE-001`)](OPERATOR_MOBILE_TABLET_UI_DESIGN.md) ([checkpoint](OPERATOR_MOBILE_TABLET_UI_CHECKPOINT.md)): **Complete** (Slices 1–6 implemented, Playwright-verified, and independently review-approved with zero regressions) — full-parity mobile (`< 768px`) and tablet (`768px–1199px`) Operator layouts, shared `packages/ui` primitives (`useFormFactor`, `BottomSheet`, `StickyActionBar`, `FilterBarSheet`, `ResponsiveTable`, upgraded `DisclosureRow`) for future Tenant/Owner portals, hosted chrome context bridge, single-form filter sheets, shared field camera upload + HEIC/recovery rules, and WCAG 2.2 AA Playwright device-matrix verification.
- [Operator mobile UX ergonomics & information density polish (`UI-MOBILE-002`)](OPERATOR_MOBILE_UX_POLISH_DESIGN.md) ([checkpoint](OPERATOR_MOBILE_UX_POLISH_CHECKPOINT.md)): **Complete** (Slices 1–2 implemented & Playwright-verified) — bounded 6-item mobile Home preview + section quick-jump strip, streamlined mobile Home header, 3-column Rent KPI row & deduplicated `Urgent` badges, stacked mobile Provider quote comparison cards, quiet `None recorded.` empty states, compact 2-column Issue facts, and uniform `>= 44px` `.button-link` detail section headers.
- [Operator mobile experience deep improvements (`UI-MOBILE-003`)](OPERATOR_MOBILE_EXPERIENCE_DEEP_IMPROVEMENTS_DESIGN.md) ([checkpoint](OPERATOR_MOBILE_EXPERIENCE_DEEP_IMPROVEMENTS_CHECKPOINT.md)): **Complete** (Design & Slices 1–4 implemented, Playwright-verified, and independently review-approved with zero open or regressed findings) — sheet scroll-chaining isolation & guarded drag-dismiss, dynamic viewport units & mobile `<dialog>` ergonomics, direct-element `ScrollStrip` active-tab auto-scroll & edge cues, mobile-ready Central sign-in, 6 stacked mobile detail/report tables (preserving ARIA table roles & print layout) + sticky-column width cap, fixed multi-unit overview grid & `.page-as-of` alignment, SC 2.4.11-budgeted sticky field inspection walkthrough progress/room pills, mobile keyboard `inputMode`/`enterKeyHint` precision, Home collection `<FilterBarSheet>` + touch pagination, Search match-count jump strip, Recovery action hierarchy, universal `/parties` tap-to-call, and capability-filtered live Settings mobile bottom-bar preview.

## Proposed domain and integration changes

These retain their domain contracts. Stedana is **hosted-first** (December 11, 2026; see [system boundaries](ai/architecture.md)): HOSTED-001 and the portals above have immediate priority; other statuses/dependencies remain in the backlog. Local-first transport, file-bridge, and local-installation assumptions in October 2026 designs are superseded for production; any feature requires explicit hosted actor, secret/storage, source-fence, and recovery qualification before availability there. Imports remain all-tier when delivered. Older baseline observations are design-time context.

- [Shared notification service and delivery plan](NOTIFY-001_DESIGN.md) and [automated rent notices](RENT_NOTICES_DESIGN.md) cover planned paid hosted delivery and lease workflows.
- [DATA-002](DATA-002_DESIGN.md).
- [DATA-003](DATA-003_DESIGN.md).
- [HOA-001](HOA-001_DESIGN.md).
- [HOA-002](HOA-002_DESIGN.md).
- [INGEST-002](INGEST-002_DESIGN.md).
- [LEGAL-001](LEGAL-001_DESIGN.md).
- [AI-DRAFT-001](AI-DRAFT-001_DESIGN.md): contextual draft from an EPM-invoked model, without assistant pairing.
- [Managed intake and lifecycle](ai/maintenance-intake.md), [lease intelligence](ai/document-intelligence.md), [owner updates](ai/owner-narratives.md) and [future external interoperability](ai/external-agents.md).
- [OBS-001](OBS-001_DESIGN.md): local diagnostics and opt-in usage aggregation (hosted operational observability is owned by HOSTED-001).

Universal Reader has a [UR-001 baseline technical design](UR-001_DESIGN.md), with seven implementation slices and twelve proposed decisions, supported by [research](../research/universal-reader/UNIVERSAL_READER_RESEARCH.md); its parallel work does not replace DATA scopes/dependencies. See [backlog](../FEATURE_BACKLOG.md) for all undesigned/planned features and hard dependencies.

## Open validation & revalidation follow-ups

- [UI interaction test remediation (2026-12-26)](INTERACTION_TEST_REMEDIATION_2026-12-26.md): prioritized 3-batch remediation plan from the [2026-12-26 live hosted test report](../ui/live-interaction-test-results-2026-12-26.md) on `https://demo-a.epmdemo.xyz/` (verifies nearly all `2026-12-22` fixes live and tracks 1 Medium + 9 Low/minor remaining items).
- [UI interaction test remediation (2026-12-22)](INTERACTION_TEST_REMEDIATION_2026-12-22.md): prioritized 4-batch remediation plan from the [2026-12-22 live hosted test report](../ui/live-interaction-test-results-2026-12-22.md); Batches 1–4 landed in `e7ae0391` and were revalidated on `https://demo-a.epmdemo.xyz/` on `2026-12-26` (residual items `T-05-D1`, `M-07-D1` blank payers, and `P2-TK-04-D1` carried forward above).

Dashboard snapshots and independent cron remain conditional post-MVP work. The measured live-read gate skipped snapshot Slices 19–20; the [completed Dashboard design](../archive/designs/DASH-001_DESIGN_COMPLETED_2026-10-14.md#post-mvp-optional-independent-dashboard-snapshot-cron-job) retains the separate performance gate and worker/maintenance requirements for any future proposal.

Verify retained criteria against implementation and focused tests, update the current guide and backlog, then retire or archive the fulfilled design. Final UI acceptance and pending review findings remain explicit. Historical test counts do not establish a new test run.

## Historical hosted references

Earlier October 2026 hosted-demo proposals are superseded; use [HOSTED-001](../hosting/README.md) and the [Hosted MVP design](../hosting/design/HOSTED_MVP_DESIGN.md) for current hosting scope and status.
