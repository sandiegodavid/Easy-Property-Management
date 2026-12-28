# AI decision log

[Design index](README.md) · [Open customer questions](pilot-questions.md)

Accepted throughout unless marked conditional. Ranges refer to the architecture interview, including later amendments. The linked specifications define controls, fields, thresholds and evidence. Each row records the chosen approach, alternative and reason to revisit.

## Product and runtime

| Questions | Decision and alternative | Why and revisit condition |
|---|---|---|
| Q1–5 | [Contextual assistance](architecture.md) for managers first, manual everywhere, synthetic triage then drafting before inbox integration. Defer chatbot and persona | Prevent omissions and improve owner evidence. Reorder by measured customer pain |
| Q6–10 | Govern business changes, inline advisory answers and previews, explicit unrelated confirmation. Reject autonomous action and auto-dismiss | Review risk without confirmation fatigue. Q149 permits only deterministic system alerts |
| Q11–15 | Hosted managed tasks first, hybrid external option later. No personal assistant dependency, generic agent or model memory | Stedana can reconcile sources and qualify models. Only confirmed preferences persist |
| Q16–19 | Independent entitlements and [gates](delivery-plan.md), three-hour sessions, one linked design set | Pricing and adoption require evidence. Consolidated effort replaces preliminary ranges |
| Q20–25 | Isolated workspace orchestrates. Host owns secrets, connectivity and sanitized health. Keep monitoring warm | Preserve one writer and unattended service without shared business DB access |
| Q26–30 | [Durable SQLite jobs](runtime-and-execution.md), transactional scheduling and reconciliation. Derive conditions instead of duplicating domain states | Extract workers only for demonstrated contention |
| Q31–35 | At-least-once delivery, unique effects, fenced claims, revision checks, bounded lanes and jitter for every eligible retry | Remote charges cannot be rolled back. Uncertain credential effects require recovery |
| Q36–41 | Distinct capture, inference, health, pause and restore controls. R1 interactive, R2 durable, R3 continuous | Outages and old backups cannot silently lose work or restore permissions |

## Model operations

| Questions | Decision and alternative | Why and revisit condition |
|---|---|---|
| Q42–48 | [Compare two paid providers](model-gateway.md), qualify one, pin models. No picker, BYOK or silent fallback | Reduce exposure and support burden. Reopen for measured gaps |
| Q49–54 | Small SDK adapters, schema-bound results and versioned prompts. No general tools or prompt CMS | Repeatable, bounded execution and disclosure |
| Q55–58 | Evidence-based routing and separately authorized escalation. Reject self-confidence alone, default double inference and automatic training | Missing evidence needs a person. Revisit after paired evaluation |
| Q59–64 | [Meter every attempt](observability-and-economics.md), reserve budgets and protect intake. Defer explicit caching and batch | Failed work costs money. Validate real savings before adding complexity |
| Q65–68 | Measure end-to-end P95, show validated answers, compare routing and roll back only qualified configurations | Preserve correctness over streaming latency |
| Q69–73 | [Capability consent](security-and-privacy.md), paid no-training terms, bounded retention, US preference | No implied blanket disclosure or unsupported residency promises |
| Q74–79 | All PII redacted, scoped mailbox, temporary staging, explicit promotion and expiry | Minimize exposure. Any exception needs a separate informed decision |
| Q80–84 | Isolated intake/lifecycle projections, layered injection controls and every flag logged | Schema correctness does not establish business truth. Add detectors if required |
| Q85–89 | Recipient checks, managed credentials, minimal exceptional support and separate governed evidence | Protect other owners even inside one workspace |
| Q90–94 | Synthetic shared tests, deletion reconciliation, incident suspension and mandatory qualification | Retention and source restrictions survive restore. Defer elective certifications |
| Q95–100 | [Versioned Python harness](evaluation-and-release.md), split scenario families, independent gold labels | Prevent leakage and overfitting before adding a platform |
| Q101–107 | Separate safety, recall, extraction, citation, usability and outbound PII gates with repeated critical tests | Averages and model judges can conceal critical errors |
| Q108–112 | Offline PR checks, trusted live qualification and drift canaries | Avoid paid calls on unrelated changes and provider drift |
| Q113–117 | Learn from decisions, missed cases, queue age and actual effort | Acceptance alone hides missing and abandoned work |
| Q118–121 | Separate Admin health, individual security occurrences, analytics and containment | Q244 assigns production monitoring to HOSTED-001 |
| Q122–124 | Workflow-specific minimum samples and one bounded improvement cycle | Inconclusive samples need more evidence. Safety cannot wait |

## Workflows

| Questions | Decision and alternative | Why and revisit condition |
|---|---|---|
| Q125–129 | [Manual plus native read-only Gmail](maintenance-intake.md), one account first, conditional forwarding | Reconciliation beats delivery-only visibility when annual cost is viable |
| Q130–135 | Explicit scope, bounded history, two-minute incremental polling, verified recovery | Push alone cannot guarantee coverage. Qualify it when necessary |
| Q136–140 | Message receipts, thread grouping, limited attachments and promotion of reviewed evidence | Avoid permanent inbox copies and silent truncation |
| Q141–146 | One bounded extraction, local matching, shared facilities and independent problem items | Supersede one issue per message while preserving dedupe |
| Q147–150 | Separate emergency signal and acknowledgement with bounded operator alerts | Preserve human responsibility and measure misses |
| Q151–155 | Inline Home review, bulk unrelated only, explicit optional Communications, device-safe receipts | Avoid hidden effects and duplicate queues |
| Q156–160 | [Independent lifecycle help](maintenance-lifecycle.md), derive attention and request drafts on demand | Manual issues benefit without more Tasks |
| Q161–165 | Separate timestamps and targets, bounded assessment, revised Q164 selected photos after privacy qualification | Preserve observations without unsafe diagnoses or automatic image release |
| Q166–170 | Explain saved providers and comparable quotes. Defer web discovery. Confirm authority first | Price alone cannot establish scope or spending rights |
| Q171–177 | Manual owner authorization, dated thresholds on cumulative commitments, recorded exceptions | Prevent split commitments while retaining truthful history |
| Q178–181 | Confirm appointments, separate responses from fulfilled obligations, defer external calendars | Avoid premature closure and repeated reminders |
| Q182–188 | Verify physical work, propose reopening, reconcile invoices separately and produce cited history | Completion, payment and tenant confirmation are independent |
| Q189–194 | [Lease intake](document-intelligence.md) before draft, local PDF parsing and later OCR | Avoid fake draft data and raw cloud uploads |
| Q195–201 | Field provenance, human review, explicit unknowns and deterministic normalization | Preserve both original clauses and domain rules |
| Q202–205 | Confirm applicable amendment set and date-scoped precedence | Newest file cannot decide contract meaning |
| Q206–211 | Scoped questions, structured first, cite disagreements and retain limited history | No unrelated chat or legal conclusions |
| Q212–215 | Benchmark complete text against filtering and retrieval before indexing | Short leases favor simplicity. Long corpora may change the result |
| Q216–220 | Event-driven mismatch review and controlled expansion | No duplicate ledger, silent corrections or generic document drafting |
| Q221–229 | [Owner narrative](owner-narratives.md) from frozen recipient facts with separate publication | Compare against basic summaries before investing further |
| Q230–240 | [Remote MCP](external-agents.md) only on demand, OAuth read/propose, one client first | No chat approval, local product adapter or inferred coverage |

## Final reconciliation

| Questions | Decision and alternative | Why and revisit condition |
|---|---|---|
| Q241–244 | Hosted commercial product, [future independent reader](../SUB-011_DESIGN.md), consolidated backlog and hosted operations | Preserve continuity without two supported applications |
| Q245–247 | Keep-warm gate, back up receipts separately from temporary content and current grants | Recovery must not resurrect deletion or promise unavailable messages |
| Q248–252 | Block uncertain egress, report coverage limits, group durable flags and reuse ordinary commands | Protect privacy, incident visibility and domain parity |
| Q253–256 | Two optional entitlements, provisional margins and separate spend envelopes | Actual costs and assessment quotes determine viability |
| Q257–260 | Experiment first, branch after drafting, phase 2 greenfield milestone | Learn before undertaking long integrations. Protect durable data earlier if needed |
| Q261–264 | Complexity budget, quarterly upkeep review, staged release and scoped kill switches | Require measured justification for new infrastructure |
| Q265–267 | Linked designs, question traceability and documentation-only reconciliation | Keep historical rationale without multiple active authorities |
