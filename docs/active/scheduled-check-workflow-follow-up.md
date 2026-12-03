# Scheduled checks workflow follow-up

December 5, 2026. Audit findings implemented. [Delivery checkpoint](#delivery-checkpoint) · [Original audit and branch matrix](../ui/scheduled-check-workflow-verification-2026-12-05.md) · [FIN-007](../modules/finance.md#prepaid-checks) · [Architecture](../ARCHITECTURE.md) · [Operator experience](../ui/operator-experience.md) · [Manual](../../manual/money.md#scheduled-prepaid-checks).

## Batch 1 — Protect payment and date decisions

| Slice | Priority | Acceptance |
| --- | --- | --- |
| 1.1 Receipt adoption | P1 | Show the candidate receipt's recorded date, amount, safe masked reference and link to inspect it. Finance checks adoption rules in the same transaction that links the receipt and dismisses the reminder. Decide how to handle a receipt dated before the printed date, a different receipt/deposit date, or conflicting references. Prefer directing demonstrably incorrect entries through the existing receipt correction while the check is still scheduled. Retain explicit confirmation when the evidence is compatible and an optional reference is missing. Preserve the original command on retry. |
| 1.2 Local calendar and transition review | P2 | Use the property date already read by the form for payer eligibility and date defaults. Show check and deposit date bounds before submit, and expose the prospective reopened balance on return if Finance can supply it from the linked allocation. Revalidate at write time. Recheck open queue/detail views when a property passes midnight or a ledger changes. Keep browser timezone and displayed dates independently testable. |
| 1.3 Exceptional correction | Decision | Keep the distinction between a real bank return and mistaken data entry. Decide whether an erroneous deposit/date/receipt link needs a separate audited correction. Decide whether an explicit historical path should allow recording a check actually deposited when its payer was eligible, after the payer leaves, and how replacement should work where the original payer remains ineligible. Keep existing lifecycle and payer rules until those decisions are made. |

## Batch 2 — Surface actionable work and bound reads

| Slice | Priority | Acceptance |
| --- | --- | --- |
| 2.1 Actionable first | P2 | Surface **Ready to deposit** and materially blocked checks before future checks and history can consume a page. Consider independent paging for work and history. Make it apparent when more work exists, and keep the oldest actionable date easy to find. Show the rental alongside the payer on multi-rental cards. Explain the difference between reaching the printed date and being able to deposit. Reuse Finance's existing next-action projection and avoid a read per card. |
| 2.2 Narrow scope in SQL | P2 | Apply property/rental scope before building action context. Bound eligible-date scans or measure and justify the alternative in design. Use the same single captured instant within a response. Test sparse property, rental and eligibility filters at several sizes and verify stable tie-breaks. Bind continuations to filters and specify what happens on eligibility or ledger changes between pages. Benchmark before adopting extra indexes or a separate read model. |
| 2.3 Filters and return | P3 | Make **Clear filters** reset the list filters while preserving intentional lease context. Recover dependent choices when changing property or rental. Verify keyboard disclosure on both ordinary links and active-filter deep links. Restore group page and card focus when returning from a check. A direct check URL should offer a Scheduled checks fallback. Put retry beside unavailable check details and scope/choice data. Keep filtered-empty and unavailable states distinct. |
| 2.4 Find the eligible period on long leases | P3 | Verify scheduling past the first 100 expectations. Make an eligible period discoverable via a bounded search or continuation, and keep the exact eligible period when opening the command from that period. Surface a reason when the period has previous check history and direct the operator to eligible replacement. |

## Batch 3 — Close recovery and history gaps

| Slice | Priority | Acceptance |
| --- | --- | --- |
| 3.1 History and reminder continuity | P3 | Verify that check, linked receipt, rent period, reminder task and predecessor/successor links explain the current state together. When a partial payment, ended participation or unavailable rent period blocks deposit, surface the current review step in Home and Tasks. Prefer the existing Finance projection over new cross-module writes or silent reminder cancellation. Leave dismissed reminders dismissed and retain their audit history. Confirm that a returned check can be replaced when its original period and payer still qualify. |
| 3.2 Verify every command and boundary | P3 | Extend existing tests only where the matrix below leaves a gap. Preserve distinctions between expected validation, stale revision, definitive conflict, failed read and unknown write outcome. Keep FIN-001 income and outstanding rent, FIN-003 reporting and Tasks aligned after each lifecycle action. |

## Validation matrix

| Boundary | Cases to verify |
| --- | --- |
| Happy paths | Schedule → deposit → return → replace. Schedule → void → replace. Explicitly adopt a compatible receipt → return it. Partial cash, full cash, check receipt and unavailable-period next steps. Verify Home/Tasks links, exact rent balance and date-based reports. |
| Invalid combinations | Wrong, missing or inactive payer; mismatched property/rental; partial, paid, voided or prorated expectation; longer histories; duplicate receipt and explicit adoption; insufficient chronology; already-linked receipt; incompatible replacement and twice-replaced predecessor. |
| Property dates and operator UI | Different browser and property days, both sides of the property midnight boundary, earlier deposit/return dates, future dates, reopening a form after changes, keyboard disclosure and focus restoration, narrow screens and older items on later pages. |
| Concurrency and rollback | Revalidate after another rent payment, payer update or competing check action. Lose responses and replay schedule, deposit, return, void and replace. Inject Tasks or audit failure and confirm no partial check, receipt, allocation or reminder writes. |
| Persistence and restore | Encrypted backup and restore with check states, received/printed/deposit/return dates, lineage, reminder states, linked active/reversed receipts, and original operation receipts. Validate invariants and replay without duplicate operations. |
| Performance | Measure SQL counts and latency across several portfolio sizes for sparse scope, large history, first queue page, and continuation. Verify Home and list projection agree for the same property-local dates. |

FIN-010 owns returned-check fees. Payment execution, bank feed reconciliation, multi-period or partial instruments and physical check images remain outside this follow-up.

## Delivery checkpoint

December 5, 2026.

| Slice | Delivered |
| --- | --- |
| 1.1 | Adoption requires the recorded receipt and deposit dates to match and the date to be on or after the printed check date. When both references have visible digits, the overlapping suffix must agree. Compatible receipts with a missing reference still require explicit confirmation. Review shows the date, amount and masked reference and links to the source receipt. An incompatible receipt links to its existing correction workflow before the check is deposited. An original command replay preserves the recorded result. |
| 1.2 | Payer options use the requested property's effective local date. Forms explain date bounds and the rent amount reopened by a return. The first queue page and detail refresh while open. Finance keeps final authority at submit. |
| 2.1–2.2 | The work queue orders scheduled checks whose printed date has arrived before future instruments and history. Scheduled checks within those bands use the earliest printed date first. The directory projects ready versus blocked work from Finance. Property, rental and printed-date filters run before page projection, using one clock instant. Continuations are bound to the filters and use live keys. **First results** refreshes the ordering after changes since the previous page. |
| 2.3–2.4 | Check filters follow the URL and retain lease context on reset. Within-page group paging and return focus use the check card and URL. A direct detail links back to Scheduled checks. Scheduling can load additional 100-period pages and open an exact later period directly. |
| 3.1 | Home enriches visible linked check reminders in a single batch on its read snapshot. Task detail shows the same Finance review reason. The underlying reminder and its history stay in Tasks. |

Slice 1.3 remains a product decision. The documented validation matrix retains longer-running fault and deployment cases.

| Verification | Result |
| --- | --- |
| Packaged Chromium | 13 passed. Covers check receipt linking and mismatched-date guidance, property-date payer selection against an earlier device date, loading later rent periods, filter reset, lifecycle changes, Home and Task review text, and adjacent Money scopes. The rental-filter cases use a selected property with multiple rentals. |
| Focused backend | 39 passed across Finance, Tasks and Home. Coverage includes conflicting receipt dates and references, exact replay, replacement restore, bounded queue ordering, and continuation scope. |
| Queue probe | At 1, 5, 10 and 26 checks, one-property scope used 11 SQL statements at each size, down from 11, 33, 56 and 144. Rental scope combined with eligibility also used 11 at each size. In the 26-check queue, the ready instrument appeared on page one and the continuation had no overlap. |
| Repository checks | Ruff lint and format, frontend lint, formatting and type checking, generated contract reproducibility and packaging passed locally. |
