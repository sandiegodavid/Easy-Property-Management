# Active designs and remaining work

This index lists active designs and remaining work. The [backlog](../FEATURE_BACKLOG.md) is authoritative for status and dependencies.

The [agent triage design](agent-triage-design.md) is the accepted direction for remaining assistant-related backlog. Its feature designs below own implementation details; the document does not describe shipped behavior.

## Immediate hosted and portal delivery

- [Hosted Live Architecture](../hosting/ARCHITECTURE.md) and [database schema master](../database/overview.md): delivered Pilot 0 (`H01–H06`) architecture, 6-store schema, and accepted decisions.
- [HOSTED-001 ordered slices](../hosting/design/mvp/delivery-plan.md#implementation-slices): Pilot 0 (`H01–H06`) is LIVE / GO; `H07–H12` remain planned pending the 4-week Pilot 0 repeat-use evaluation.
- [Full Codebase Review Plan](FULL_CODEBASE_REVIEW_PLAN.md): completed end-to-end audit across all backend modules, frontend, database stores, deployment/infra, scripts, tests, and docs.
- [Full Codebase Remediation Plan](FULL_CODEBASE_REMEDIATION_PLAN.md): 3-batch remediation plan for all 18 confirmed findings from `FULL_CODEBASE_3db88c2c_REVIEW_COMMENTS.txt`.
- [Live UI Interaction Remediation Plan](LIVE_UI_INTERACTION_REMEDIATION_PLAN.md): 4-batch remediation plan for confirmed Phase 1 & Phase 2 findings from live testing `https://demo-a.epmdemo.xyz/` (`pilot0-20261124-review` / `5ed202f5`).
- [Fresh Demo A release remediation](DEMO_A_FRESH_RELEASE_REMEDIATION_2026-12-01.md) tracks the current-seed rollout and live test follow-up.
- [Demo A release qualification and UI remediation](DEMO_A_RELEASE_UI_REMEDIATION_2026-12-01.md) tracks the staged December 1 candidate, smoke failures, and new-release UI test gate.
- [Hosted Operator Post-Deployment Smoke Tests Design](HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md): implemented & verified 5-check, self-cleaning Operator workflow smoke gate (`SMOKE-01`..`SMOKE-05`) run after every hosted deployment.
- [Task Workflow UI Design](TASK_WORKFLOW_UI_DESIGN.md): proposed operator task navigation, `/tasks` workspace consolidation, streamlined task creation, and task detail reorganization (4 ordered slices).
- [Owner workflow audit follow-up](owner-workflow-audit-follow-up.md) covers ownership transfers, contact recovery, archive and restore, and contextual handoffs.
- [Provider workflow audit follow-up](provider-workflow-audit-follow-up.md) links [delivered improvements](provider-workflow-checkpoint.md) to the [December 6 audit](../ui/provider-workflow-test-results-2026-12-06.md).
- [Task workflow audit follow-up](task-workflow-audit-follow-up.md) links the [delivered improvements](task-workflow-checkpoint.md) to findings from the [December 6 verification](../ui/task-workflow-test-results-2026-12-06.md).
- [PORTAL-001/002 plan](PORTALS_IMPLEMENTATION_PLAN.md): tenant/owner workflows using the delivered Finance late-fee source contract.
- [PAY-001](PAY-001_DESIGN.md): qualified payment engine reused by the tenant portal; operator subscriptions are owned by HOSTED-001.

## Operator interface delivery

Each functional backlog includes its own UI and browser acceptance. DATA-002/003 own import; INGEST-002 owns issue review; ASST-001 owns shared assistant setup with MCP-001/ASST-FILE-001 transport diagnostics and ASST-INTAKE-001 source controls; AI-DRAFT-001 owns drafting; LEGAL-001 and HOA-001 own their post-MVP workflows. The former UI-002/003/004 plans are archived as superseded allocation history, not separate delivery gates.

- [Operator product feedback](OPERATOR_FEEDBACK_DESIGN.md) proposes an in-app form, private Google Sheets intake and email alerts.
- [Leasing workflow remediation](leasing-workflow-remediation.md) covers drafting, signing, tracking money, renewing, and moving out, with implementation status in the linked checkpoint.
- [Lease ending workflow follow-up](lease-ending-workflow-follow-up.md) covers actual departure, termination, corrections, and the post-move-out handoff.
- [Early termination workflow follow-up](early-termination-workflow-follow-up.md) tracks the remaining agreement, vacancy correction, and final-rent gaps.
- [Property workflow audit follow-up](property-workflow-audit-follow-up.md) covers duplicate review, archive readiness, contextual handoffs and browser regression coverage. See the [implementation checkpoint](property-workflow-audit-checkpoint.md).
- [Vacancy workflow follow-up](vacancy-workflow-follow-up.md) prioritizes occupancy classification, scheduled changes, lease handoffs, and finding the exact vacant rental.
- [Availability workflow follow-up](availability-workflow-follow-up.md) proposes clearer leasing status changes, opening-date tracking, inventory counts, and lease handoffs.
- [Renewal workflow follow-up](renewal-workflow-follow-up.md) proposes continuity, successor recovery, deadline, and Money improvements based on the December 5 review.
- [Lease workflow audit follow-up](lease-workflow-audit-follow-up.md) prioritizes remaining draft, permission, termination, and navigation improvements from the [December 6 workflow review](../ui/lease-workflow-test-results-2026-12-06.md).
- [Lease workflow follow-up](leasing-workflow-follow-up.md) prioritizes the remaining signing, renewal, move-out, Money and inspection improvements for review.
- [Conversation workflow follow-up](conversation-workflow-follow-up.md) prioritizes draft reliability, scoped navigation, correction history, and browser coverage from the [December 6 verification](../ui/conversation-workflow-test-results-2026-12-06.md).
- [Lease terms extension design](LEASE_TERMS_EXTENSION_DESIGN.md) covers structured proration, signed clauses, deposit suggestions, and operating-note history. See the [delivery checkpoint](LEASE_TERMS_EXTENSION_DESIGN.md#delivery-checkpoint) for qualification status.
- [Inspection workflow follow-up](inspection-workflow-follow-up.md) prioritizes report setup, walkthroughs, evidence, finalization, comparisons, and deposit and maintenance handoffs.
- [Rent workflow remediation](rent-workflow-remediation.md) covers delivered changes to rent-period navigation, payment entry, corrections, and schedule setup. See the [rent workflow follow-up](rent-workflow-follow-up.md) for remaining work.
- [Rent workflow real-world gaps design](RENT_WORKFLOW_REAL_WORLD_GAPS_DESIGN.md) (`FIN-011`) — **Complete** (Slices 1–5 implemented and validated: rent credits/concessions & one-off adjustments, overpayments & unapplied tenant credit, automatic rolling rent schedules, recurring add-on charges, and distinct NSF/returned payment reversals; see [implementation checkpoint](RENT_WORKFLOW_REAL_WORLD_GAPS_DESIGN.md#7-implementation-checkpoint)).
- [Expense workflow follow-up](expense-workflow-follow-up.md) covers paid expense recording, duplicate review and recovery, refunds, corrections, and reporting.
- [Security deposit workflow improvements](deposit-workflow-remediation.md) covers deposit collection, move-out settlement, refunds, and corrections. See the [implementation checkpoint](deposit-workflow-remediation-checkpoint.md) for status and verification.
- [Security deposit workflow follow-up](deposit-workflow-follow-up.md) covers settlement review, payment checks, corrections, named account setup, and the Home, reporting, and statement views.
- [Security deposit audit follow-up](deposit-workflow-audit-follow-up.md) records the approval, refund correction, queue, and statement improvements and their [delivery checkpoint](deposit-workflow-audit-follow-up.md#delivery-checkpoint).
- [Deposit settlement workflow follow-up](deposit-settlement-workflow-follow-up.md) records the delivered timing, form readiness, correction, and statement changes in its [delivery checkpoint](deposit-settlement-workflow-follow-up.md#delivery-checkpoint).
- [Security deposit seamless UX design](SECURITY_DEPOSIT_SEAMLESS_UX_DESIGN.md) covers removing the manual "Create deposit account" setup step via lazy atomic initialization in Finance and updating UI terminology to "Security deposit" (Slices 1–4 implemented; see [delivery checkpoint](SECURITY_DEPOSIT_SEAMLESS_UX_DESIGN.md#8-delivery-checkpoint-2026-12-06)).
- [Scheduled checks workflow follow-up](scheduled-check-workflow-follow-up.md) records the receipt-link, property-date, queue and reminder changes, with an audit and [delivery checkpoint](scheduled-check-workflow-follow-up.md#delivery-checkpoint).
- [Owner concerns workflow improvements](owner-concern-workflow-remediation.md) covers intake, triage, linked conversations, follow-up, and resolution. The [first follow-up plan](owner-concern-workflow-follow-up.md) and [delivery checkpoint](owner-concern-workflow-remediation-checkpoint.md) record the 12 delivered improvements. The [December 5 audit](../ui/owner-concern-workflow-test-results-2026-12-05.md) and [second follow-up plan](owner-concern-workflow-second-follow-up.md) document the remaining gaps.
- [Money snapshot, Reports, and OWNER-005](OWNER-005_AND_MONEY_REPORTS_DESIGN.md) records the delivered Home and Reports changes and the planned management fee collection workflows.
- [Money Reports layout remediation](MONEY_REPORTS_LAYOUT_REMEDIATION.md) records layout changes and the local browser results.
- [Money Reports improvement review](MONEY_REPORTS_IMPROVEMENT_REVIEW.md) and [implementation checkpoint](MONEY_REPORTS_IMPROVEMENT_CHECKPOINT.md) track report refinements and remaining decisions.
- [Home late-fee live remediation](HOME_LATE_FEE_LIVE_REMEDIATION.md) records the verification disposition and links to the browser evidence.
- [Late-fee workflow follow-up](late-fee-workflow-follow-up.md) records FIN-009 assessment, waiver, payment and scope improvements for review and links to the verification matrix.

## Proposed domain and integration changes

These retain their domain contracts. HOSTED-001 and the portals above have immediate priority; other statuses/dependencies remain in the backlog. Local-only assumptions in older designs describe their original composition, not permission to expose their routes or file/credential paths in hosting. A feature needs explicit hosted actor, secret/storage, source-fence and recovery qualification before availability there; imports remain all-tier when delivered. Older baseline observations are design-time context.

- [PAY-001](PAY-001_DESIGN.md): accepted hosted premium tenant rent-payment design; tenant/operator UI, identity and entitlement, processor qualification, Finance extensions, lifecycle/recovery and nine ordered slices. Design only.
- [Shared notification service and delivery plan](NOTIFY-001_DESIGN.md) and [automated rent notices](RENT_NOTICES_DESIGN.md) cover planned paid hosted delivery and lease workflows.
- [DATA-002](DATA-002_DESIGN.md).
- [DATA-003](DATA-003_DESIGN.md).
- [HOA-001](HOA-001_DESIGN.md).
- [HOA-002](HOA-002_DESIGN.md).
- [INGEST-002](INGEST-002_DESIGN.md).
- [LEGAL-001](LEGAL-001_DESIGN.md).
- [AI-DRAFT-001](AI-DRAFT-001_DESIGN.md): contextual draft from an EPM-invoked model, without assistant pairing.
- [ASST-001](ASST-001_DESIGN.md): shared connected-assistant technical design and included UI, seven ordered slices and fourteen proposed decisions; real-client qualification remains transport-owned.
- [MCP-001](MCP-001_DESIGN.md): local MCP transport.
- [ASST-FILE-001](ASST-FILE-001_DESIGN.md): proposed file transport and operator workflow, isolation/identity qualification, consistent exchange backup/restore, seven sequential slices and twelve open decisions.
- [ASST-INTAKE-001](ASST-INTAKE-001_DESIGN.md): separately qualified scheduled source discovery and proposal admission.
- [OBS-001](OBS-001_DESIGN.md): local diagnostics and opt-in, privacy-bounded product usage aggregation.

Universal Reader has a [UR-001 baseline technical design](UR-001_DESIGN.md), with seven implementation slices and twelve proposed decisions, supported by [research](../research/universal-reader/UNIVERSAL_READER_RESEARCH.md); its parallel work does not replace DATA scopes/dependencies. See [backlog](../FEATURE_BACKLOG.md) for all undesigned/planned features and hard dependencies.

## Completing active work

Dashboard snapshots and independent cron remain conditional post-MVP work. The measured live-read gate skipped snapshot Slices 19–20; the [completed Dashboard design](../archive/designs/DASH-001_DESIGN_COMPLETED_2026-10-14.md#post-mvp-optional-independent-dashboard-snapshot-cron-job) retains the separate performance gate and worker/maintenance requirements for any future proposal.

Verify its retained criteria against implementation and focused tests, update the current guide and backlog, then archive the fulfilled design. Final UI acceptance and pending review findings remain explicit. Historical test counts do not establish a new test run.

## Historical hosted references

Earlier October 2026 hosted-demo proposals are superseded; use [HOSTED-001](../hosting/README.md) and the [Hosted MVP design](../hosting/design/HOSTED_MVP_DESIGN.md) for current hosting scope and status.
