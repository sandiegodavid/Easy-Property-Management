# Active designs and remaining work

[Local gateway remediation and verification](local-gateway-verification.md) · completed December 16, 2026.

This index lists active designs, operational gates, and remaining planned work. The [backlog](../FEATURE_BACKLOG.md) is authoritative for status and dependencies. Shipped operator workflows are documented directly in the [module guides](../modules/finance.md), [UI guides](../ui/operator-experience.md), and [operator manual](../../manual/README.md).

The [agent triage design](agent-triage-design.md) is the accepted direction for remaining assistant-related backlog. Its feature designs below own implementation details; the document does not describe shipped behavior.

## Immediate hosted and portal delivery

[Subscription design](../hosting/design/mvp/workspace-subscriptions.md) · Pilot foundation in order — [SUB-001 policy](SUB-001_DESIGN.md), [SUB-002 usage](SUB-002_DESIGN.md), [SUB-003 enforcement](SUB-003_DESIGN.md).

- [H07 remaining production rollout gates](h07-8-qualification.md) — deployed to `epm-h02-host` (`h07-20261220-r3`, live email disabled); Demo C was admitted with a fresh empty workspace, but `SMOKE-01`–`SMOKE-05` were skipped and remain unverified (see [H07 Qualification & Candidate Status](../hosting/design/mvp/h07-8-checkpoint.md)).

- [Hosted Live Architecture](../hosting/ARCHITECTURE.md) and [database schema master](../database/overview.md): delivered Pilot 0 (`H01–H06`) architecture, 6-store schema, and accepted decisions.
- [HOSTED-001 ordered slices](../hosting/design/mvp/delivery-plan.md#implementation-slices): Pilot 0 (`H01–H06`) is LIVE / GO; H07 is deployed with its live canary smoke gate still pending; `H08–H12` remain planned pending the 4-week Pilot 0 repeat-use evaluation.
- [Hosted Operator Post-Deployment Smoke Tests Design](HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md): mandatory 5-check, self-cleaning Operator workflow smoke gate (`SMOKE-01`..`SMOKE-05`) run after every hosted deployment.
- [Module-Scoped Integrity & Support-Approved Remediation Design](MODULE_SCOPED_INTEGRITY_AND_SUPPORT_REMEDIATION_DESIGN.md): accepted design for strict Tier 1 (DDL-only) vs. Tier 2 (per-module data/command) validation, safety-tiered read-only vs. blocked module isolation, Admin-only MFA/Host-Agent-relay remediation with mandatory pre-fix backup, local single-operator workflow, and Operator/Admin UI.
- [Shared Command-History Redesign & Real Phase 1–3 Migration](COMMAND_HISTORY_REDESIGN.md): delivered (2026-12-09) — fixed all P0/P1 defects in `app/platform/command_history/`, introduced `ReceiptAdapter` and write-time `SpecAuditScope` enforcement, migrated all 9 Phase 2–3 modules with zero DDL changes, and rewrote [docs/platform/command-history.md](../platform/command-history.md).
- [Full Codebase Review Plan](FULL_CODEBASE_REVIEW_PLAN.md): risk-ordered, 7-wave full-codebase audit plan (Phase 0 automated baseline + Waves 1–7 covering security/hosted, persistence/platform, finance, leasing/evidence, operations, frontend, and deploy/scripts/tests) producing plain-text findings in `docs/pending_code_review_comments/`.
- [Module complexity remediation plan](MODULE_COMPLEXITY_REMEDIATION_PLAN.md) — **Complete** (2026-12-13): [Batch 1](MODULE_COMPLEXITY_BATCH_1_CHECKPOINT.md), [Batch 2](MODULE_COMPLEXITY_BATCH_2_CHECKPOINT.md), [Batch 3](MODULE_COMPLEXITY_BATCH_3_CHECKPOINT.md), [Batch 4](MODULE_COMPLEXITY_BATCH_4_CHECKPOINT.md), and [Batch 5](MODULE_COMPLEXITY_BATCH_5_CHECKPOINT.md) complete; 0 of the [original 768 warnings](MODULE_COMPLEXITY_INVENTORY.md) remain, and `scripts/check_module_complexity.py` enforces the four-rule zero-tolerance gate.
- [Full Codebase Unused-Code Review & Cleanup Plan](UNUSED_CODE_CLEANUP_PLAN.md) — **Complete (approved scope)** (2026-12-14): Phase A (Waves 0–6) and Phase B (Slices 1–5 for Tier 1, L1–L4, T1–T4) complete; see [Phase B response](../pending_code_review_comments/UNUSED_CODE_2026-12-14_MASTER_SUMMARY_REVIEW_RESPONSE.txt) and [Retained & Held Findings](../pending_code_review_comments/UNUSED_CODE_2026-12-14_RETAINED_FINDINGS.txt).
- [PORTAL-001/002 plan](PORTALS_IMPLEMENTATION_PLAN.md): tenant/owner workflows using the delivered Finance late-fee source contract.
- [PAY-001](PAY-001_DESIGN.md): qualified payment engine reused by the tenant portal; operator subscriptions are owned by HOSTED-001.
- [SEC-002 Multi-User Role-Based Workspace Access](SEC-002_DESIGN.md): proposed design (2026-12-24) for hosted multi-user portfolio teams (`Primary`, `Administrator`, `Editor`, `Reader`), two-step Primary transfer, immediate revocation, `max_members` policy caps, per-member audit/state, and UI/acceptance — scheduled after `H07`, `SUB-001`–`SUB-004`, and `STORAGE-001` (independent of portals).

## Active operator & reporting proposals

Each functional backlog includes its own UI and browser acceptance. The former UI-002/003/004 plans are archived as superseded allocation history, not separate delivery gates.

- [Operator product feedback](OPERATOR_FEEDBACK_DESIGN.md): in-app product feedback form, private Google Sheets intake, and email alerts (awaiting deployment/provisioning configuration).
- [Money snapshot, Reports, and OWNER-005](OWNER-005_AND_MONEY_REPORTS_DESIGN.md): delivered Home/Reports foundation plus the planned `OWNER-005` management fee collection workflows.

## Proposed domain and integration changes

These retain their domain contracts. Stedana is **hosted-first** (December 11, 2026; see [agent triage addendum](agent-triage-design.md#15-hosted-first-addendum-2026-12-11)): HOSTED-001 and the portals above have immediate priority; other statuses/dependencies remain in the backlog. Local-first transport, file-bridge, and local-installation assumptions in October 2026 designs are superseded for production; any feature requires explicit hosted actor, secret/storage, source-fence, and recovery qualification before availability there. Imports remain all-tier when delivered. Older baseline observations are design-time context.

- [PAY-001](PAY-001_DESIGN.md): accepted hosted premium tenant rent-payment design; tenant/operator UI, identity and entitlement, processor qualification, Finance extensions, lifecycle/recovery and nine ordered slices. Design only.
- [Shared notification service and delivery plan](NOTIFY-001_DESIGN.md) and [automated rent notices](RENT_NOTICES_DESIGN.md) cover planned paid hosted delivery and lease workflows.
- [DATA-002](DATA-002_DESIGN.md).
- [DATA-003](DATA-003_DESIGN.md).
- [HOA-001](HOA-001_DESIGN.md).
- [HOA-002](HOA-002_DESIGN.md).
- [INGEST-002](INGEST-002_DESIGN.md).
- [LEGAL-001](LEGAL-001_DESIGN.md).
- [AI-DRAFT-001](AI-DRAFT-001_DESIGN.md): contextual draft from an EPM-invoked model, without assistant pairing.
- [ASST-001](ASST-001_DESIGN.md): shared connected-assistant technical design and included UI (external-agent interoperability contract; hosted-first note added).
- [MCP-001](MCP-001_DESIGN.md): local MCP transport (demoted to dev/showcase under hosted-first; product MCP would be a remote Streamable HTTP gateway).
- [ASST-FILE-001](ASST-FILE-001_DESIGN.md): proposed file transport (demoted to local/demo intake channel under hosted-first).
- [ASST-INTAKE-001](ASST-INTAKE-001_DESIGN.md): scheduled source discovery and proposal admission (superseded in part by hosted-first native intake; proposal/ack semantics remain).
- [OBS-001](OBS-001_DESIGN.md): local diagnostics and opt-in usage aggregation (hosted operational observability is owned by HOSTED-001).

Universal Reader has a [UR-001 baseline technical design](UR-001_DESIGN.md), with seven implementation slices and twelve proposed decisions, supported by [research](../research/universal-reader/UNIVERSAL_READER_RESEARCH.md); its parallel work does not replace DATA scopes/dependencies. See [backlog](../FEATURE_BACKLOG.md) for all undesigned/planned features and hard dependencies.

## Completing active work

- [Demo A UI interaction revalidation (2026-12-24)](INTERACTION_TEST_REVALIDATION_2026-12-24.md): targeted regression recheck; the full workflow baseline and prior defect reproductions remain in the [2026-12-22 report](../ui/live-interaction-test-results-2026-12-22.md), while this follow-up tracks current deltas and remaining coverage.
- [UI interaction test remediation (2026-12-22)](INTERACTION_TEST_REMEDIATION_2026-12-22.md): prioritized 4-batch remediation plan covering all confirmed defects, product gaps, CSP/autosave/routing bugs, copy/formatting issues, and test-plan drift from the live hosted Pilot 0 pass on `https://demo-a.epmdemo.xyz/`. Results are in [the 2026-12-22 test report](../ui/live-interaction-test-results-2026-12-22.md).
- [UI interaction test remediation (2026-12-14)](INTERACTION_TEST_REMEDIATION_2026-12-14.md): **Batches 1–4 implemented (2026-12-15)** — all confirmed blockers, crashes, hosted recovery/session gaps, UI/routing defects, and plan discrepancies from the 2026-12-14 local Docker pass are fixed and unit/lint/typecheck verified (pending live Docker re-pass for `MT-02`–`MT-04` and `S-06`). Results are in [the 2026-12-14 test report](../ui/interaction-test-results-2026-12-14.md).
- [UI interaction test follow-up (2026-12-13)](INTERACTION_TEST_FOLLOW_UP_2026-12-13.md): completes the partial local hosted interaction pass and tracks remaining route, branch, observability, and cleanup checks. Results are in [the test report](../ui/interaction-test-results-2026-12-13.md).
- [Local Docker hosted fault & state testing harness](LOCAL_DOCKER_HOSTED_FAULT_TESTING_DESIGN.md): **Implemented (2026-12-14)** — local-test-only control surface (`local-test/`) to deterministically test `G-07`, `G-10`, `G-11`, `S-05`/`S-06`, `S-01`, and path-/query-scoped pagination end-to-end on local Docker without touching production code.

Dashboard snapshots and independent cron remain conditional post-MVP work. The measured live-read gate skipped snapshot Slices 19–20; the [completed Dashboard design](../archive/designs/DASH-001_DESIGN_COMPLETED_2026-10-14.md#post-mvp-optional-independent-dashboard-snapshot-cron-job) retains the separate performance gate and worker/maintenance requirements for any future proposal.

Verify retained criteria against implementation and focused tests, update the current guide and backlog, then retire or archive the fulfilled design. Final UI acceptance and pending review findings remain explicit. Historical test counts do not establish a new test run.

## Historical hosted references

Earlier October 2026 hosted-demo proposals are superseded; use [HOSTED-001](../hosting/README.md) and the [Hosted MVP design](../hosting/design/HOSTED_MVP_DESIGN.md) for current hosting scope and status.
