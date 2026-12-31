# OWNER-001 · Owner statements

**Release D · planned.** [Sequence](README.md) · [Backlog](../../FEATURE_BACKLOG.md) · [Required invariants](FINANCIAL_INVARIANTS.md) · [Cutover gate](../onboarding/ONBOARD-003_DESIGN.md) · [Files](../../modules/files.md) · [Portal plan](../PORTALS_IMPLEMENTATION_PLAN.md) · [Optional narrative](../ai/owner-narratives.md)

A recipient should understand a distribution in 30 seconds, verify material figures in three minutes and trace a question to its source. Default to a consolidated monthly statement per owner with individual property sections. Allow separate property statements from the same facts. A narrower recipient authorization requires a separately approved scoped edition.

## First page and detail

Use the management company name, optional logo, contact details, website, one accessible accent color and standard closing message. No mandatory platform advertising. Use restrained typography, page numbers, statement ID, version, period, issue date, property count and currency. Keep it legible in grayscale. Example for one wholly attributable property with all events in June:

| June · Elm Street | USD |
|---|---:|
| Operating receipts | 8,000.00 |
| Net paid expenses | −1,500.00 |
| Operating result | 6,500.00 |
| Management fees assessed | −640.00 |
| Result after assessed fees | 5,860.00 |
| Opening funds held | 1,500.00 |
| Manager receipts less funded expenses | +6,500.00 |
| Fees actually withheld | −640.00 |
| **Paid to you June 30** | **−5,860.00** |
| **Closing funds held** | **1,500.00** |
| Included operating reserve | 1,500.00 |
| Available for additional distribution | 0.00 |

Use separate performance and custody panels. Label the mixed basis of the result after assessed fees. A deterministic summary could read “You received $5,860 on June 30. Your manager retained $1,500 for the operating reserve.” For a pending payment say approved, pending and completed amounts explicitly. Never infer that authorization paid the owner.

Show period-end balances as of the local cutoff. A June 30 closing balance of $3,000 followed by a July 5 payment of $2,500 remains $3,000 at June close. A separate dated subsequent-events panel may show $500 remaining after that payment. Count the cash outflow only in July.

### Supporting sections

- **Performance by property.** Show rent, eligible other receipts, late fees received, paid expenses and dated refunds. Distinguish amounts received directly by the owner. Show only attributable amounts unless the owner may view whole-property activity. Explain their allocation without revealing another owner's interests.
- **Funds and distributions.** Reconcile opening to closing using the [shared equations](FINANCIAL_INVARIANTS.md#1-reconcile-four-different-questions). Break down reserves, funded targets, shortfalls, expense commitments, pending payouts and availability. Show contributions and transfers outside income. Explain owner-paid expenses, manager-funded advances, repayments and balances separately.
- **Management charges.** Show eligible basis, service period, applicable terms, percentage/minimum, adjustments, direct collections, withholding, credits, refunds and outstanding amounts. Source [fee rules](OWNER-005_DESIGN.md) and [payments](OWNER-002_DESIGN.md) independently. Never deduct a charge twice.
- **Rental activity.** Use authorized unit labels by default. Show confirmed occupancy, vacancy and unknowns, optional lease events within 60 days, significant completed repairs, approved work and owner decisions. Separate estimates from expenses. Include outstanding rent and deposit obligations only with reliable historical reconstruction or a visibly dated frozen supplement. Omit unsupported optional facts. No predictions.
- **Notes and sources.** Include reviewed statement-wide and property messages, distinct from private notes. Provide a transaction register with stable statement references, plus a selected evidence index. Operators can trace a total through original versions to a receipt, charge, expense or repair. Owner references contain only recipient-approved facts. Use simple comparable-period deltas only where period, scope and coverage agree. Leave advanced analytics and AI explanations independent.

## Prepare, review and issue

1. From Monthly owner review, Owner money → Statements or the selected owner choose period and scope. Prepare one or a selected eligible batch asynchronously. Show progress, individual blockers and results. Expose a watermarked **Draft activity review** when incomplete. Keep routine tasks navigable while rendering.
2. In a consistent source snapshot validate effective relationships, applicable financial terms, opening positions, income and expense coverage, disbursements, fees, evidence obligations, unresolved outcomes and current revisions. A zero-activity period can be complete. Missing entitlement, material balances, incomplete classifications, required evidence or uncertain payment outcomes block finalization. Reconciled pending payments can be disclosed. Record explanations for optional missing evidence. Explicit exclusions cannot conceal a material gap. Require S12D for cutover portfolios.
3. Present the exact planned recipient content with scope, warnings, calculations, messages, branding and individually selected evidence. Exclude personal contacts, IDs, screening data, banking information, internal communications and unauthorized co-owner facts. Require explicit authorization for tenant names. Default to no shared evidence. Permit a separately reviewed redacted copy with private lineage. Its filename does not prove safe redaction.
4. Generate a private final candidate without a draft watermark. Mark preview state in the surrounding UI. The approving operator reviews those exact bytes. An editable draft export, if offered, remains visibly watermarked. Revalidate inputs and approval before issue. Edits or relevant source changes discard the candidate approval. Never remove a watermark by re-rendering after approval.
5. Administrator or Primary finalizes the exact snapshot and PDF. An ordinary Editor can prepare and propose. Solo approval is allowed. For batches show each scope, amount, warning and artifact preview, bind the approved selection and isolate exceptions. Process each statement atomically through authenticated chunks. A finalized version cannot be edited.
6. **Download PDF**, **Download supporting package**, **Record manual delivery** and later **Publish to owner portal** are separate authorized actions. Never infer delivery from operator download. No automatic send. Support manual channels and unsuccessful attempts with intended recipient, version, timestamp, actor, optional reference or evidence. Distinguish reported delivery, publication and actual observed views.

Draft → needs review → ready → finalized. A ready candidate can return to review. A final version can be superseded or withdrawn. Track distribution of the document separately. Home groups overdue preparation, exceptions, delivery failures, corrections and owner questions. OWNER-004 concerns can link an exact version and item. A concern never changes a financial record.

### Publication and correction

The initial delivery is PDF and optional ZIP with selected authorized documents, PDF index and machine-readable manifest. Include statement version, period, disclosure-safe document identifiers, display names, content verification values and package creation time. Exclude storage keys, internal IDs unrelated to the recipient, system URLs and credentials. Verify original approved bytes on retrieval. For missing selected evidence identify omissions and require explicit acknowledgment for a clearly marked partial package. An unavailable PDF cannot be replaced by an unlabeled regeneration.

Recheck purpose-specific access on generic File, search, preview, range, linked evidence, package and portal paths. Internal read access does not authorize original PDF download. Approvers alone authorize external packages. Later portal delivery requires explicit publication and an active grant for the exact recipient, entire property set and historical period on every retrieval. A grant for two of three properties cannot unlock the consolidated PDF. After withdrawal or grant loss deny further disclosure, including cached links. Already downloaded copies cannot be recalled.

Detect material change through a dependency index including newly entered backdated facts. Flag affected drafts, payouts, issued periods and successor opening balances. Block fresh ordinary disclosure of affected versions pending review. Distinguish erroneous June expense ($500 corrected to $350) from a genuine $150 July refund. The former requires a June revision with +$150 impact and subsequent opening review. The latter stays in July. Preserve the prior version and compare figures and explanations. Link predecessor, revised date and reason. Review later periods in order. Never auto-reissue or reverse actual payments. A corrected opening shows prior reported closing, correction bridge and reconciled opening exactly once. Withdrawal requires approval and a reason. Preserve all disclosure evidence. Authorize delivery of a replacement separately.

## Persistence and artifact boundary

Use statement, candidate, preparation job, review, version, impact, withdrawal, publication, delivery and download resources under the [shared API](FINANCIAL_INVARIANTS.md#3-command-and-concurrency-contract). Persist an owner/period record, normalized property scope, immutable versions, source IDs and revisions, account and period coverage versions, selected document identities, approval and actor references, supersession, correction impact and separate disclosure history. Freeze a validated versioned structured snapshot with labels, amounts, formulas, terms, dates, notes and branding. Retain the approved PDF via a protected managed File association. Do not embed the entire document in SQLite. Prevent conflicting concurrent current versions for the same scope.

Prototype ReportLab with the proposed layout before committing to a dependency. Test embedded font coverage, long names, Unicode, page breaks, total alignment, branding, accessible reading order, memory and wheel footprint. Compare WeasyPrint only if required. No external rendering service.

1. Capture bounded facts on one connection. Render outside the write transaction using controlled templates, approved assets and escaped text. Use private temporary storage for candidates and packages. Never render remote links. Preserve content identity, source fingerprint, job progress and cleanup state.
2. On explicit approval, verify exact bytes, publish through Files and retain its operation-owned rollback/cleanup lease. No remote I/O under the business writer. Recheck live authorization, restored generation, disclosure scope, source revisions and candidate identity under the final transaction. Commit version, file link, provenance, audit and receipt together. Never expose partially published artifacts.
3. On interruption reconcile the original key and orphaned publication before cleanup. Preserve failed-job details without private content. After restore validate links, version and availability independently. Do not restore publication rights from an old snapshot. During degradation block generation and finalization. Only serve historical bytes if independent authorization, integrity and availability can be established without a blocked read. Otherwise fail closed.

## Ordered slices and validation

| Slice | Deliverable and acceptance | Sessions |
|---|---|---:|
| 16 | Recipient-scoped composition, consistent historical facts, coverage blockers, operator drill-down and first-page arithmetic. | 5–8 |
| 17 | Deterministic summary, notes, branding, evidence selection, render prototype, private async preview and mobile review. | 4–7 |
| 18 | Exact candidate approval, protected storage, immutable version, receipts, cleanup and recovery. | 4–6 |
| 19 | Disclosure controls, standalone download, ZIP and manifest, manual delivery and failures. | 3–5 |
| 20 | Impact detection, correction and withdrawal, successor reconciliation, scoped batch review, Home and cross-device qualification. | 4–6 |

| Boundary | Required proof |
|---|---|
| Facts | Reconcile consolidated and allocated property totals, empty month, pending versus unknown, July payment and prior charge corrections. |
| Disclosure | Test changed scope, co-owner data, former owner, private evidence, redacted copy, missing evidence, alternate routes, PDF and extracted ZIP contents. Deny unsupported portal paths until qualified. |
| Failure | Interrupt rendering, fail upload, fail audit after publication, race a source edit and retry a lost approval. No duplicate final version, public candidate or silent regeneration. |
| Persistence | Detect altered snapshots, broken version chains and invalid dependencies. Restore exact issued bytes or show availability failure. Revocation and withdrawal survive recovery fences. |
| Scale | Measure 100 units, bounded source and evidence reads, batch responsiveness, keyboard navigation, printable multipage output and accessible narrow-screen review. |
