# Owner concerns workflow improvements

Implementation and validation are tracked in the [delivery checkpoint](owner-concern-workflow-remediation-checkpoint.md), including direct attachments and linking recorded conversations to saved concerns. The [Owner management guide](../modules/owner-management.md) describes the existing source rules. The [operator manual](../../manual/maintenance.md#owner-concerns) describes current entry points and workflow. This review is based on source, existing tests, and the recorded operator walkthroughs.

The [follow-up plan](owner-concern-workflow-follow-up.md) covers the 12 improvements after the evidence additions. See the [delivery checkpoint](owner-concern-workflow-remediation-checkpoint.md#follow-up-improvements) for implementation and verification.

## 1. Recording and correcting a concern

| Improvement | Acceptance |
| --- | --- |
| Preserve the starting context | Starting from an owner keeps that owner selected when choosing an eligible property. Starting from a property, filtered directory, or compatible conversation prefills the context already known. Keep a valid selection when another field changes. Explain which selection needs review when the context changes. Preserve the parent, filters and focus on return. |
| Use named, scoped choices | Search properties and owners by name with bounded server results. Show effective client owners for the property and eligible properties for the owner. Default a single eligible owner and, when required, a single eligible rental. Where no owner is eligible, explain how to review ownership without losing input. Keep a known selected name visible on resume. |
| Reveal only relevant fields | General rental keeps the rental optional. Vacancy requires a rental. Lease and Tenant require a rental and an eligible lease period, and only Tenant requires a named participant from that lease. Read lease choices by the selected property and rental, with dates and status. Changing type, rental or lease clears incompatible selections while retaining the narrative. |
| Explain recorded time and historical context | Keep the server-assigned recorded time for ordinary intake. Separate the date a source conversation occurred from the date the concern was recorded. Reserve historical relationships for an explicitly supported correction or historical path. Explain when a saved selection has become unavailable or ineligible. |
| Make source evidence easy to attach | Offer **Use existing conversation** with named, compatible results and support **Record concern** from a conversation where context is known. Show which record will be retained as the origin. Offer supporting files through the existing Files policy where appropriate and qualify the concern-specific association if required. Show file availability separately from the concern status. |
| Make validation actionable | Show what is still required beside the affected field and Save. Distinguish loading, an empty eligible list and a failed read. Preserve narrative, choices and optional follow-up through retries and draft recovery. |
| Compare possible duplicates in place | Show the candidate subject, owner, property or rental, concern type, status and recorded date, with links that return to the same form. Offer continuing in the existing concern or recording a separate concern with a reason. Keep the existing explicit confirmation, immutable attempt recovery and no-merge behavior. |
| Give target corrections a clear path | Explain which fields Edit can change and which require a replacement. When a replacement is allowed, show the original context and reason, prefill compatible information, and highlight changed owner, rental, lease or tenant before saving. Link both records by title and status. Keep source conversations and tasks attached to their original record unless explicitly linked elsewhere. |

[Current create form](../../application/apps/web/src/workflows/concern-intake.tsx) · [Choice loading](../../application/apps/web/src/workflows/work-command.tsx) · [Duplicates and recovery](../../application/apps/web/src/workflows/command.tsx)

## 2. Directory and Home

| Improvement | Acceptance |
| --- | --- |
| Make active work easy to find | Default to active concerns, with clear access to resolved and dismissed history. Offer **Needs action**, **Waiting** and **All** views based on the same explicit follow-up rules used by Home. Do not infer waiting from a free-text note or the absence of a linked task. |
| Make cards answer what happens next | Lead with summary, lifecycle status and meaningful priority. Show owner, property, relevant rental or lease period, and the next recorded follow-up with its date, or a prompt to review the concern. Use bounded summary reads for open-task and conversation counts. |
| Add subject search and simplify filters | Add a search for concern titles. Keep common filters visible and move tenant, priority, date range and evidence/follow-up filters into **More filters** with an active count. Use existing server filters for active tasks and linked conversations where suitable. Clearly indicate the selected scope, even when zero results match. |
| Improve dependent search and paging | Restrict lease choices at the source to the selected property and rental so an owner with several properties does not get empty pages of unrelated leases. Scope tenant choices when a lease is selected. Distinguish an invalid date range, unavailable choices, no matches, and more results. Keep controls stable while filtering and restore page, scroll and focus on return. |
| Align alternate entry points | Keep **Owner concerns** discoverable from Owners and Maintenance. In Owner and Property contexts, use the same title, status, next-step wording and full-record link. Keep historical concerns accessible through the directory when current-ownership views exclude them. Home should count a linked follow-up with its concern and show the due action at the appropriate priority. |

[Directory and cards](../../application/apps/web/src/workflows/work.tsx) · [Filters](../../application/apps/web/src/workflows/concern-filters.tsx) · [Home attention rules](../../application/apps/server/app/modules/owner_management/infrastructure/attention_reader.py)

## 3. Concern detail, follow-up and closure

| Improvement | Acceptance |
| --- | --- |
| Make the next action prominent | Show status and meaningful priority beside the title. Lead with what the owner reported, the relevant context and the next action. Put **Add follow-up task** beside Follow-up tasks and group less-used actions under a labeled menu. |
| Compare the reported and current facts | Label the original snapshot and current information clearly. Show relevant changes and link to the owner, property, rental, lease and tenant where available. Show unavailable current facts explicitly and preserve the recorded claim. Keep internal IDs and generic yes/no fields out of the summary. |
| Make follow-up tasks usable from the concern | Prefer active and due tasks in the preview. Show due or waiting information, status and the next reminder when one is recorded. Add a bounded **View all follow-up tasks** route and a reliable return. Reuse task scheduling controls with the property’s time-zone default, and show the task title and a direct **View task** link after saving. |
| Streamline conversations | Put **Log conversation** and any supported **Link existing conversation** action in the same section. Where appropriate, suggest the owner as a participant while allowing edits. Show date, channel, status and subject in recent rows. Identify the original and corrected source clearly, and show how many conversations are available before opening the full list. |
| Show the impact of resolving, dismissing or reopening | Use explicit action and confirmation labels. Show the current concern, active follow-ups and their dates before closing, with direct links to review them. Keep closure deliberate even when tasks are complete. Explain when reopening is unavailable and offer the valid recovery or correction path. |
| Close the loop after saving | Use outcome-specific confirmations for recording, editing, starting, resolving, dismissing, reopening, creating a follow-up and correcting a target. Show the saved decision, date, and one useful next step. Keep saved success distinct from a failed refresh of current detail. |
| Make history readable and useful | Show a chronological handling history of status changes, reasons, key edits and replacements. Retain links to source evidence and the original outcome after recovery. Keep historical reasons visible after reopening, even when they no longer belong to the current status summary. |
| Make source changes clear during recovery | Compare the displayed and latest concern when changes conflict. Preserve input and require confirmation again if a consequential decision changed. When a submission is unresolved, check the original result before allowing another attempt, especially for follow-up creation. |

[Concern detail](../../application/apps/web/src/workflows/work-records.tsx) · [Lifecycle rules](../../application/apps/server/app/modules/owner_management/application/service.py) · [Saved results](../../application/apps/web/src/workflows/saved-command.tsx)

## Delivery order and validation

Start with the named, dependent intake form and context preservation, then improve the active queue and detail actions. Follow with evidence handoffs, closure, and recovery. Keep owner-facing submissions and published responses in [PORTAL-002](PORTALS_IMPLEMENTATION_PLAN.md#portal-002--owner-slices). Changes to leases, occupancy and money remain in their owning workflows.

| Area | Focused acceptance |
| --- | --- |
| Intake | All four concern types, one and several owners or rentals, incompatible selection changes, past ownership, tampered cross-property choices, source read failures, and draft resume. |
| Queue | Active versus closed, waiting versus due, property-local date boundaries, duplicate follow-ups, combined filters, multi-property owners, bounded paging, keyboard and narrow viewport behavior, and return focus. |
| Handling | Existing conversation and new conversation, active follow-up at closure, independent Task completion, blocked reopen, replacement lineage, and clear outcomes. |
| Recovery and persistence | Two-tab edits and concurrent replacements, lost create or follow-up response, exact original result, one linked task per committed operation, transaction rollback, and retained source references after restore. |
| Read costs | Batched card facts, bounded named choices and previews, and no per-card detail requests. |
