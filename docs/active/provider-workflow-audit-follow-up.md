# Provider workflow audit follow-up

Implementation and focused validation are tracked in the [delivery checkpoint](provider-workflow-checkpoint.md). [Original audit](../ui/provider-workflow-test-results-2026-12-06.md) · [Provider contracts](../modules/providers.md) · [Maintenance contracts](../modules/maintenance.md) · [Operator manual](../../manual/portfolio-and-people.md#providers-and-categories)

Party owns identity and contacts. Provider owns the profile, IDs, category assignments and manually recorded context. Maintenance owns quotes, assignments and work journals. Money owns paid expenses. Keep the existing transactional boundaries, role and archive guards, and original-operation recovery. Service labels and Provider, Maintenance and Expense categories remain distinct. External reputation links stay manual and are opened only by the operator.

## Batch 1 · Repair entry, readiness and recovery

| Priority | Improvement | Acceptance |
| --- | --- | --- |
| 1 | Offer **Use an existing person or business** from Add provider. | Search eligible shared identities by name and show role, lifecycle and enough non-sensitive contact context to distinguish matches. Open an existing Provider or offer to restore an archived role. Designate an eligible Party without duplicating its identity or rewriting contacts. For a genuinely different same-name Party, disclose the match and bind the operator’s confirmation to the reviewed candidate and current name. Preserve the new-role form on return. |
| 2 | Let an incomplete profile be saved without an official ID. | On create, designation and edit, allow zero IDs and removal of the last ID. The details show whether the profile has the ID needed to assign work. Quote recording continues to work with an incomplete profile. Full numbers remain optional and masked by default, and IDs do not imply licensing or qualification checks. |
| 3 | Put assignment readiness next to the action and return to the same draft after setup. | After selecting a provider, show its eligibility, preference and relevant quote. For a missing ID, link directly to the owning ID editor, preserve the Maintenance draft, return to the same issue and recheck readiness. From **New provider**, return with the saved Provider selected when eligible. Disable Assign for known invalid or unknown eligibility while leaving draft recovery available. Keep server guards for changes between review and commit, and retain avoid override, direct assignment, and reassignment confirmation. |
| 4 | Offer only usable category actions. | Hide already active assignments from Add category. Distinguish **Restore assignment** from **Restore category** when one or both are archived. Show the reason and the catalog handoff with return context. A concurrent rename or archive refreshes the specific catalog context and preserves the Provider form. Do not bypass either revision check. |
| 5 | Isolate source outages and keep recovery available. | Load catalog data only where it affects the form. A category outage does not block profile, service, reference, or other independent edits. Failed Provider/property/catalog pickers show a local retry and retain entered values. A pending original submission remains checkable when an optional read or the live source cannot be loaded, subject to workspace authorization. |

## Batch 2 · Make lifecycle and history usable

| Priority | Improvement | Acceptance |
| --- | --- | --- |
| 6 | Show archive impact before confirmation. | Surface current Maintenance engagements by issue, with next actions. Existing engagements and history stay intact on Provider archive. Explain the effect on future selection. If separate Party archival blocks restore, link to the owning Party action and let the operator return. Restoring a Provider does not restore individually archived children. |
| 7 | Restore contextual history on Provider and category records. | Show bounded, lazy History for the profile, catalog entries and child records including reputation links. Show revisions as readable changes instead of internal counters. Preserve archive/restore reasons and source links, with masked IDs and existing redaction policy. A History read failure stays local. |
| 8 | Restore list and action context on return. | Preserve provider search, filter scope, cursor, applied values, scroll and focus from details, contact/profile forms, category links and maintenance history. Treat **Show archived records** as a replace-style filter. Restore current values on browser Back/Forward, and give stale cursors a clear restart that retains filters. |
| 9 | Make Provider context visibly read-only when required. | Hide write CTAs in empty, archived or read-only views where they are unavailable. Keep contact details and archived records readable. Show one relevant capability message instead of repeating it for each section. A manually entered edit URL remains server-gated. |
| 10 | Identify what each work view covers. | Distinguish open Maintenance engagements, Maintenance journal entries and manually entered other work. Use a named Property picker and show names on retained work even outside the first picker page. Property-scoped results either explicitly say they cover manually recorded other work, or include the intended Maintenance sources by an agreed read contract. No new financial or engagement state is derived. |

## Batch 3 · Improve scanning and qualify the branches

| Priority | Improvement | Acceptance |
| --- | --- | --- |
| 11 | Improve directory search and navigation. | Put common filters first. Show the count of active advanced filters, readable selected service and area labels, and visible scope for archived/stale category filters. Distinguish a page count from a total. Provide Previous and Next within the same filter scope. Use bounded search for large Provider and property pickers and retain already selected entries. |
| 12 | Make contact, references, and Provider follow-ups easier to revisit. | Use named actionable phone and email links on references. Keep the shared contact editor and expose its return purpose. Add a direct way to revisit provider-linked Tasks and Conversations from the detail page, with no cross-role identity duplication. Retain safe external-link behavior for reputation sources. |
| 13 | Update workflow copy, manual and acceptance contracts. | Use Add provider consistently, label fields by what the operator chooses, and name the outcome and next action in saved screens. Repair tests that rely on retired labels, route internals or the pre-guard quote-withdraw behavior. Replace missing History assertions with live contextual-read contracts after the History gap is addressed. |

## Verification matrix

| Area | Required proof |
| --- | --- |
| Identity and IDs | Create individual and business with zero or multiple IDs, designate existing Party, decline or confirm a same-name duplicate, restore archived role, remove last ID, mask/reveal and redact history. |
| Maintenance and Money | Quote incomplete profile, direct/quoted assignment, avoided Provider override, add-ID and new-Provider draft return, concurrent archive/change, reassignment and withdrawal after ending, journal correction/evidence, expense paid/read separation. |
| Categories and child records | Create, edit, archive and restore catalog and each child family. Check distinct parent/child revisions, duplicate and foreign-child rejection, unavailable catalog/property cases and archive-source history. |
| Durability | Lost before and after commit, resume after refresh and source read outage, original receipts, changed-payload conflicts, rollback of profile plus initial category assignments, encrypted backup/restore and metadata redaction. |
| Read and interaction | Search and paging past a picker page, query budget and N+1 protection, archived/read-only actions, browser Back/Forward plus focus, narrow and wide layouts, unavailable versus empty data, no external requests during ordinary reputation reads. |
