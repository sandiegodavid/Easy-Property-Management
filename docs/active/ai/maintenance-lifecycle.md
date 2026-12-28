# Workflow A · Keeping repairs moving

[Intake](maintenance-intake.md) · [Current maintenance commands](../../modules/maintenance.md) · [Draft specification](../AI-DRAFT-001_DESIGN.md)

An operator can track a phone report with Gmail off or use intake without lifecycle AI. Both switches work independently on existing issues. Keep open, in progress, resolved and cancelled as the authoritative issue states. Derive simultaneous conditions from domain records. An appointment, assignment, journal entry, Task and payment each retain their own status.

```mermaid
flowchart TD
  I[Approved or manual issue] --> A[Acknowledge and assess]
  A --> B[Inspect, request quotes or select provider]
  B --> O[Verify authority and confirm assignment]
  O --> T[Schedule and monitor work]
  T --> C[Review completion evidence]
  C -->|Still broken| T
  C -->|Operator confirms outcome| R[Resolve physical issue]
  O --> F[Compare invoice with authorization]
  F --> M[Separate Finance action]
  R --> H[Recipient-safe repair history]
  M --> H
```

## What the operator sees

One expanded issue shows **Needs action**, **Waiting**, **Upcoming** and history. Example: “HOA acknowledged the regulator request. No installation date recorded.” Offer **Draft follow-up**, **Record response** and **Reschedule**. Preserve the initial request, repeated contacts, commitments, changed dates and next checkpoint against one obligation even without a full HOA case. Do not create a Task for every suggestion or duplicate its existing Home attention.

A derived condition carries issue/revision, fact references, type, responsible party role, target instant and zone, last verified contact, outstanding request and proposed next step. Deduplicate by obligation and triggering revision. Schedule on confirmed facts, reconcile periodically and suppress stale suggestions on new replies. A pending reply pauses redundant prompts without hiding the obligation. “I'll check” is not fulfillment. Operator records response, fulfillment, decline or a new checkpoint. Unscheduled waiting stays visible.

| Internal target | Default |
|---|---|
| Possible emergency | Immediate review under [intake rules](maintenance-intake.md) |
| Urgent / normal acknowledgement | 30 elapsed minutes / 4 business hours |
| Quote or owner response | 2 business days |
| Appointment confirmation | 1 business day before |
| Completion check | Recorded estimated finish |
| Tenant confirmation | 1 business day after reported completion |
| Invoice clarification | 3 business days |

Capture trusted report, capture, presentation, approval and actual contact times separately. Use the original trusted report for acknowledgement, disclose uncertain times, allow overrides and configurable working hours, holidays and zones. Distinguish elapsed time from property-local business time. Surface imminent checks immediately if already due. Targets are internal, never contractual deadlines. Deterministic timers and operator alerts continue without inference.

## From report to appointment

1. Offer an on-demand acknowledgement, clarification or follow-up. Show selected evidence and recipient before inference. Use bounded history of the same component, issue, space, warranty or assignment. Separate observations, possible causes, missing facts and category. No hazardous advice, safety certification or automatic repair-versus-replace recommendation.
2. Start with deterministic eligible provider candidates by trade, service area, active status, preference, avoided status, relevant verified work, reputation and known availability. Explain reasons and unknowns. Preserve official ID, avoided-provider overrides and direct assignment confirmations. No automatic ranking winner. External web discovery remains a future enhancement.
3. Prepare separate inquiry drafts per selected provider. Include scope, availability, warranty, exclusions, materials and price questions, never competing offers. Only recorded contact starts response timers. Compare exact USD, dates, exclusions and scope side by side. A lower total with excluded materials may be incomparable.
4. Require confirmed eligibility, selected provider and authority before preparing commitment language. No automatic sending, negotiation, acceptance, promises or record of delivery. Optional future background drafts require observed value and Needs action. A response can propose an update to the existing issue. Stale inputs invalidate current use without losing edits.
5. Extract offered windows with evidence and zone. Show overlap and conflicts with Stedana appointments. External calendars remain unchecked until separately authorized. Operator confirms exact times. Preserve start-only appointments, explicit zone, DST checks and reasons for rescheduling. Check outcome at end or start if no end. Completion never implies resolution.

## Owner authority is a separate manual capability

OWNER-006 adds owner defaults and effective property overrides with owner set, dates, currency, approval mode, amount ceiling, optional documented emergency authority, agreement evidence and revision. Modes are approval every time, bounded management authority, documented unrestricted authority and unknown. Never infer authorization from an earlier payment. A sole self-managing owner confirms their own decision. Mixed or multiple owners require explicit authority arrangements. A later change cannot rewrite history.

Before a committing assignment or change, show existing committed scope, incremental change, cumulative total and applicable authority. Count the related repair across linked work, exclude alternative quotes and avoid double-counting an invoice. For example, $400 plus $250 exceeds a $500 ceiling. Recheck related commitment revisions under the same write boundary. Unknown currency, scope, authority or total requires review. Inquiry and explicitly noncommitting coordination remain available.

Record decision, owner identity, evidence, timing, channel, conditions, scope and maximum. Support approved, conditional, declined, information requested, withdrawn and superseded decisions. An email is a candidate only. Require verified current authority for prospective financial commitments regardless of entry path. Show documented emergency contacts and authority. AI never grants an exception. Permit truthful recording of prior external actions with reason, urgent circumstances, persistent unresolved authorization or notification follow-up and audit. A historical exception cannot authorize new spending.

## Completion, invoice and reporting

- Keep provider report, tenant reply, operator inspection, independent evidence and operator verification distinct. Provider journal reports require an assignment. Partial work stays incomplete. Encourage tenant confirmation where applicable. Record verification method, evidence or explicit reasoned resolution exception. A missing reply is no confirmation. Preserve future appointment blockers and review assignment disposition.
- “Still broken” offers reopen, related issue or dismiss with original history. Human confirmation and reason remain mandatory. Never close by inference.
- Begin with human-verified invoice facts. Compare provider, invoice number, duplicate candidates, approved scope and changes, taxes, materials, discounts, currency, fees, total, authority and verification. Treat changed payment instructions as requiring independent verification, with no bank data in model context. Show every difference, highlight ≥10% or ≥$50 absolute difference (either), and flag every authorization overrun independently. No percentage on zero or unknown basis. Missing comparable data is unknown.
- A quote, invoice and actual paid Expense are separate. Only a Finance command records actual spending. Resolve physical repair independently of outstanding payment or clarification. Keep open money obligations visible. Generate a deterministic owner-filtered chronology of report, follow-ups, quotes, authority, work, verification, expenses and exceptions. Link each claim, redact and review before sharing.

## Conditional photo assessment

After text value is demonstrated, let the operator select and crop relevant images. Preserve immutable originals. Create temporary copies, strip metadata and screen locally for faces, names, labels, addresses, documents and indirect identification. Show the exact masked outgoing image. Require cleared redaction, operator approval and separately qualified vision processing. Uncertainty blocks release even if the operator clicks approve. Delete copies after use.

Show visible observations, tentative explanations, limits, questions and suggested trade separately. Before/after comparisons may show a replaced drain and no visible water, never certify watertightness or completion. Add observations only through review. Test hidden PII, poor lighting, wrong pairs and incomplete repairs. Defer automatic attachment interpretation and general visual inspection. Evaluate private hosted inference separately if justified.

**Effort** 12–20 sessions essential, 28–49 advanced including owner authority, 10–18 conditional photo work. [Delivery](delivery-plan.md) stages these separately.
