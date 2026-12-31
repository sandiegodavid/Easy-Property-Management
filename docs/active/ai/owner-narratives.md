# Workflow C · Monthly owner update

**Conditional sketch · 8–15 focused sessions after reporting prerequisites.** [Owner-reported rent](../../modules/owner-accounting.md) is implemented. [Owner accounting A–D](../owner-accounting/README.md) provides the authoritative frozen owner statement including eligible OWNER-005 fees and OWNER-002 settlements. RPT-002 remains an additional narrative prerequisite. OWNER-001 supplies its own deterministic summaries and source references. The optional narrative never gates a statement or its basic deterministic summary.

```mermaid
flowchart LR
  S[Ready owner statement] --> F[Recipient-scoped facts and deltas]
  M[Authorized work and occupancy] --> F
  F --> R[Redact and draft]
  R --> C[Validate claim references]
  C --> H[Operator review]
  H --> A[Approved version]
  A --> P[Separate manual delivery or portal publication]
```

1. **Statement → Draft owner update** after reconciliation. Start on demand. Optional monthly background preparation creates a pending item only. Exclude unsupported sections and keep quiet months short.
2. Build one frozen package per owner, authorized property set, period and statement revision. Each fact has an opaque ID, kind, interval, amount in cents or approved observation, source revision, allowed recipient and comparison basis. Include collections, significant cost movements, verified repairs, occupancy, disbursements, upcoming items and owner decisions only where supported. Do not infer shares from mixed ownership. Pending claims contribute nothing, linked receipts count once, voids and corrections follow the statement.
3. Stedana computes all financial values and comparisons. Redact PII and use opaque property aliases. The response contains ordered sections of draft clauses with fact references for **every material assertion**. Prefer deterministic substitution of numbers and authorized labels. Validate exact amounts, periods, arithmetic, scope and causal support. “The largest expense was a heater replacement” requires a ranked expense. It cannot establish why the heater failed.
4. Show source links to the operator, flag unsupported claims for removal, preserve edits and recheck the final text. Block unresolved or cross-owner content. Approval does not publish. Recheck grants on separate delivery. PORTAL-002 exposes only permitted references. No portal dependency for operator preview. A changed statement or supporting record invalidates approval for further publication. Preserve delivered versions, compare corrections and require fresh review.

Test co-ownership, historical transfers, refunds, empty periods, stale approvals, retry after lost response, portal revocation and unauthorized links. No bulk sends, invented forecasts or private notes. Compare against a deterministic summary over two reporting cycles using [pilot gates](delivery-plan.md).
