# Owner workflow audit and verification

December 6, 2026 · Checkout `580e9be8` · [Prioritized follow-up](../active/owner-workflow-audit-follow-up.md)

Scope covers the operator’s Owners directory, shared identity and contact changes, assignment and transfer of property ownership, archive and restore, and contextual Leases, Money, Maintenance, Conversations, Tasks, and Information review. The audit checks handoffs to Owner Concerns and owner rent reports. Their source lifecycles and the planned owner portal have separate designs.

The checks used Chromium with temporary workspaces, the packaged frontend, the local API, and synthetic fixtures. No hosted or personal operator data was used. Paths below use placeholders for synthetic IDs. Independent probes produced no uncaught page errors. The simulated lost response in finding 2 intentionally produced a browser network error. Other failures below were HTTP responses or test assertions.

## Implementation verification

The findings below describe the original checkout. The subsequent delivery passed 17 focused Playwright scenarios using disposable workspaces. Item 12 was excluded from delivery. [Delivery checkpoint and test scope](../active/owner-workflow-checkpoint.md)

| Area | Result |
| --- | --- |
| Ownership editor and future transfers | Passed date-specific prefilling, review when edited input crosses ownership sets, restored draft review, rescheduling, cancellation, and inline owner creation. |
| Shared identity and primary contact | Passed source revision checks, contact history, stale input recovery, and reconciliation after the committed response was interrupted. |
| Owner workspaces | Passed current and former activity separation, direct conversations, Owner Money period and scope, action eligibility, and completed Information review. |
| Directory and lifecycle | Passed exact preview counts, browser Back and Forward, return focus, effective ownership history, archive blockers, archived discovery, and restore. |

The interrupted network response was injected by the test. The browser runner cleaned up its temporary services and workspaces. No hosted data or services were used.

## Findings

### 1. A later change can silently reinstate the outgoing owner

1. On a property owned by A, schedule a 100% transfer to B for a future date.
2. Open `/properties?workflow=portfolio.ownerships.replace&target=<property>` and choose a date after that transfer.
3. Compare **Owners from this date** with the ownership effective on that date. Submit the equivalent displayed payload through the owning endpoint.

Expected: the proposed owners start from B’s scheduled set, or the form clearly requires review of that set before submission. Actual: the editor still displayed A at 100%. `PUT /api/properties/<property>/ownerships` accepted that set on the later date (200), scheduling A again. The previous scheduling request was also 200. This changes ownership records, even though the operator only changed the date. [Current-date initialization](../../application/apps/web/src/workflows/portfolio.tsx#L629) · [Effective-date input](../../application/apps/web/src/workflows/ownership-fields.tsx#L144) · [Server effective-set lookup](../../application/apps/server/app/modules/portfolio/application/service.py#L1270)

### 2. A lost Make primary response looks like a failed contact update

1. Open `/owners/<owner>/overview` for an owner with two emails.
2. Click **Make primary** on the second email. Allow the API to commit and drop the browser response.
3. Click **Make primary** again before refreshing.

Expected: the UI checks the original submission and reflects the primary contact once. Actual: the first `PATCH /api/parties/<owner>/contact-methods/<contact>` returned 200 and a fresh GET showed the new primary. The UI showed “Failed to fetch” with no **Check submission**. The next click used a different key and got 409. The branch also affects shared Tenant and Provider contact cards. [Inline mutation](../../application/apps/web/src/workflows/identity-detail.tsx#L84)

### 3. A conversation created from the Owner tab can disappear from that tab

1. Open `/owners/<owner>/conversations` and inspect **Record conversation**. It preselects the owner and links the Party.
2. Record a conversation with only that allowed Party link. Also record a conversation for one current and one former property.
3. Return to the Owner’s Conversations tab.

Expected: the tab shows the directly recorded conversation in a clearly labeled owner-only group, or the launch requires selecting a current property and explains where owner-only records are found. Actual: all three creates succeeded (200). `GET /api/operator/owners/<owner>/overview?section=communications&relationshipScope=current&currentPropertyActivity=true` returned only the conversation for the current property (200). It excluded the direct Party conversation along with the former-property conversation. The current-property record opens and returns focus correctly. [Create link](../../application/apps/web/src/shared/context-reads.tsx#L1733) · [Property-only read](../../application/apps/server/app/modules/operator/application/overview_service.py#L219)

### 4. View transactions opens owner claims instead of the ledger behind the summary

1. Open `/owners/<owner>/money?fromOn=<start>&throughOn=<end>`, select an explicit period, and compare the two actions.
2. Click **View transactions**.

Expected: open recorded transaction contributions for the same current properties and date range. Actual: both actions target `/money?tab=reports&ownerId=<owner>`. **View transactions** adds received-date filters, while **View owner rent reports** omits them. The Money summary includes recorded activity such as rent and expenses. The destination is the owner-report ledger, which cannot explain those amounts. The summary and destination loaded successfully. [View transactions target](../../application/apps/web/src/shared/context-reads.tsx#L1426) · [Owner reports link](../../application/apps/web/src/shared/context-reads.tsx#L1723)

### 5. Archived and restored former owners are hard to find

1. Transfer the last property from an existing owner.
2. Archive the former owner through `/owners/<owner>/overview`.
3. On `/owners`, choose **Archived** and search for the name while **Current** remains selected.

Expected: the archived identity is discoverable with an obvious route to **Restore owner**. Actual: `GET /api/operator/owners?archiveState=archived&relationshipScope=current` returned zero results (200). Choosing Former or All returned one result. When the associated property is archived, the default active-property filter can hide it again. Standalone Archive and Restore both succeeded in Chromium (200 each) once the profile was reached. Restore retained the former relationship and showed **Active** on the identity. The default Current directory still does not include a former-only owner. [Directory filters](../../application/apps/web/src/shared/context-reads.tsx#L588) · [Membership predicates](../../application/apps/server/app/modules/portfolio/infrastructure/owner_context_reader.py#L114)

### 6. Archive blockers arrive after confirmation and omit the next step

1. Open an active owner’s Overview and launch **Archive owner**. Its guidance describes hiding the owner and retaining history.
2. Attempt archival while a current or future ownership still exists.
3. Repeat after the linked property is archived, with its ownership interval still open.

Expected: show the blocking properties or shared roles before confirmation and link to the applicable action. Actual: `POST /api/parties/<owner>/archive` returned 409 with a general current-or-scheduled ownership message. In the archived-property case, property archival succeeded (200), owner archival was still blocked (409), and `PUT /api/properties/<property>/ownerships` rejected changes on the archived property (400). The only ordinary ownership editor requires restoring the property first. The identity archive guard preserves history and should remain authoritative. [Archive button](../../application/apps/web/src/app/shell.tsx#L275) · [Role guard](../../application/apps/server/app/modules/portfolio/infrastructure/unit_of_work.py#L58) · [Active-property boundary](../../application/apps/server/app/modules/portfolio/application/service.py#L1243)

### 7. Future transfers have no clear queue or correction path

1. Schedule a future transfer to a new incoming owner.
2. Look for that owner in the Owners directory and on the owner’s Properties tab under Current and Former.
3. Use the normal ownership editor to move the transfer earlier or to replace it on the same date.

Expected: scheduled records are discoverable and there is an explicit path to review or correct them. Actual: the incoming owner and their scheduled property appeared only under All. Both earlier-date and same-date writes returned 400. The owner property response projects only the first scheduled interval for a property, with no navigation through later scheduled changes. The detail property filter uses two checkboxes, with both checked representing All, so operators cannot find a labeled Scheduled choice there. [Scope and preview](../../application/apps/server/app/modules/portfolio/infrastructure/owner_context_reader.py#L293) · [Date validation](../../application/apps/server/app/modules/portfolio/application/service.py#L1246)

### 8. A same-day correction reads like a real previous ownership period

1. Create a property with an owner and then change the share on the same local calendar day.
2. View that owner’s Former properties, or read `/api/operator/owners/<owner>/overview?section=relationships&relationshipScope=former&relationshipPropertyId=<property>`.

Expected: the superseded entry remains auditable and is visibly distinct from a period when ownership was effective. Actual: the GET returned a Former interval whose From and Ends were both December 6 (200), and the Former card displayed it as ordinary ownership history. The end boundary is exclusive, so the interval covered no property-local day. [Former selection](../../application/apps/server/app/modules/portfolio/infrastructure/owner_context_reader.py#L274) · [Period facts](../../application/apps/web/src/shared/context-reads.tsx#L1220)

### 9. Read-only Owner Overview offers actions the operator cannot save

1. Load Owner Overview with the bootstrap reporting `canWrite: false`.
2. Inspect Tasks and Owner concerns alongside contact and archive controls.

Expected: keep records and browse links usable, and omit write entry points. Actual: **Add task** and **Record concern** appeared. **Archive owner** was correctly hidden. The simulated read-only bootstrap and context reads returned 200. Use the same eligibility rules for archived and former-only contexts, since a former owner may still have valid general contact history. [Overview entry points](../../application/apps/web/src/shared/context-reads.tsx#L1780)

### 10. Owner directory return preserves the filters but loses the keyboard position

1. On a filtered Owners directory, keyboard-open the Owner name near the bottom of the viewport. Repeat with **+N more properties**.
2. Use **Back to Owners** after each.
3. Inspect the return URL and the active element.

Expected: restore filters, page, scroll, and the link that opened the record. Actual: both links returned to the correct named search and All scope. Neither regained focus. Initial measured scroll changed from 392 to 32 on the name, and from 956 to 49 on the capped preview at 390 px. The former-property handoff also reached its Maintenance issue and returned to the correct property URL, but did not restore focus to the issue card. Apply the same focus restoration used by contextual Conversation links to both surfaces. [Directory links](../../application/apps/web/src/shared/context-reads.tsx#L825) · [Work link focus behavior](../../application/apps/web/src/shared/context-reads.tsx#L1036)

### 11. Completed information reviews lack an Owner Overview destination

1. Review information for a property currently related to an owner.
2. Return to Owner Overview and look for completed or recorded reviews.

Expected: the Owners directory stays actionable and Owner Overview provides a view of all review states. Actual from the renderer: Owner Overview suppresses the section when nothing needs action, and the shared renderer filters out completed states even when the section appears. The mixed property/owner suite stops on a similarly outdated property assertion before reaching its Owner assertions. A live Owner review-save round trip remains unverified. [Visible review states](../../application/apps/web/src/shared/context-reads.tsx#L1406) · [Section suppression](../../application/apps/web/src/shared/context-reads.tsx#L2169)

### 12. Owner-first intake is discoverable only through another record

1. Open `/owners` with no matching owners and inspect its empty state and header.
2. Create a reusable shared Party without assigning property ownership, then query Owners using that name and All scopes.

Expected: an operator who starts with the owner can find the assign-or-create flow directly. Actual: the sole empty-state action is **Add a property**. The unassigned Party was valid but returned zero Owners results (200). This is consistent with the current definition of an owner. The improvement is a guided **Add owner to a property** entry point with reuse and duplicate recognition. A genuinely assign-later Owner would require a separate product decision about an explicit role. [Empty state](../../application/apps/web/src/shared/context-reads.tsx#L801) · [Owner membership](../../application/apps/server/app/modules/portfolio/infrastructure/owner_context_reader.py#L117)

### 13. Baseline coverage stops before current contracts are proved

1. Run the focused suite selection recorded below.
2. Compare failed selectors with current controls, then inspect the shared context query-plan failure.

Expected: assertions exercise the current Owner screens through later behavior and validate indexed, bounded source reads. Actual: multiple browser cases stop at retired labels or controls. The shared query-plan case passed its populated response and statement-budget assertions, then failed its communication covering-index assertion. The test captured only statements beginning with `SELECT`, so it skipped the CTE-backed reads beginning with `WITH`. Including both in a temporary test copy made the full query-plan test pass on SQLite 3.54.1, including the covering-index and statement-budget checks. [Browser owner tests](../../application/apps/web/tests/context-reads.spec.ts#L283) · [Shared contact tests](../../application/apps/web/tests/workflows.spec.ts#L300) · [Backend plan assertion](../../application/apps/server/app/modules/operator/tests/test_context_sources.py#L501)

## Verification matrix

| Branch | Evidence | Result |
| --- | --- | --- |
| Directory, name search, capped preview/count, mixed local/client owners | Browser suite and filtered return probes | Counts and filters passed. Keyboard return failed. Address recognition and additional directory assertions stopped at a legacy property setup link. |
| Shared individual/organization identity and inline contact creation | Party backend suite, Owner organization fixture and contextual ownership browser case | Backend validation, replay and rollback passed. Organization recognition and inline ownership creation passed. |
| Ownership shares, unknown shares, drafts, stale source, lost responses, restore | Focused backend and three ownership browser cases | Passed, including 100% sole owner, partial/unknown totals, revision conflict, exactly one committed write, and encrypted restore. |
| Current, former, scheduled, same-date and out-of-order transfer | Backend cases, Owner section HTTP probes, Chromium form | Guardrails passed. Effective-date baseline, scheduled discoverability and zero-day history gaps confirmed. |
| Contact links, shared identity edit, primary, remove, restore, preferred-role resolution | Contact backend suite, existing browser cases, live Make primary probe | Backend contacts and preferred-reference resolution passed. Direct primary action failed the lost-response probe. Several normal browser branches stopped at obsolete selectors or layout expectations. Full contact action recovery through Owner Overview remains open. |
| Archive blocked, former-owner archive/restore, archived-property edge | Live browser plus Party and Portfolio API | Former-owner archive/restore 200 each and expected guard 409. Archived discovery and archived-property unblock UX failed. |
| Current-property Leases and Maintenance | Owner section route reads, backend source tests, current-control browser recheck | The scoped endpoints returned 200. The browser confirmed current-property maintenance inclusion, former-property exclusion, and return focus from the Owner tab. The separate former-property Maintenance card lost focus after returning to the property. A populated Owner lease browser case remains open. |
| Money explicit period, summary and destination | Chromium + successful section response | Amounts available for explicit period. Transaction handoff failed. |
| Conversations with direct owner, current property, and former property | Three successful creates and one scoped read, browser focus return | Current property inclusion and return focus passed. Former exclusion matched scope. Direct-owner rediscovery failed. |
| Tasks, concerns, information review and read-only state | Chromium and source review | Read-only write links confirmed. Full information review and populated Owner Tasks/Concerns handoffs require a focused completion pass. |
| Bounded reads, recovery and portability | Backend directory, portfolio, parties, overview, context sources and identity recovery | 180 passed. One shared Communication query-plan assertion failed in the checked-in suite. An isolated recheck captured the omitted CTE statements and passed. |

### Focused Chromium execution

| Test | Result and stop point |
| --- | --- |
| Owner cards show the current share and disclose earlier periods | Failed at the old Ownership status combobox. Current share and history disclosure passed before that. |
| Owner activity stays with current properties while former property cards lead to history | Failed before visiting activity tabs at the old Ownership status combobox. |
| Properties and Owners show only actionable reviews | Failed on the old recorded-review assertion in Property Overview before reaching Owner checks. |
| Owner preview links only to remaining properties and displays exact count | Passed. |
| Property owner counts include You and co-owners | Passed. |
| Directories recognize owners and preserve filters | Failed on the removed **Property setup** link before the Owner handoff. |
| Property creation records explicit sole-owner share | Passed. |
| Share edits validate, resume and reconcile | Passed. |
| Unknown shares remain explicit | Passed. |
| Identity contacts and Tenant preferences use displayed revisions | Failed at contact form layout position before all writes. |
| Shared contact multi-value, primary and removed history | Failed at the old confirmation label. |
| Shared contact primary recovery and stale input | Failed looking for **Make primary** as a link. The independent button probe confirmed a real recovery gap. |
| Ownership replacement creates an inline owner and retains interval history | Passed. |

Chromium baseline: **6 passed, 7 failed**. Backend baseline: **180 passed, 1 failed**. Independent synthetic probes covered the gaps listed above. [Recommended acceptance matrix](../active/owner-workflow-audit-follow-up.md)

A temporary browser recheck using the current controls passed the current/former ownership-share and history case. The activity case passed the Owner tab scope and source-return assertions, then failed to restore focus on the former property’s Maintenance card. These rechecks are separate from the unchanged baseline.
