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
| Urgent acknowledgement | 30 elapsed minutes |
| High / normal / low acknowledgement | 2 / 4 / 8 business hours |
| Quote or owner response | 2 business days |
| Appointment confirmation | 1 business day before |
| Completion check | Confirmed finish instant or local cutoff on the estimated finish date |
| Tenant confirmation | 1 business day after reported completion |
| Invoice clarification | 3 business days |

Capture trusted report, capture, presentation, approval and actual contact times separately. Use the original trusted report for acknowledgement, disclose uncertain times, allow overrides and configurable working hours, holidays and zones. Distinguish elapsed time from property-local business time. Surface imminent checks immediately if already due. Targets are internal, never contractual deadlines. Deterministic timers and operator alerts continue without inference.

Default business hours are Monday–Friday 09:00–17:00 in the property's IANA zone, excluding configured holidays. Count only open minutes. A business day shift preserves the local clock on the next or prior working date. For date-only `estimated_work_finish_on`, use close of business on that calendar date (17:00 if closed), without moving the promised date. For nonexistent local times take the first valid instant afterward, for ambiguous times take the earlier instant. Record the calendar version, local basis and UTC result. Without a finish, show **Request completion date** and check back one business day after assignment, without implying late work.

If report time is untrusted use capture time provisionally and flag uncertainty. Priority changes recalculate from the original anchor. Keep the earlier outstanding target and any breach history. Only an audited explicit reschedule can defer it. Test all four priorities, overdue downgrade, escalation, absent finish and a Friday-to-Tuesday shift over a DST weekend and Monday holiday.

## From report to appointment

1. Offer an on-demand acknowledgement, clarification or follow-up. Show selected evidence and recipient before inference. Use bounded history of the same component, issue, space, warranty or assignment. Separate observations, possible causes, missing facts and category. No hazardous advice, safety certification or automatic repair-versus-replace recommendation.
2. Start with deterministic eligible provider candidates by trade, service area, active status, preference, avoided status, relevant verified work, reputation and known availability. Explain reasons and unknowns. Preserve official ID, avoided-provider overrides and direct assignment confirmations. No automatic ranking winner. External web discovery remains a future enhancement.
3. Prepare separate inquiry drafts per selected provider. Include scope, availability, warranty, exclusions, materials and price questions, never competing offers. Only recorded contact starts response timers. Compare exact USD, dates, exclusions and scope side by side. A lower total with excluded materials may be incomparable.
4. Require confirmed eligibility, selected provider and authority before preparing commitment language. No automatic sending, negotiation, acceptance, promises or record of delivery. Optional future background drafts require observed value and Needs action. A response can propose an update to the existing issue. Stale inputs invalidate current use without losing edits.
5. Extract offered windows with evidence and zone. Show overlap and conflicts with Stedana appointments. External calendars remain unchecked until separately authorized. Operator confirms exact times. Preserve start-only appointments, explicit zone, DST checks and reasons for rescheduling. Check outcome at end or start if no end. Completion never implies resolution.

### Draft recipients

A1d remains limited to the [initial recipients](../AI-DRAFT-001_DESIGN.md). Require the [issue assessment grant](security-and-privacy.md#consent-before-use) for advisory analysis. Neither assessment nor an existing drafting grant automatically permits a new recipient class.

| Slice and action | Recipient check and allowed context |
|---|---|
| MAINT-005 · `maintenance_hoa_follow_up` | Require a confirmed association contact for the affected property and obligation. Use only approved shared repair facts, that association's prior requests, replies and promised dates. Exclude other units' private details, ownership terms and provider bids |
| ISSUE-AI-004 · `maintenance_provider_inquiry` | Require one operator-selected eligible prospective provider, verified relationship to the selected trade and area, and any required avoidance override. Limit context to approved scope, access window without codes and questions for that provider. Exclude competing terms, other correspondence and owner ceilings |

Give each its own disclosure scope, action definition, recipient-specific projection, fixtures, qualification and renderer. Bind recipient and relationship revision to preview and recheck at dispatch and acceptance. Resolve identities locally. Until qualified, show manual composition only. Verify revoked contacts, changed provider status and two parallel inquiries with unique competing quote details absent from each other's serialized inputs and drafts.

## Owner authority is a separate manual capability

OWNER-006 adds owner defaults and effective property overrides with owner set, dates, currency, approval mode, amount ceiling, optional documented emergency authority, agreement evidence and revision. Modes are approval every time, bounded management authority, documented unrestricted authority and unknown. Never infer authorization from an earlier payment. A sole self-managing owner confirms their own decision. Mixed or multiple owners require explicit authority arrangements. A later change cannot rewrite history.

Group related issues, assignments and replacements under a stable repair ID with a versioned scope and authority record. The operator confirms grouping across linked work. Unresolved overlap blocks a new commitment. An alternative quote or inquiry creates no liability. Direct and quoted commitments both require a recorded maximum in USD cents including approved extras, scope, effective time and evidence. A selected quote supplies a proposed ceiling only. Unpriced work requires a documented cap and explicit approval before commitment.

For each commitment, count the original ceiling plus approved increases minus evidenced reductions or releases. Retain amounts already incurred, paid or still owed. Never count the invoice again. Record changes as dated entries with reason, actor, evidence, amount, predecessor and revision. Reject duplicate releases, negative balances or releases of incurred costs. Ending or replacing an assignment releases nothing by itself. Require documented cancellation terms, remaining fees and provider confirmation for full or partial release.

Before confirming, show previous obligations, releases, proposed increment, total and remaining authority. Recheck group membership, revisions, currency, scope and applicable authority inside the assignment transaction. Over-limit work needs specific documented approval covering the new total. Unknown exposure requires individual approval and a verified ceiling before proceeding. Preserve noncommitting coordination and historical exceptions.

Under a $500 limit, replacing $400 with $250 consumes $650 without release, $550 with a documented $100 release and $250 with a full release and nothing incurred. Test each case plus concurrent changes and direct assignments without amounts.

Record decision, owner identity, evidence, timing, channel, conditions, scope and maximum. Support approved, conditional, declined, information requested, withdrawn and superseded decisions. An email is a candidate only. Require verified current authority for prospective financial commitments regardless of entry path. Show documented emergency contacts and authority. AI never grants an exception. Permit truthful recording of prior external actions with reason, urgent circumstances, persistent unresolved authorization or notification follow-up and audit. A historical exception cannot authorize new spending.

## Completion, invoice and reporting

- Keep provider report, tenant reply, operator inspection, independent evidence and operator verification distinct. Provider journal reports require an assignment. Partial work stays incomplete. Encourage tenant confirmation where applicable. Record verification method, evidence or explicit reasoned resolution exception. A missing reply is no confirmation. Preserve future appointment blockers and review assignment disposition.
- “Still broken” offers reopen, related issue or dismiss with original history. Human confirmation and reason remain mandatory. Never close by inference.
- Begin with human-verified invoice facts. Compare provider, invoice number, duplicate candidates, approved scope and changes, taxes, materials, discounts, currency, fees, total, authority and verification. Treat changed payment instructions as requiring independent verification, with no bank data in model context. Show every difference, highlight ≥10% or ≥$50 absolute difference (either), and flag every authorization overrun independently. No percentage on zero or unknown basis. Missing comparable data is unknown.
- A quote, invoice and actual paid Expense are separate. Only a Finance command records actual spending. Resolve physical repair independently of outstanding payment or clarification. Keep open money obligations visible. Generate a deterministic owner-filtered chronology of report, follow-ups, quotes, authority, work, verification, expenses and exceptions. Link each claim, redact and review before sharing.

## Conditional photo assessment

After text value is demonstrated, let the operator select and crop relevant images. Preserve immutable originals. Create temporary copies, strip metadata and screen locally for faces, names, labels, addresses, documents and indirect identification. Show the exact masked outgoing image. Require the separate photo grant, cleared redaction, operator approval of these exact derivatives and separately qualified vision processing. Uncertainty blocks release even if the operator clicks approve. Delete copies after use.

Show visible observations, tentative explanations, limits, questions and suggested trade separately. Before/after comparisons may show a replaced drain and no visible water, never certify watertightness or completion. Add observations only through review. Test hidden PII, poor lighting, wrong pairs and incomplete repairs. Defer automatic attachment interpretation and general visual inspection. Evaluate private hosted inference separately if justified.

**Effort** 12–20 sessions essential, 28–49 advanced including owner authority, 10–18 conditional photo work. [Delivery](delivery-plan.md) stages these separately.
