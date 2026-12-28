# Workflow A · Maintenance intake

[Delivery phases 2–3](delivery-plan.md) · [Detailed review commands](../INGEST-002_DESIGN.md) · [Lifecycle](maintenance-lifecycle.md)

An operator can paste a report before connecting Gmail. Both routes lead to the same reviewed Maintenance command. A provider message ID proves neither that the problem is unique nor that it has been addressed.

```mermaid
flowchart TD
  G[Gmail incremental sync] --> S[Encrypted temporary staging]
  S --> C[Local safety signals and candidate matching]
  M[Manual retained source] --> C
  C --> U[Immediate possible emergency attention]
  C --> R[Redacted classification and extraction]
  R --> Q[Review problems or uncertainty]
  R --> N[Collapsed likely unrelated group]
  N -->|Confirm| X[Expire temporary content]
  Q -->|Operator approves| E[Bind exact admitted evidence]
  E --> V[Recheck item and issue]
  V --> D[Create, link or update]
  D --> A[Decision receipt and attention rollup]
```

## Channel decision

Start with manual text or supported message submission. Native Gmail is the intended first managed connector. Verify eligibility, provider transfer/retention terms, restricted-scope verification and recurring assessment before real access. Obtain two assessor quotes where available. Compare annual assessment, integration upkeep and incremental capacity per expected paying workspace with observed value. The [scope classification](https://developers.google.com/workspace/gmail/api/auth/scopes), [annual assessment](https://support.google.com/cloud/answer/13463816?hl=en) and [Limited Use policy](https://developers.google.com/workspace/workspace-api-user-data-developer-policy) are release inputs. Verify current requirements and exemptions. Testing credentials cannot establish production reliability.

If direct integration fails the gate, independently qualify filtered Gmail forwarding instead of building two automatic connectors. Verify forwarding ownership, use a revocable opaque destination per workspace, bound and screen untrusted mail and reconcile received delivery receipts. Never trust a forwarded sender or message ID for exact source identity. Promise coverage only of received submissions. No mailbox history or completeness claim. Retain manual intake if neither qualifies. Defer Outlook, SMS, voice, automatic attachment interpretation and direct replies.

## Settings → Integrations → Gmail

1. Authorize one consumer or Workspace account initially, with independent future connection IDs. Use server-side OAuth authorization code flow with state bound to authenticated workspace/session, PKCE, exact redirect and least-privilege `gmail.readonly`. Verify stable issuer/subject and granted scopes. No send, modify, archive, mark-read, filters or domain delegation.
2. Choose a dedicated maintenance mailbox or one selected label for mixed use. Explain Google's broader read grant and Stedana's narrower enforcement. Resolve label ID explicitly. Show exclusions and active scope. Monitor incoming messages, excluding drafts, sent-only, trash and spam. Label application after arrival counts as entry. Never infer monitoring of unrelated mail.
3. Default to activation onward. Offer 7 or 30 days of backfill with estimated volume, review load and budget. Separate history coverage from live monitoring. Authorize mailbox capture and AI processing independently. Verify connection and baseline before showing healthy.
4. Host connector alone stores encrypted refresh tokens outside backups, uses short-lived access tokens and serializes refresh per connection. Respect organizational restrictions. On revocation stop, fence, reconcile uncertain effects and request reconnect. A different account starts a different lineage. Missing label pauses that scope. Disconnect revokes and removes credentials, with separate [deletion rules](security-and-privacy.md).

## Capture contract

Store connection, stable account scope, scope revision, authorization generation, activation time, initial boundary, committed history cursor, attempted and verified checkpoints, last classified time, recovery intervals and exception receipts. Keep source identity independent of reconnect. Host authenticates connection ownership. Never send raw mailbox credentials to inference.

- Baseline against a fresh history boundary, enumerate eligible messages, then catch up concurrent changes. Poll approximately every two minutes with jitter via [Gmail history](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.history/list). Page through message additions and label changes. History IDs are opaque and noncontiguous. Minimize metadata and check scope before fetching bodies.
- Acknowledge each eligible change with durable capture, dedupe or a specific unresolved retrieval exception before advancing the final page cursor. Persist page progress safely or replay. Checkpoint progress and verified coverage differ. Reconcile independently against source listings and expired claims. Keep a dated gap until proved complete.
- Expired history (404) triggers fresh [synchronization](https://developers.google.com/workspace/gmail/api/guides/sync) over the authorized affected period, replay-safe receipt comparison and catch-up. Missing/deleted mail, lost history or uncertain label membership remain visible. Never assert historical completeness from a current listing alone.
- Continue authorized capture during inference outages. Surface unprocessed mail immediately with original timestamps. Rate limits use bounded jitter. Keep-warm capacity is mandatory. Defer [push](https://developers.google.com/workspace/gmail/api/guides/push) until latency or quotas warrant it. Then renew watches daily and keep reconciliation.
- Exact replay key is verified provider, stable account scope, source kind and provider message ID within workspace. Thread groups distinct messages. Changed evidence under an existing key conflicts. Similar content, sender or prior problem provides a suggestion only. A second complaint may signal escalation.

## Classify and match

Keep the original bounded evidence intact. Normalize safe text separately, distinguish new text from quoted history and signatures and flag uncertain parsing. Respect [Intake limits](../../modules/intake.md) including 131,072 body bytes, 20 files, 50 MiB per file and 100 MiB aggregate, plus stricter Files limits. Oversize content returns 413 where applicable and remains visible for manual handling. Never silently truncate or declare completeness. Show attachment count and unexamined status. Missing relied-on evidence blocks formal approval, never an urgent warning.

Resolve verified conversation links, identities, address, space, occupancy at report time, open issues and provider assignments locally. A sender alone proves neither identity nor authority. Show the rationale for a reliable unique candidate, a bounded selector for ties and manual lookup for none. Keep different owners isolated. For shared equipment suggest primary property, affected spaces, shared component, responsibility evidence and an unresolved party. A manager confirms links and responsibility. No automatic HOA liability or duplicate per-unit repairs.

One redacted call initially returns disposition, problem items, category, urgency, availability, dates, supporting spans, missing facts and possible duplicates. Recognize new request, update, provider reply, appointment information, completion, tenant confirmation, quote/invoice, uncertain and likely unrelated. Compare splitting classification and extraction only if measured volume warrants it. Separate emergency signal from domain priority. Unclear facts require human review.

### Producer contract

A versioned classification result binds one input fingerprint to an ordered set of problem candidates. Each carries short summary, description, proposed category and priority, emergency flag and evidence spans, observed timing, availability, ambiguity reasons and missing information. Validate the spans against the captured revision. Provider message identity, actual party and workspace references, stable item IDs and source revisions come from Stedana. No tool names, authorization flags or commands are accepted from the model. Project each validated candidate into the closed INGEST-002 payload. Keep empty, invalid or conflicting results visible for manual resolution.

For example, one report of a leaking sink and failed air conditioner yields two independently decidable items. Linking the sink to an open issue leaves the cooling item pending. Approving the second item resolves source attention. Replaying the same message returns the original receipts without creating a third item.

## Home → Needs action

Summary-bar expansion shows original evidence, editable proposed facts, matching rationale, uncertainty, related issues, attachments and consequences. Group likely unrelated items for explicit bulk confirmation only. No automatic dismissal. Provide **Missed maintenance request**, corrections and full review from Home and Maintenance. Keep one card per underlying problem, independent of queue entry points. Distinguish an unrelated confirmation from an explicit source exclusion.

A staged preview stays temporary. On confirmation freeze the reviewed revision, admit permitted evidence and bind the governed proposal before any official action. One source can have several stable review items. Allow reviewed split/combine before approval. Each gets one live proposal, independent decision and at most one approved issue consequence. Parent attention remains open until all are accounted for. Preserve undecided siblings when promoting evidence. [INGEST-002](../INGEST-002_DESIGN.md) owns atomicity, optional Communications and concurrent-device recovery.

## Urgent attention

Combine deterministic indicators before inference, tenant urgency, repeated reports, existing context and model interpretation. A model cannot downgrade a local warning. Show **Possible emergency** immediately and suggest urgent priority. Track operator acknowledgement separately from issue resolution and contact with the tenant. Default review timeline is immediate, emphasize at 15 minutes, one bounded repeat at 30 minutes and persistent exception at two hours until acknowledged. Configurable verified-operator email requires opt-in and qualified NOTIFY-001, with a fixed sign-in prompt and no sensitive content. Deduplicate across devices. No tenant/vendor communication, emergency dispatch or detection guarantee.

Measure independent source, processing, classification and business coverage. Sample likely unrelated cases with authorized operator review and reconcile missed issues against manual source references. Suspend faulty prioritization on a confirmed emergency miss while preserving urgent manual visibility. [Evaluation gates](evaluation-and-release.md) include ambiguous and adversarial cases.

**Effort** 17–28 sessions manual, 20–33 more for one automatic route. External approval time is separate.
