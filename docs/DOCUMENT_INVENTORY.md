# Documentation disposition inventory

[Managed AI design index](active/ai/README.md) and [SUB-011 recovery design](active/SUB-011_DESIGN.md) supersede local commercial delivery. Historical triage and adapter proposals are indexed in the [archive](archive/README.md).

Consolidated October 11, 2026. Existing backlog status is preserved; source/model/router/test inspection supplies the current guide map. This is a documentation reconciliation, not a general code review or new test certification.

## Immediate hosted and portal references

| Reference | Scope and status |
| --- | --- |
| [Hosting Hub](hosting/README.md) & [HOSTED_MVP_DESIGN.md](hosting/design/HOSTED_MVP_DESIGN.md) | HOSTED-001 Pilot 0 (`H01–H06`) **LIVE / GO**; `H07` automated Add Operator deployed (live smoke & email pending); `STORAGE-001` & `SUB-001`–`SUB-003` implemented locally; remaining `H08–H12` gated on Pilot 0 evaluation |
| [PORTALS_IMPLEMENTATION_PLAN.md](active/PORTALS_IMPLEMENTATION_PLAN.md) | Planned PORTAL-001/002 using GA FIN-009 and PAY-001/002 source contracts; outside Pilot 0 |
| [Hosted acceptance register](hosting/qualification/HOSTED_MVP_ACCEPTANCE.md) | Pilot 0 (`H01–H06`) **GO**; `H07` deployed (live smoke/email pending); `STORAGE-001` & `SUB-001`–`SUB-003` locally verified; remaining `H08–H12` open |

## Existing source disposition

### Application README navigation — November 14, 2026

Detailed guides were relocated without moving executable tools or changing their
working directories. Source READMEs remain short navigation; original evidence keeps
its recorded paths and pins.

| Original guide | Authoritative current location |
| --- | --- |
| application/scripts/README.md | [Script reference](development/scripts.md) |
| application/demo/README.md | [Synthetic demo workspace](development/demo-workspace.md) |
| application/apps/web/tests-demo/README.md | [Seeded-demo browser tests](development/demo-browser-tests.md) |
| application/database/README.md and per-store/revision READMEs | [Schema resources](database/schema-resources.md), with store-specific notes consolidated into that guide |
| application/apps/server/app/platform/hosted_contracts/README.md | [Shared hosted contract rules](platform/hosted-contracts.md) |
| application/deploy/hosted-mvp/local-test/README.md | [Local Docker Hosted Test Environment](hosting/operations/local-docker-test-stack.md) |
| application/deploy/feedback/README.md and application/deploy/invite-request/README.md | [Operator Google Forms Setup](hosting/operations/google-forms-setup.md) |
| application/deploy/hosted-mvp/cloudflare/evidence-worker/README.md | [R2 Evidence Storage (`STORAGE-001`)](hosting/design/mvp/r2-evidence-storage.md) |

### Backlog design disposition

| Original document | Existing delivery state | Current implementation | Active work / research | Historical source |
| --- | --- | --- | --- | --- |
| AI-GOV-001_DESIGN.md | ✅ Done — single-effect foundation; extensions in INGEST-002 | [ai-governance.md](modules/ai-governance.md) | [INGEST-002 extensions](active/INGEST-002_DESIGN.md) | [original design](archive/designs/AI-GOV-001_DESIGN.md), [completed acceptance](archive/designs/AI-GOV-001_DESIGN_COMPLETED_2026-10-13.md) |
| AI_INTEGRATION_RESEARCH.md | Research / exploratory proposal | — | [AI_INTEGRATION_RESEARCH.md](research/AI_INTEGRATION_RESEARCH.md) | — |
| AUDIT-001_DESIGN.md | ✅ Done | [audit.md](modules/audit.md) | — | [AUDIT-001_DESIGN.md](archive/designs/AUDIT-001_DESIGN.md) |
| COM-001_COMMAND_READINESS.md | Historical delivery / validation evidence | — | — | [COM-001_COMMAND_READINESS.md](archive/implementation-plans/COM-001_COMMAND_READINESS.md) |
| COM-001_DESIGN.md | ✅ Done | [communications.md](modules/communications.md) | — | [Completed acceptance](archive/designs/COM-001_DESIGN_COMPLETED_2026-10-13.md); [original design](archive/designs/COM-001_DESIGN.md) |
| DATA-002_DESIGN.md | Superseded | [Onboarding](active/onboarding/README.md) | [Historical proposal](archive/superseded-designs/DATA-002_DESIGN.md) | — |
| DATA-003_DESIGN.md | Superseded | [Onboarding](active/onboarding/README.md) | [Historical proposal](archive/superseded-designs/DATA-003_DESIGN.md) | — |
| DASH-001_DESIGN.md | ✅ Done October 14, 2026 | [operator.md](modules/operator.md), [browser validation](ui/validation.md#dash-001-slice-21-acceptance-handoff) | Conditional snapshots skipped; independent cron post-MVP | [Completed acceptance](archive/designs/DASH-001_DESIGN_COMPLETED_2026-10-14.md) |
| DASH-001_CONTRACT_EXAMPLES.md | Completed backend contracts and validation evidence | [operator.md](modules/operator.md) | — | [Contract and validation record](archive/validation/DASH-001_CONTRACT_EXAMPLES_COMPLETED_2026-10-14.md) |
| FILE-001_DESIGN.md | ✅ Done | [files.md](modules/files.md) | — | [FILE-001_DESIGN.md](archive/designs/FILE-001_DESIGN.md) |
| FIN-001_DESIGN.md | ✅ Done | [finance.md](modules/finance.md) | — | [Original design](archive/designs/FIN-001_DESIGN.md), [completed acceptance](archive/designs/FIN-001_DESIGN_COMPLETED_2026-10-12.md) |
| FIN-002_DESIGN.md | ✅ Done | [finance.md](modules/finance.md) | — | [Completed acceptance](archive/designs/FIN-002_DESIGN_COMPLETED_2026-10-13.md); [original design](archive/designs/FIN-002_DESIGN.md) |
| FIN-003_DESIGN.md | ✅ Done | [finance.md](modules/finance.md) | Home presentation delivered in DASH-001; owner/report extensions separately gated | [original design](archive/designs/FIN-003_DESIGN.md), [completed acceptance](archive/designs/FIN-003_DESIGN_COMPLETED_2026-10-13.md) |
| FIN-003_TEST_MATRIX.md | Historical delivery / validation evidence | — | — | [FIN-003_TEST_MATRIX.md](archive/validation/FIN-003_TEST_MATRIX.md) |
| FIN-006_DESIGN.md | ✅ Done | [finance.md](modules/finance.md) | — | [Completed acceptance](archive/designs/FIN-006_DESIGN_COMPLETED_2026-10-13.md); [original design](archive/designs/FIN-006_DESIGN.md) |
| FIN-007_DESIGN.md | ✅ Done | [finance.md](modules/finance.md) | — | [Completed acceptance](archive/designs/FIN-007_DESIGN_COMPLETED_2026-10-13.md); [original design](archive/designs/FIN-007_DESIGN.md) |
| FIN-008_DESIGN.md | ✅ Done | [finance.md](modules/finance.md) | — | [Completed acceptance](archive/designs/FIN-008_DESIGN_COMPLETED_2026-10-13.md); [original design](archive/designs/FIN-008_DESIGN.md) |
| FIN-009 design and verification | ✅ GA | [Finance late fees](modules/late-fees.md) · [Operator manual](../manual/money.md#late-fees) | Portal and payment integration qualify separately | — |
| FIN-011 (Rent workflow real-world gaps) | ✅ Complete | [Finance guide](modules/finance.md#rent-adjustments-recurring-add-ons-rolling-generation-unapplied-credit-and-nsf-fin-011), [Leases guide](modules/leases.md#signed-clauses-and-operating-notes) | — | — |
| FIN-013 & Seamless Security Deposit UX | ✅ Complete | [Finance guide](modules/finance.md#security-deposits) | Future deposit buckets/escrow/interest tracked in `FIN-014` | — |
| FINANCE_COMMAND_READINESS.md | Historical delivery / validation evidence | — | — | [FINANCE_COMMAND_READINESS.md](archive/implementation-plans/FINANCE_COMMAND_READINESS.md) |
| HOA-001_DESIGN.md | Active proposal / see backlog | — | [HOA-001_DESIGN.md](active/HOA-001_DESIGN.md) | — |
| HOA-002_DESIGN.md | Active proposal / see backlog | — | [HOA-002_DESIGN.md](active/HOA-002_DESIGN.md) | — |
| INGEST-001_DESIGN.md | ✅ Done — manual retained-source acceptance | [intake.md](modules/intake.md) | Issue conversion in INGEST-002; assistant transport in MCP-001 | [original design](archive/designs/INGEST-001_DESIGN.md), [completed acceptance](archive/designs/INGEST-001_DESIGN_COMPLETED_2026-10-13.md) |
| INGEST-002_DESIGN.md | Active proposal / see backlog | — | [INGEST-002_DESIGN.md](active/INGEST-002_DESIGN.md) | — |
| INSP-001_DESIGN.md | ✅ Done | [inspections.md](modules/inspections.md) | — | [Original design](archive/designs/INSP-001_DESIGN.md), [completed acceptance](archive/designs/INSP-001_DESIGN_COMPLETED_2026-10-12.md) |
| LEASE-001_COMMAND_READINESS.md | Historical delivery / validation evidence | — | — | [LEASE-001_COMMAND_READINESS.md](archive/implementation-plans/LEASE-001_COMMAND_READINESS.md) |
| LEASE-001_DESIGN.md & Lease terms extension | ✅ Done | [leases.md](modules/leases.md), [finance.md](modules/finance.md#lease-terms-extension) | — | [Completed acceptance](archive/designs/LEASE-001_DESIGN_COMPLETED_2026-10-12.md); [original design](archive/designs/LEASE-001_DESIGN.md) |
| LEGAL-001_DESIGN.md | Active proposal / see backlog | — | [LEGAL-001_DESIGN.md](active/LEGAL-001_DESIGN.md) | — |
| LOCAL-002_DESIGN.md | ✅ Done | [workspace.md](modules/workspace.md) | — | [LOCAL-002_DESIGN.md](archive/designs/LOCAL-002_DESIGN.md) |
| LOCAL_MODEL_RESEARCH.md | Research / exploratory proposal | — | [LOCAL_MODEL_RESEARCH.md](research/LOCAL_MODEL_RESEARCH.md) | — |
| MAINT-001_COMMAND_READINESS.md | Historical delivery / validation evidence | — | — | [MAINT-001_COMMAND_READINESS.md](archive/implementation-plans/MAINT-001_COMMAND_READINESS.md) |
| MAINT-001_DESIGN.md | ✅ Done | [maintenance.md](modules/maintenance.md) | — | [Completed acceptance](archive/designs/MAINT-001_DESIGN_COMPLETED_2026-10-13.md); [original design](archive/designs/MAINT-001_DESIGN.md) |
| MAINT-002_DESIGN.md | ✅ Done | [maintenance.md](modules/maintenance.md) | — | [Completed acceptance](archive/designs/MAINT-002_DESIGN_COMPLETED_2026-10-13.md); [original design](archive/designs/MAINT-002_DESIGN.md) |
| MAINT-003_DESIGN.md | ✅ Done | [maintenance.md](modules/maintenance.md) | — | [Completed acceptance](archive/designs/MAINT-003_DESIGN_COMPLETED_2026-10-13.md); [original design](archive/designs/MAINT-003_DESIGN.md) |
| MAINT-004_DESIGN.md | ✅ Done | [maintenance.md](modules/maintenance.md) | — | [Completed acceptance](archive/designs/MAINT-004_DESIGN_COMPLETED_2026-10-13.md); [original design](archive/designs/MAINT-004_DESIGN.md) |
| MCP-001_DESIGN.md | Local design archived, remote conditional | — | [External assistants](active/ai/external-agents.md) | [Local MCP](archive/designs/MCP-001_DESIGN.md) |
| META_MUSE_RESEARCH.md | Research / exploratory proposal | — | [META_MUSE_RESEARCH.md](research/META_MUSE_RESEARCH.md) | — |
| OPS-001_DESIGN.md | ✅ Done | [operator.md](modules/operator.md) | Home composition delivered in DASH-001; future source registrations independently gated | [original design](archive/designs/OPS-001_DESIGN.md), [completed acceptance](archive/designs/OPS-001_DESIGN_COMPLETED_2026-10-13.md) |
| OPS-001_TEST_MATRIX.md | Historical delivery / validation evidence | — | — | [OPS-001_TEST_MATRIX.md](archive/validation/OPS-001_TEST_MATRIX.md) |
| OWNER-003_DESIGN.md | ✅ Done | [owner-accounting.md](modules/owner-accounting.md) | — | [Completed acceptance](archive/designs/OWNER-003_DESIGN_COMPLETED_2026-10-13.md); [original design](archive/designs/OWNER-003_DESIGN.md) |
| OWNER-004_DESIGN.md | ✅ Done — source workflow | [owner-management.md](modules/owner-management.md) | Home presentation: [DASH-001](archive/designs/DASH-001_DESIGN_COMPLETED_2026-10-14.md) | [Completed acceptance](archive/designs/OWNER-004_DESIGN_COMPLETED_2026-10-13.md); [original design](archive/designs/OWNER-004_DESIGN.md) |
| PERPLEXITY_INTEGRATION_RESEARCH.md | Research / exploratory proposal | — | [PERPLEXITY_INTEGRATION_RESEARCH.md](research/PERPLEXITY_INTEGRATION_RESEARCH.md) | — |
| PORT-001_COMMAND_READINESS.md | Historical delivery / validation evidence | — | — | [PORT-001_COMMAND_READINESS.md](archive/implementation-plans/PORT-001_COMMAND_READINESS.md) |
| PORT-001_DESIGN.md | ✅ Done | [portfolio.md](modules/portfolio.md) | — | [PORT-001_DESIGN.md](archive/designs/PORT-001_DESIGN.md) |
| PORT-002_DESIGN.md | ✅ Done | [portfolio.md](modules/portfolio.md) | — | [PORT-002_DESIGN.md](archive/designs/PORT-002_DESIGN.md) |
| PORT-003_COMMAND_READINESS.md | Historical delivery / validation evidence | — | — | [PORT-003_COMMAND_READINESS.md](archive/implementation-plans/PORT-003_COMMAND_READINESS.md) |
| PORT-003_DESIGN.md | ✅ Done | [portfolio.md](modules/portfolio.md) | — | [Completed acceptance](archive/designs/PORT-003_DESIGN_COMPLETED_2026-10-12.md); [original design](archive/designs/PORT-003_DESIGN.md) |
| TASK-001_DESIGN.md | ✅ Done | [tasks.md](modules/tasks.md) | — | [Completed acceptance](archive/designs/TASK-001_DESIGN_COMPLETED_2026-10-12.md); [original design](archive/designs/TASK-001_DESIGN.md) |
| TASK-002_DESIGN.md | ✅ Done | [tasks.md](modules/tasks.md) | Broader Home composition delivered in DASH-001 | [original design](archive/designs/TASK-002_DESIGN.md), [completed acceptance](archive/designs/TASK-002_DESIGN_COMPLETED_2026-10-13.md) |
| TASK-002_TEST_MATRIX.md | Historical delivery / validation evidence | — | — | [TASK-002_TEST_MATRIX.md](archive/validation/TASK-002_TEST_MATRIX.md) |
| TEN-001_DESIGN.md | ✅ Done | [tenants.md](modules/tenants.md) | — | [TEN-001_DESIGN.md](archive/designs/TEN-001_DESIGN.md) |
| UI-001_DESIGN.md | Core UI delivered; consolidated October 12, 2026 | [operator-experience.md](ui/operator-experience.md), [workflows.md](ui/workflows.md), [frontend-architecture.md](ui/frontend-architecture.md) | Feature-owned UI lives with each backlog item (`UI-002/003/004` retired) | [Completed design](archive/designs/UI-001_DESIGN_COMPLETED_2026-10-12.md); earlier partial snapshot retained |
| UI-001_IMPLEMENTATION_MATRIX.md | Backend/browser acceptance delivered through Slice 57 | [validation.md](ui/validation.md), module browser boundaries | Feature-owned browser proof | [Completed matrix](archive/implementation-plans/UI-001_IMPLEMENTATION_MATRIX_COMPLETED_2026-10-12.md); earlier backend matrix retained |
| UNIVERSAL_READER_RESEARCH.md | Research / exploratory proposal | — | [UNIVERSAL_READER_RESEARCH.md](research/universal-reader/UNIVERSAL_READER_RESEARCH.md) | — |
| VEND-001_DESIGN.md | ✅ Done | [providers.md](modules/providers.md) | — | [Original design](archive/designs/VEND-001_DESIGN.md), [completed acceptance](archive/designs/VEND-001_DESIGN_COMPLETED_2026-10-12.md) |
| VEND-002_DESIGN.md | ✅ Done | [providers.md](modules/providers.md) | — | [Original design](archive/designs/VEND-002_DESIGN.md), [completed acceptance](archive/designs/VEND-002_DESIGN_COMPLETED_2026-10-12.md) |
| VEND-CAT-001_DESIGN.md | ✅ Done | [providers.md](modules/providers.md) | — | [original design](archive/designs/VEND-CAT-001_DESIGN.md), [completed acceptance](archive/designs/VEND-CAT-001_DESIGN_COMPLETED_2026-10-13.md) |
| ARCHITECTURE.md | Current implementation reference rewritten | [ARCHITECTURE.md](ARCHITECTURE.md) | — | [ARCHITECTURE_PLAN.md](archive/implementation-plans/ARCHITECTURE_PLAN.md) |
| command-history.md | ✅ Implemented (`app/platform/command_history/` kit, `SpecAuditScope`, and `validate_command_chain` across all Phase 2–3 modules) | [command-history.md](platform/command-history.md) | — | Git history (`705c7c15`) |
| STORAGE-001 (R2 evidence storage) | 🟡 Implemented & locally verified (`STORAGE-001.1`–`STORAGE-001.5`; live Worker/GCP rollout pending) | [files.md](modules/files.md), [workspace.md](modules/workspace.md) | [r2-evidence-storage.md](hosting/design/mvp/r2-evidence-storage.md), [storage-001-checkpoint.md](hosting/design/mvp/storage-001-checkpoint.md) | — |
| SUB-001 / SUB-002 / SUB-003 (Unit subscriptions) | 🟡 Implemented & locally verified (hosted qualification pending; `SUB-004`–`SUB-011` planned) | [portfolio.md](modules/portfolio.md), [operator.md](modules/operator.md) | [workspace-subscriptions.md](hosting/design/mvp/workspace-subscriptions.md), [h07-8-qualification.md](active/h07-8-qualification.md) | Git history (`03a8bce1`) |
| SEC-002 (Multi-user RBAC) | Design proposed (DDL & implementation deferred) | — | [SEC-002_DESIGN.md](active/SEC-002_DESIGN.md) | — |

## Reading and evidence boundary

Module guides consolidate verified source ownership and implemented code paths. Exact schema/API details are linked to current models, baseline, routers, and generated contracts. Historical designs retain deeper rationale. Remaining UI requirements and original acceptance constraints live in their owning active feature designs (`UI-002/003/004` were retired on 2026-10-22).

The AI production registries remain empty despite implemented governance infrastructure. Core UI-001 and DASH-001 Home acceptance are consolidated into the UI/module guides.

Root product brief, decisions, backlog, and roadmap remain product/delivery authorities. [AGENTS.md](../AGENTS.md), agent notes, code-quality policy, and active review-comment files retain their roles.
