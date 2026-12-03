# Security deposit audit follow-up

December 5, 2026. Implemented. [Delivery checkpoint](#delivery-checkpoint) · [Original audit findings and branch matrix](../ui/deposit-workflow-verification-2026-12-05.md) · [Earlier delivery checkpoints](deposit-workflow-remediation-checkpoint.md) · [FIN-008 contract](../modules/finance.md#security-deposits).

## Batch 1 — Protect approved decisions and correction history

| Slice | Priority | Improvement and acceptance |
| --- | --- | --- |
| 1.1 | P1 | Bind approval to the proposal and external facts the operator reviewed. Check that review token inside the Finance write transaction before freezing amounts or evidence. A rent balance change, source reclassification, evidence availability change, or material lease timing change requires fresh comparison and confirmation. Flag an applied rent deduction when its linked rent balance is zero and retain the existing operator decision over deduction amounts. |
| 1.2 | P1 | Protect the refunds used to complete the current settlement, including payments authorized by a predecessor. From either the original or replacement settlement, link directly to the current correction step. Finance rejects a direct payment void while the active completion depends on it. The existing acknowledgement and audit trail remain authoritative. |

**Closed decision (slice 1.3).** A settlement created after an approved or completed settlement was voided may leave the predecessor unlinked. The recorded void reason and settlement notes can explain the correction. Active refunds already recorded on the account still count toward the new settlement.

## Batch 2 — Keep queue scope and reads reliable

| Slice | Priority | Improvement and acceptance |
| --- | --- | --- |
| 2.1 | P2 | Make queue URL, visible filters, counts and results agree after Clear filters, browser navigation and a change of property. In owner context, use a clearly named whole-property handoff and remove the claim that results are owner-filtered. Offer an explicit workspace-wide action. Preserve lease/property scope when that is the entry point. |
| 2.2 | P2 | Replace per-account queue reads with bounded, set-based aggregates and page reads. Reuse Finance's next-step rules for Home and Money. Capture one instant, derive property-local dates from it, and bind continuation to scope and a consistent source view or require a restart when ordering facts change. Verify stage counts and exact balances together. |
| 2.3 | P3 | Add focused retry and partial-result messages to account history and evidence actions. A failed receipt or refund history read identifies that half as incomplete. Retrying preserves the open payment, settlement or evidence row. Account, settlement and report links keep the current context. |
| 2.4 | P3 | Make evidence selection practical for large properties. Filter rental-scoped expenses before paging and keep property-wide expenses eligible. Page inspection choices by lease and allow the operator to include previously reviewed historical comparisons. Preserve the current source preview and authority for eligibility. |

## Batch 3 — Clarify printable and reported amounts

| Slice | Priority | Improvement and acceptance |
| --- | --- | --- |
| 3.1 | P2 | Identify the frozen approval and the live account snapshot separately in the statement. Label approval version and print-as-of time, show actual refund recipients and authorization, and flag superseded or voided versions and missing selected evidence. Verify post-approval receipts, retained refunds from older settlements, and corrected payments on screen and in print. |
| 3.2 | P3 | Recheck agreement between settlement, queue, Home and Reports for the same account and source state. Cover draft and zero-dollar paths, late receipts, partial refund, corrected refunds, archived properties, property-local midnight and period versus current obligations. Add a deposit-specific browser fixture for report obligation filters and linked corrections through version history. |

## Validation matrix

| Area | Required evidence |
| --- | --- |
| Happy paths | New and existing account, zero agreed amount, partial/exact receipt, valid overage, eligible move-out, verified evidence, deductions and credits, zero and nonzero approval and completion, partial refund and linked correction. |
| Invalid and exceptional states | Historical parties and timing, changed source or inaccessible evidence, signed reconciliation and refund limits, incompatible property/rental, expired or changed pagination, and unavailable history or print inputs. |
| Concurrency, retry and rollback | Race an external evidence or rent write after approval preflight; race a refund void with completion; lose successful replies and confirm single commits and unchanged artifacts on failure. |
| Persistence and restore | Round-trip an approved and corrected account with captured receipts, source snapshots, active and voided refunds, and original command receipts. Verify replay on the original revision and persisted invariants. |
| Performance | Set and prove a query ceiling at several portfolio sizes, including blocked draft evidence. Check queue filters, reports, and late-page latency and avoid per-card reads. Isolate the separately reproduced initial Home budget mismatch before assigning it to a producer. |
| Operator UI | Chromium at narrow and desktop widths, keyboard focus return, empty and error recovery, clear filters, exact correction routes, statement print, and hosted mode when an authorized disposable workspace is available. |

Payment initiation, release of deposit funds, statutory date calculation and sharing statements externally require separate product designs.

## Delivery checkpoint

December 5, 2026.

| Slice | Delivered |
| --- | --- |
| 1.1 | Finance checks the proposal fingerprint before any approval write. The command form compares the latest proposal, keeps the draft entries and requires a new confirmation. Approval replay still uses the original command identity. |
| 1.2–1.3 | Finance blocks refund voids while the active settlement is completed. The UI opens that settlement even when a predecessor authorized the payment. Settlement replacement links remain optional and active refunds carry forward. |
| 2.1–2.2 | Queue filters follow the URL and owner links describe whole-property scope. Group and server pagination have separate controls. Finance batches account totals and evidence reads, shares next-step rules with Home, and rejects a continuation if scope, counts or matching rows change. The queue still evaluates scoped accounts to compute exact counts and validate continuation. |
| 2.3–2.4 | Account history and evidence archive offer local retry. Rental and property-wide expenses stay eligible under a rental filter. The inspection picker pages recorded evidence for the lease and offers reviewed historical comparisons on request. |
| 3.1–3.2 | Statements separate the approved calculation from account activity as of the server snapshot. The browser checks print media, refunds authorized by a prior version, later receipts and the report-to-settlement remaining balance. |

All 28 focused Finance tests, 53 Operator and Inspection tests, and 16 packaged Chromium tests passed in disposable workspaces. A restore probe verified frozen evidence, receipt membership, active and voided refunds, and approval replay. The broader Home baseline still fails the one-property initial SELECT-budget assertion by one statement. The same result was reproduced before this change. Hosted verification remains pending.

At page size 1, the queue used 6 SELECTs for 1, 5 and 10 ordinary accounts, down from 8, 32 and 62 respectively. It used 10 SELECTs at all three sizes when every account had a draft blocked on missing evidence. The cursor probe verified that consecutive pages did not overlap and that a change invalidated the old continuation.
