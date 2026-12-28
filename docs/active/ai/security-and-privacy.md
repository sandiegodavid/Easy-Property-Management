# Privacy, isolation and incident review

[System](architecture.md) · [Runtime and restore](runtime-and-execution.md) · [Evaluation gates](evaluation-and-release.md)

## Consent before use

Default off. Settings explains the user benefit, selected sources, authorized provider, information leaving Stedana, processing purpose, retention, manual alternative and limits of monitoring. Offer **Not now**. Record actor, workspace, capability, source scope, purpose, provider, policy and redaction versions, timestamp, expiry and revocation generation. Separate grants cover contextual drafting, the maintenance purposes below, lease assistance, owner narratives and each external client. A material provider, data, purpose, access or retention change requires renewed authorization. An unchanged disclosure boundary allows ordinary qualified prompt improvements.

| Maintenance grant | Allowed scope and withdrawal |
|---|---|
| Manual triage | Operator-selected retained source and exact evidence revision per request, with no mailbox grant. Revocation stops new and queued extraction and fences pending results |
| Mailbox capture | Selected connection, label and approved time range. Capture alone permits local safety checks and manual review. Withdrawal stops fetch, backfill and dependent processing |
| Mailbox inference | Requires active capture for the same scope. Withdrawal stops classification, including queued messages, while authorized capture continues. Manual triage cannot bypass mailbox restrictions |
| Issue assessment | One selected issue revision and approved text evidence per request. Independent of drafting and monitoring. Withdrawal also stops dependent image analysis |
| Photo assessment | Requires assessment plus separate vision consent and per-request confirmation of exact masked derivatives, hashes and purpose. Denial or withdrawal leaves eligible text processing available and purges unsent copies |

Settings exposes each purpose, selected scope and what will stop. No automatic sweep of existing records. Only separately authorized mailbox backfill can process a historical range. Recheck at read, dispatch, result admission and decision. Fence late work, retain allowed history and show blocked proposals with a manual alternative. Test manual triage without Gmail, capture alone, text without vision, a changed crop, revocation in flight and a denied image release.

Start with US operators, prefer US locations and verify storage, processing, support, logs and backups separately. Before real data, document customer processing authority, agreements, subprocessors, deletion/incident processes and legal review. Operator consent alone cannot waive third-party or source restrictions. Require paid API terms excluding customer training, bounded documented retention, disabled optional sharing/storage, and endpoint-specific review. Prefer zero retention. Never promise it or US-only processing without proof. Check residual safety logs, files and caching against [OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data/), [Gemini paid terms](https://ai.google.dev/gemini-api/terms) and [Workspace Limited Use](https://developers.google.com/workspace/workspace-api-user-data-developer-policy) before qualification and on changes. No provider is qualified by this document.

## Outbound boundary

```mermaid
flowchart LR
  E[Untrusted source] --> I[Intake projection]
  F[Approved issue facts] --> L[Lifecycle projection]
  I --> B[Workspace, actor, purpose and recipient checks]
  L --> B
  B --> R[Minimize and redact locally]
  R --> V{Outgoing payload cleared?}
  V -->|Yes| A[Commit disclosure audit] --> P[Authorized destination]
  V -->|No| X[Block and record incident] --> M[Manual path]
```

| Data | Outbound rule for inference and external assistants |
|---|---|
| Public and operational | Only task-required facts, stripped of incidental identifiers |
| Personal | Redact **all PII**, including names, company identifiers, contact details, addresses, unit labels and indirectly identifying combinations |
| Confidential | Same PII prohibition. Permit necessary nonidentifying contract terms or amounts only under scoped authorization |
| Highly sensitive | Exclude identity documents, signatures, tax and bank identifiers, access codes and sensitive payment instructions |
| Secrets | Never expose credentials, tokens, keys or internal authorization material |

Resolve identities locally. Use request-scoped opaque references and validate every returned reference against its manifest before local rendering. Cover free text, quoted history, OCR, filenames, metadata, screenshots, images, model outputs reused as input and user questions. Strip location metadata. Pseudonyms alone cannot establish privacy. Test the serialized outbound payload. If clearance fails or is uncertain, block external processing and offer manual review. No raw file forwarding. Any proposed exception requires a separate decision documenting the specific exposure, necessity, alternatives, measured benefit, risk, mitigations, scope and duration. No exception is approved.

Separate the mailbox connector, model gateway and workspace service identities. Use independent managed secrets, scoped key permissions and encrypted workspace-bound refresh tokens. Protect temporary files, SQLite storage, backups and transport. Reuse qualified host controls. Never put credentials into business exports or portable recovery. For every read enforce deployment → workspace → authorized business context → intended recipient. A manager's visibility across owners does not extend to a vendor or an owner.

## Injection and evidence

Intake sees bounded untrusted text and matching context. Lifecycle sees approved issue facts and expressly selected excerpts, still untrusted. Neither role can select tools, fetch arbitrary links, alter grants or commit decisions. No broad tenant roster, other owner history or external credentials enter prompts. Bound size, normalize content, suppress active content and separate instructions from evidence. Constrain outputs and validate identities, source revisions, claims, amounts, recipients and proposed effects. Render inert text. A quoted request to pay, reveal data or ignore policy has no authority. No additional detection model unless qualification demonstrates need.

Commit sensitive-read audit before release. Preserve scope, actor, source revision/fingerprint, policy, redaction and model versions, attempt receipts, validation, edits, operator decisions and resulting commands. For admitted business evidence preserve the governed context or reproducible snapshot, output and necessary supporting records separately from operational logs. Temporary data must not leak into permanent draft history through the normal governance path.

## Retention defaults for qualification

| Record | Handling |
|---|---|
| Unadmitted mail, preliminary results and derived sensitive payloads | Encrypted staging. Purge promptly after disposition. Warn before 30 days, then purge unresolved payloads and retain a visible coverage exception. Shorter provider restrictions prevail |
| Processing copies | Delete after use, normally within 24 hours. No default raw provider diagnostics |
| Sanitized diagnostics and private recent Q&A | 30 days in separate stores. Keep required audit metadata separately |
| Usage and costs | 13 months with no customer content |
| Approved records, evidence and decisions | Owning retention and legal holds. Independent security incident retention must cover investigation and disposition before pruning |
| Shared evaluations | Versioned synthetic examples only |

On disconnect stop retrieval, revoke credentials, fence grants and pending processing, remove temporary material and preserve only permitted independent records. Deletion is distinct. Record enforceable directives outside restored snapshots, purge eligible copies, minimize retained audit and reapply on restore. Existing recovery points expire under governed schedules and holds. No immediate backup erasure promise. Verify the applicable deletion and retention schedule for each data class before pilot admission.

## Admin → AI security

Every flag creates its own durable sanitized occurrence with ID, time, workspace alias, workflow/stage, detector and policy version, class, severity, action/block result, correlation, investigation state, reviewer and disposition. Routine placeholder substitution is normal processing. A flagged redaction exception or policy violation is an event. No raw text, live identifiers of parties, credentials or documents. Group by workspace, detector and sanitized fingerprint while retaining each occurrence. Bound payload and reserve capacity. Failure to persist blocks the affected dispatch or unsafe output and alerts operations.

Show Open, Investigating and Resolved, occurrence drill-down, acknowledge, grouped disposition and false-positive reasons. Notify critical incidents immediately. Digest lower severities. Support starts with sanitized diagnostics. Exceptional access requires documented specific authorization or applicable permitted basis, time and scope limits, audit and source-policy review. No general content viewer, impersonation or customer approval tools.

A blocked injection is reviewable. Confirmed forbidden disclosure, cross-workspace exposure or unauthorized mutation stops the affected boundary immediately. If uncertain, suspend globally. Fence in-flight results, preserve restricted evidence, establish impact, rotate affected credentials, handle required notices, add a regression case, requalify and obtain explicit authorization to resume. Keep safe manual functions available. Mandatory assessments precede launch. Defer voluntary certification platforms.

**Effort** included in phases 0–3 and each new modality. [Operational controls](observability-and-economics.md) govern kill switches.
