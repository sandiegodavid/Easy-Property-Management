# Owner accounting

**Accepted design · all slices planned.** [Backlog](../../FEATURE_BACKLOG.md) · [Product](../../PRODUCT_BRIEF.md) · [Architecture](../../ARCHITECTURE.md) · [Operator experience](../../ui/operator-experience.md) · [Frontend](../../ui/frontend-architecture.md) · [Current behavior](../../modules/owner-accounting.md)

A manager should be able to explain what a property generated, who received the money, what the manager holds, what the owner paid in fees and what can be distributed. One set of records supports the monthly review, individual payments and the statement the owner keeps.

Start with the [financial invariants](FINANCIAL_INVARIANTS.md). Use the [three-month scenario](QUALIFICATION_SCENARIOS.md) to verify that all four features agree. OWNER-006 is already assigned to repair authority. The financial foundation uses OWNER-007.

| In delivery order | Source of truth | Initial sessions | Full scope |
|---|---|---:|---:|
| [OWNER-007 · Foundation](OWNER-007_DESIGN.md) | Agreements, entitlement, accounts, classification, movements and exceptions | 24–36 | 28–42 |
| [OWNER-005 · Fees](OWNER-005_DESIGN.md) | Fee terms, assessments, credits, direct collections and allocation | 14–22 | 20–32 |
| [OWNER-002 · Disbursements](OWNER-002_DESIGN.md) | Funding, holds, advances, payouts, payments and coordinated withholding | 23–35 | 28–44 |
| [OWNER-001 · Statements](OWNER-001_DESIGN.md) | Coverage, frozen reports, documents, correction and disclosure | 20–32 | 24–40 |
| Integrated qualification | Cross-module, recovery, usability and pilot release | 7–12 | 10–16 |
| **Total** | About three focused hours per session | **88–137** | **110–174** |

The full estimate includes the initial work. Budget 264–411 hours initially or 330–522 hours including accepted extensions. Exclude ONBOARD-003, processor, portal, AI, external qualification delays and ongoing customer support. Re-estimate after A, especially component attribution, historical reconstruction, PDF publication and recovery.

## How the system fits together

```mermaid
flowchart TD
    Portfolio[Portfolio and Parties] --> Terms[Agreements and entitlement]
    Finance[Finance facts and corrections] --> Posting[Owner movements or exceptions]
    Terms --> Posting
    Posting --> Accounts[Owner and property balances]
    Terms --> Fees[Fee calculation and collection]
    Finance --> Fees
    Accounts --> Payout[Review and reserve distribution]
    Fees --> Payout
    Payout --> Settlement[Confirm payments and settle fees]
    Settlement --> Accounts
    Accounts --> Statement[Reconcile and freeze owner statement]
    Fees --> Statement
    Settlement --> Statement
    Statement --> Files[Managed PDF and selected evidence]
    Files --> Delivery[Separate authorized disclosure]
```

Extend the existing `owner_accounting` module. Keep focused domain, application, infrastructure, API and test components for agreements, ledger, fees, distributions, reconciliation and statements. Preserve OWNER-003. Finance owns source cash facts, Lease owns terms, Portfolio owns operational relationships, Files owns bytes, Owner Management owns concerns, Operator composes Home, and Payments eventually owns external execution. Use bootstrap-wired transaction-aware ports. No new service, chart of accounts, event replay framework or generic workflow engine.

Hosted-first. Local mode supports development, test and demo. Keep personal money distinct even in mixed portfolios. Self-managed landlords use property summaries. Never require self-payment or invent a client owner. This is operational recordkeeping. It provides no bank certification, tax result, full bookkeeping, trust accounting, legal interpretation or automatic funds movement.

## Ordered implementation and release gates

Build slices in numeric order. Each linked item contains the UI, contracts and acceptance for its slices. Release each capability only after its corresponding qualification checks. Earlier gates can run with explicitly confirmed zero openings. Historical cutovers have additional gates below.

| Order | Slice sequence | Release proof |
|---|---|---|
| A | 01 Accounts and navigation → 02 Agreements → 03 Finance classification → 04 Posting → 05 Reconciliation and reads | Establish confirmed balances and explain every difference. Hold back payout actions and unsupported availability. |
| B | 06 Fee rules → 07 Assessment → 08 Direct collection → 09 Adjustments and reporting | Calculate, collect and correct fees without a payout. No live withholding yet. |
| C | 10 Funding and reserves → 11 Advances and transfers → 12 Review and approval → 13 Payments and withholding → 14 Corrections and exits → 15 Recovery and monthly operations | Manual payments, fee settlement and recovery reconcile, including partial, failed, uncertain and returned cases. |
| D | 16 Statement facts → 17 Review and PDF → 18 Finalization → 19 Disclosure → 20 Corrections and batch review | Original PDFs survive corrections. Every total and recipient scope is traceable. Qualify complete manual owner accounting here. |
| Q | [21 Three-month financial proof → 22 Hosted recovery, privacy and usability](QUALIFICATION_SCENARIOS.md) | Run relevant portions at A–D and the complete suite before the broad pilot. Include UI, exports and restore. |
| E | [ONBOARD-003](../onboarding/ONBOARD-003_DESIGN.md) S11A/B can progress separately. S12C follows S11B and C. S12D follows S12C and D. | Existing portfolios require reconciled opening positions before affected payouts and S12D before verified first statements. |
| F | PAY-002 owner routes consume C. [PORTAL-002](../PORTALS_IMPLEMENTATION_PLAN.md) consumes D and qualified payments. | Reconcile real settlements once. Recheck owner grants for each publication and retrieval. No dependency from A–D back to F. |

For release tracking, record each slice as planned, implemented, locally verified or hosted-qualified with its checkpoint and open exceptions. Local verification alone cannot authorize a hosted rollout. Use one greenfield schema. Each slice includes its own usable operator controls, negative authorization tests, command recovery, audit, current database dictionaries and shared workspace audit checks as applicable. Update CSV mappings or explicit exclusions, manual, checkpoints and owning plans with implementation. No partial automatic approvals. Reuse hosted backup and live smoke gates for deployment.

### Scope after initial qualification

Retain twice-monthly and quarterly schedules, reduced vacancy pricing, calculated placement commissions, renewal proposals, designated alternate recipients, reviewed transfer suggestions and advanced comparable-period reporting as extensions. Unsupported arrangements stay unresolved or use a documented manual option where valid. Defer pooled reserves, automatic expense markups, percentage of scheduled rent, arbitrary formulas, tax calculation, write-offs, hard period locks, custom report builders and mandatory two-person approval. FIN-004, FIN-005, RPT-002, electronic payments, portals and AI do not gate the manual path.

## Operator workflow

**Money → Owner money** is the portfolio workspace. Owners → owner → Money and Properties → property → Money reuse scoped views. Keep Home and contextual links, search, filters, selected period, pagination and return position. Hide Owner money for personal portfolios with no client relationships or retained history. Include former owners with outstanding work. Agreements live under Owners with contextual links. No new sidebar destination.

Use Overview, Disbursements, Management fees and Statements. Show just **Recorded funds held**, **Available to pay** and **Management fees outstanding** as current figures with capture time and exclusions. Keep period activity separate. Only show qualified measures at each release. Put material exceptions above a searchable owner list with held, available and next action. Sort by urgency then name, optionally by amount, next date or status. Remember the preference. Owner detail adds property breakdown and unified activity. Distinguish the client's amounts from whole-property reporting.

The entire non-editable summary bar toggles detail. Selection checkboxes are adjacent siblings. Put inputs and actions inside the expansion. Explain held, restricted, committed and eligible amounts before the recommended action. Order urgent payment uncertainty and returns before discrepancies, setup, fee review, approvals, recording, finalization and delivery. Always provide a route to the source and a way back.

**Monthly owner review** suggests the most recent ended month with unfinished work, otherwise the current month. Respect each agreement's actual schedule. Resolve exceptions → confirm fees → review distributions → record payments → prepare statements → track delivery. Show all eligible work even when some owners are blocked. Statements can proceed with reconciled pending payments. Derive progress from source records. Persist a review only on first action. Keep filters, selected IDs and progress on return. Preserve distinct ready, in progress, waiting, complete, complete with disclosed exceptions and reconciliation required states. A completed review does not lock the period.

For batches, default to nothing selected. Distinguish page selection from all eligible results. Preview exact membership, warnings, totals and consequences. Exceptions require separate review. Keep fee posting and payout approval separate even on one screen. Show per-item receipts and stale conflicts. Never bulk-confirm unrelated external payments, release restricted funds or reverse payments. Use explicit verbs and amounts. Confirm consequential actions and reserve typed confirmation for high-risk exceptions such as reversal, historical overpayment, exceptional fund release or withdrawal after delivery.

**Home** retains its three Money snapshot figures. Add a compact contextual owner summary and grouped Needs action for uncertain or returned payments, review blockers, approvals, overdue delivery and corrections. Waiting covers checks, settlement, contributions and evidence. Upcoming covers schedules, agreement expiry and reviews. Snooze changes attention timing only. Show reassuring completion counts only after successful, complete reads. Separate customer concerns from accounting changes.

Maintain theme, keyboard, focus and screen-reader conventions, right-aligned tabular figures and explicit status text. Stack mobile rows, keep totals and actions visible and require full review on small screens. Load sections independently. Label stale, partial, unavailable and empty results. Preserve input during conflicts. Never treat an unavailable number as zero or approve against stale facts.
