# Leasing workflow remediation

Implementation and verification are tracked in the [delivery checkpoint](leasing-workflow-remediation-checkpoint.md). See the [workflow findings and evidence](../ui/leasing-workflow-review.md). Keep the existing lease, inspection, finance, and recovery contracts. Change the entry points, presentation, and handoff labels. A saved-record confirmation should identify what changed and offer the next relevant step.

The [follow-up design](leasing-workflow-follow-up.md) covers remaining improvements after this delivery, including changes that require their own review of source contracts.

| Priority | Slice | Acceptance |
| --- | --- | --- |
| P1 | Find and create a lease | Operators can find a lease using named property, rental, tenant and status. From a rental, that rental is preselected. Standalone creation has a dependent property and eligible-rental picker and a tenant lookup. It accepts dollars, shows date meanings, saves unfinished input, and resumes with the same selections. Replacement prefills retained context, identifies the lease it replaces, and requires review. Directory lookup uses a bounded query with stable pagination and no per-card reads. |
| P1 | Show the next action on the lease | The heading identifies property, rental and lease. Drafts show the missing signing prerequisites and one signing action when ready. Terms, participants and documents have nearby edit actions. A signed lease distinguishes scheduled and current occupancy and shows conditional start correction and void actions with their consequences. |
| P1 | Connect rent setup and reporting | A signed lease shows the next rent step based on the recorded schedule. Unknown and unavailable reads offer retry. The transaction links preserve the lease, period, and return path. The reporting handoff names the property and preserves the selected dates so property totals have an explicit scope. |
| P2 | Guide renewal and exit | Renewal options show due date, decision, and successor draft after exercise. Normal end and early termination share an exit summary. Proposal acceptance requires an eligible proposal. Completion shows the agreed and actual dates and prompts for unfinished inspection or deposit work where applicable. |
| P2 | Simplify inspections and evidence | A lease offers the action appropriate to its move-in and move-out inspections. Drafts can be resumed and comparison names any report still needed. Evidence is associated with the right record. Acknowledgment, report finalization, lease end, and deposit decisions stay independent. |

## Validation matrix

| Scenario | Focused verification |
| --- | --- |
| Common and alternate paths | Create residential and commercial leases, including from a selected rental. Verify replacement, start correction, future occupancy, normal end, exercised/closed renewals, accepted/closed termination requests and move-out. |
| Incomplete or stale state | Reject missing signing prerequisites, overlapping occupancy, changed records, foreign participants, and invalid proposal selection. Entries remain visible. A failed read has an unavailable state, with no enabled action that assumes a zero balance or empty schedule. |
| Interrupted writes and persistence | Resume saved forms and reconcile a lost response without duplicate leases, proposals, rent periods, or evidence. Check stored dates and monetary values against formatted input and ensure a rejected action has made no partial lifecycle change. |
| Scope and query cost | Verify cursors, filters and named records with multiple leases per property. Validate property-report versus lease-transaction scope, and preserve range, scroll, and focus on return. Check directory and picker request counts on a multi-page fixture. |
| Responsive treatment | Test keyboard-only operation and narrow viewports in both themes. Confirm the primary action is reachable and conflicts and save confirmations are announced. |

The [leasing manual](../../manual/leases-and-inspections.md) documents the current operator paths.
