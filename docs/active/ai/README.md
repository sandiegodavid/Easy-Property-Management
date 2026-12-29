# Stedana AI architecture

**Accepted design · implementation pending.** For small US property managers with multiple owners and landlords. Start with managers of 20–100 units within the 10–100 segment. The same workflows serve landlords with 5–50 units. Help operators catch neglected work, save time and defend their records. Measure commercial value after those outcomes.

**AI proposes, a human decides, Stedana remembers.** A maintenance email can raise an urgent review item. Only the operator can create an issue, confirm an appointment or commit funds. A proposal receipt proves arrival, not approval or delivery. All ordinary workflows remain usable without AI.

## Read in ten minutes

1. [System and trust boundaries](architecture.md) — what exists and where the new responsibilities go.
2. [Delivery plan](delivery-plan.md) — start with six to ten sessions on synthetic data. Each phase has a stopping point.
3. [Maintenance intake](maintenance-intake.md) → [follow-through](maintenance-lifecycle.md) — follow a report from first contact through verification and expense reconciliation.

| Need | Start here |
|---|---|
| Background work, retries, competing devices, restore | [Runtime](runtime-and-execution.md) |
| Model selection, calls, escalation and failure | [Gateway](model-gateway.md) |
| Disclosure, role separation, deletion and Admin incidents | [Security and privacy](security-and-privacy.md) |
| Golden sets, scoring, CI and activation | [Evaluation](evaluation-and-release.md) |
| Day-to-day operations and cost per outcome | [Observability and economics](observability-and-economics.md) |
| Lease terms, amendments, discrepancies, Q&A and retrieval experiment | [Document intelligence](document-intelligence.md) |
| Conditional sketches | [Owner narratives](owner-narratives.md) · [External assistants](external-agents.md) |
| Why these decisions and what remains unknown | [Decision log Q1–267](decisions.md) · [Pilot questions](pilot-questions.md) |
| Separate future continuity project | [Portable read-only recovery](../SUB-011_DESIGN.md) |

[Backlog](../../FEATURE_BACKLOG.md#managed-ai-delivery) owns scope and status. [Current modules](../../README.md#current-modules) describe shipped behavior. This collection supersedes the [original triage plan](../../archive/designs/agent-triage-design.md) and local assistant delivery proposals. [AI-DRAFT-001](../AI-DRAFT-001_DESIGN.md) and [INGEST-002](../INGEST-002_DESIGN.md) supply implementation details for specific commands. Verify [existing Intake interfaces](../INGEST-002_DESIGN.md#integration-readiness) in the review slice. Use the [hosted route policy](architecture.md#hosted-operator-access) for Settings and saved drafts. A design decision authorizes no deployment, customer processing, spending or pricing.
