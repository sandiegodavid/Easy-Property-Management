# Workflow B · Lease intelligence

[Files](../../modules/files.md) · [Lease](../../modules/leases.md) · [Finance](../../modules/finance.md) · [Late fees](../../modules/late-fees.md)

**Add lease → Upload and extract** or **Enter manually**. For an existing lease, select linked documents. Show analysis status on Files, unresolved work on Home, citations and questions on Lease and discrepancies on Money. Stedana answers about evidence and recorded facts. It does not determine enforceability.

```mermaid
flowchart TD
  U[Scoped upload] --> F[Immutable Files evidence]
  F --> T[Local parse, quality and redaction]
  T --> E[Extract proposed facts]
  E --> C[Validate citations and effective dates]
  C --> H[Human review]
  H --> L[Approved facts and Lease draft]
  L --> M[Deterministic mismatch checks]
  Q[Question and as-of date] --> S{Current supported fact?}
  S -->|Yes| D[Deterministic answer]
  S -->|No| B{Complete safe document set?}
  B -->|Yes| P[Full context and cited answer]
  B -->|No| X[Show uncertainty]
  P --> V[Verify every assertion or abstain]
```

## Intake and quality

Lease intake owns a stable intake ID, chosen property/space, revisions, permitted Files associations, extraction runs, candidates, corrections and resulting lease ID. Provide that owning context before upload. Never fabricate a tenant, rent or occupancy date. On confirmed creation link existing logical files without duplicating bytes. Keep an unfinished form with retry, discard and governed cleanup. Link failures leave the intake resumable. Abandonment retires temporary analyses under [retention rules](security-and-privacy.md) and respects linked evidence and holds.

Start with English text-based US residential PDFs. Accepting a file for storage does not qualify it for inference. Inspect size, type, text layer, page count and integrity. Use isolated local parsing with no arbitrary network access and bounded CPU, time, memory and decompression. Later use local OCR on scanned or mixed pages, then qualify image scans and DOCX separately. Password-protected, handwritten, damaged or unsupported inputs get manual entry or replacement. Never send a raw lease to external OCR.

Show per-page failures including rotation, missing or empty pages, uncertain amounts and disagreement between rendered and extracted text. Preserve original, extraction revision, normalized spans and reversible local mapping to page coordinates. Resolve parties and addresses locally. Remove signatures, identifiers and PII from text, metadata, questions and outgoing citations. If reliable clearance fails, stop external inference. No signature authentication or invented actual occupancy.

## Record contracts and operator controls

| Record | Minimum contract |
|---|---|
| Document set | Lease/intake, set revision, logical file and verified content identity, link status/revision, type, execution and effective dates, applicability, explicit clause-level replacement relationships and operator confirmation |
| Candidate fact | Stable ID, field path, original wording, normalized value and rule, applicable interval, source revision, citations, run, validation, decision, operator correction and resulting domain reference |
| Citation | File ID, content hash, page, section where available, text range, matching excerpt, extraction revision and coordinates when available. Bind redacted offsets back to authorized originals locally |
| Question | Lease, as-of property-local date, document and term manifest, intent, route, answer status, claim references, conflicting sources and omissions |
| Mismatch | Fact and domain revisions, applicable period, amounts and basis, comparison rule, severity, review disposition and replacement lineage |

Extract term dates and type, USD amounts, rent frequency/due day, proration, deposits and return conditions, recurring charges, late fee terms, utilities, occupancy, pet/smoking/subletting rules, insurance, notice, renewal, termination and maintenance responsibilities. Preserve unsupported complex conditions as cited observations. One or more verified citations per asserted fact. Reject fabricated or unrelated excerpts. A located span still needs to support the claim. Display the exact original page and highlight it on click.

Show existing versus extracted values, affected dates, sources and missing items. Separate proposed, confirmed, corrected, rejected and superseded decisions from evidence states (explicit, not stated, not applicable, ambiguous, conflicting, unreadable, unreviewed). Silence about pets does not prohibit them. Accept compatible fields together on a new draft. Freeze the manifest, confirm identity and required inputs and submit through Lease with original-result recovery. Accepting extraction never executes a contract, changes occupancy, assesses a fee or posts money.

Preserve wording alongside normalization. A confirmed inclusive December 31 ending maps to January 1 exclusive internally. Use integer cents. Separate obligations, receipts and deposits. Signed clauses remain read-only after execution. Show unsupported correction paths as open review. Operating notes cannot amend a contract.

## D2 confirmation and recovery

Lease owns one **Create reviewed draft** command. Bind its key and canonical digest to intake ID and revision, exact set membership, file IDs, verified hashes, purposes and link revisions, selected facts, corrections, citations, participants, term and target revisions. Prepare and verify content outside the writer transaction. Show the exact facts and files before confirmation.

1. Authenticate and check the composite receipt before freshness checks. Same key and payload returns the original draft, fact decisions and link IDs. Changed reuse conflicts. Enforce one resulting draft per intake across competing keys.
2. In one immediate workspace transaction recheck intake, membership, content identities, file availability, eligibility and approval revisions. Use caller-owned Lease creation and Files link operations. Commit the draft, term, participants, approved facts and citations, exact reviewed links, governance decision, intake completion, correlated audits and composite receipt together. No independent create followed by public link calls. An ordinary Lease creation receipt cannot prove completion.
3. On failure roll back every effect, including subordinate receipts. Preserve uploaded originals and unfinished review. Show stale membership for re-preview or allow a safe retry of unchanged input. After response loss recover the composite receipt by key before another attempt. Test second-link and audit failure, changed membership without a Lease revision change, concurrent confirmation, lost response and restored receipt. Require one complete draft or none.

## As-of answers and amendments

The operator confirms the base contract and applicable signed addenda, amendments, renewals and effective intervals. Exclude unsigned offers and unrelated files. Order explicit dependencies, apply overrides only to affected provisions and dates, and surface conflicts, cycles, missing documents or unknown authority. Upload date and latest signature alone never settle precedence. A July rent amendment leaves March and an unchanged pet clause intact. A new upload can change the set without changing Lease revision. Recheck link membership, hashes, applicability, term and set revisions on use. Mark affected facts and previous answers stale without rewriting them. Until amendment handling qualifies, block definitive answers for ambiguous bundles.

1. **Ask about this lease** offers common questions and scoped follow-ups. Clear conversation context on lease change. Default to today at the property, with visible historical/future dates. Use recognized intent and approved structured facts first. No inference for known lookups. A qualified intent classifier may help only if needed.
2. Otherwise use complete redacted applicable text with explicit precedence, page and section anchors. Initial experiment boundary is ~20,000 total input tokens including instructions. Respect the smaller qualified context limit and reserve output space. Never silently truncate. Missing support returns an explanation and source review.
3. Show the answer first, effective date, qualifications and clickable citations. Distinguish recorded and contractual amounts when they disagree. No external law lookup, eviction advice, deposit adjudication or legal conclusions. Retain private recent questions for up to 30 days, invalidate on source changes and require review to retain a finding as a business note.

## Reconcile without changing money

Compare the confirmed document to the applicable signed term, then to actual tracked Finance expectations or policy. Check base rent, due schedule, charges, deposit agreement versus activity, late fees, utilities, contract end and amendment dates. Distinguish untracked periods, proration differences, early departure, prepayment and unpaid obligations. An owner-paid utility may be reimbursable. No inferred debt.

On approval, relevant document or financial change, effective-date transition or superseded decision, recompute deterministically and reconcile periodically. Show confirmed difference, possible difference, missing setup, insufficient evidence or reasoned exception. Open amendment review, eligible draft edit, affected-period preview, exception or rejection. Preserve immutable expectations, actual receipts and signed history. A new contractual late-fee clause still requires Finance policy confirmation.

## When retrieval earns its cost

Compare A structured only, B structured + complete text, C structured + deterministic section filtering and D structured + semantic retrieval and reranking on identical held-out cases. Measure applicable clause recall, missed amendments, answer correctness, citation support, abstention, privacy, input tokens, cost per supported answer, P95 and maintenance burden. Keep B unless an alternative preserves safety and material accuracy and delivers measured benefit. Test long HOA CC&Rs, portfolio-wide questions and years of messages separately. Filter authorized candidates before search, read selected documents comprehensively when feasible. Try SQL and SQLite full-text search before embeddings. No vector database or broad chat at launch.

**Effort** 44–75 sessions across D1–D8 in the [plan](delivery-plan.md). Later qualify invoices, quotes, certificates of insurance, HOA notices, utilities and finally internal-only W-9 identity handling. No universal interpreter or generic drafting.
