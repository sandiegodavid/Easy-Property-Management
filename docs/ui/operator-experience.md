# Operator experience

## Purpose, terms and visual direction

The interface helps the operator recognize records, act deliberately and distinguish recorded information from missing or unavailable information. It uses warm neutral surfaces, restrained teal accents, readable typography and semantic Light/Dark tokens. Tables support comparison; contextual directories support recognition; modest property photos aid recognition without decorative dashboard cards. Status always includes text, with color/icon as supporting cues. Theme changes apply immediately via CSS tokens and preserve forms, focus, disclosures and query state.

Core experience terms and domain UI invariants:

- **Needs action:** Supported work requiring operator action now (urgent issues first, then overdue, due-today and undated decision work).
- **Waiting:** Work awaiting a person or event with visible follow-up status; never resolves its source record.
- **Upcoming:** Work with a future action date (next seven days by default, with a longer-range option).
- **Coverage:** Visibility into recorded, missing, review-needed and non-applicable information for supported responsibilities; never an opaque green health score or compliance certification.
- **Property / Owner workspace:** Contextual views composing authoritative records rather than copying them. Owner workspaces distinguish property-level facts from amounts attributable to that owner; multiple owners do not imply known financial shares.
- **Distinct lifecycles and money categories:** Unknown occupancy/availability is never vacant/available. Task completion, reminder dismissal, appointment completion and issue/concern resolution remain distinct actions. Scheduled checks, received rent, held deposits, quotes and paid expenses remain distinct financial concepts.

Core browser workflows are delivered. Home provides live Needs action, Waiting, Upcoming, appointments, information review, the Money snapshot and active vacant/unknown Space drill-downs. [DASH-001](../archive/designs/DASH-001_DESIGN_COMPLETED_2026-10-14.md) records completed aggregation; [functional intake/review backlogs](../active/DATA-002_DESIGN.md) owns legal/HOA, spreadsheet imports, issue-proposal review and connected assistants. Configurable AI controls do not imply registered production models/actions.

## Navigation and scope

Default destinations are Home, Properties, Owners, Tenants, Leasing, Money, Maintenance, Providers and Settings. Home includes a **Tasks** button in its header opening `/tasks`, and the mobile top bar keeps **Search**, **Tasks**, and an **Unfinished forms** badge (when `> 0`) within reach. Tenants opens `/tenants`, including tenant profiles and tenant-role workflows. Shared person and contact records use `/parties`; opening that path without a record or person workflow goes to the Tenants directory. Party terminology, navigation preference IDs and record IDs remain internal contracts. Home/Settings are fixed. Other destinations can be hidden/reordered and restored to defaults. Hidden available destinations remain under More, in search and through context; preferences never remove obligations. On mobile (`< 768px`), the fixed bottom navigation bar shows **Home**, three secondary destinations (**Properties**, **Money**, **Maintenance** by default, or the top three visible non-Home/non-Settings destinations once customized in **Settings → Appearance and navigation**), and **More** (an accessible bottom sheet holding overflow and hidden destinations, Settings, Unfinished forms, workspace/backup status, feedback/invite links, and hosted session controls). On tablet (`768px–1199px`), a collapsible icon rail defaults to `64px` collapsed and expands to `220px` (as an overlay at `768–1023px` and docked at `1024–1199px`), persisting across reloads.

Properties and Owners open searchable directories before individual workspaces. Contextual tabs preserve their selected Property/Owner; main navigation returns to portfolio-wide destinations. Filters are visible/removable. Directory criteria, bounded page position and return context are retained. Record links use typed internal targets rather than arbitrary server URLs. Owners aggregate related properties, including former relationships; no client-owner Party is invented for the operator. Owner money is explicit-period whole-property activity, not entitlement.

Top-level sidebar destinations have no parent link. Detail, form and secondary pages place one context-aware **← Back to …** link above their main heading; do not repeat that parent link at the bottom. Prefer the originating record or filtered directory, retaining its URL filters, tab, page and click-time scroll position. Direct URLs use an owning-directory/record fallback, never arbitrary browser history. Shared navigation retains at most eight same-workspace parent entries in router history, rejects unsafe/stale return targets, and leaves modified-click/new-tab behavior intact. Home's separate ancestor shortcut remains available during Home-originated workflows. Unsaved-form protection still applies to parent navigation.

Page-level tabs share Property Detail's visual treatment: teal active text and underline, a soft active background, consistent spacing and visible keyboard focus. They stay on one horizontally scrollable row on narrow screens. Route tabs remain links with `aria-current="page"`; in-page tabs retain tab/tabpanel semantics and arrow-key navigation. Filters, segmented controls, pagination and action links are not styled as page tabs. Use the shared `.page-tabs` class rather than page-specific tab styling.

Search and read filters apply automatically: dropdowns and checkboxes immediately, text and date input after a short pause. On mobile (`< 768px`), filter bars present a compact primary strip with active removable filter chips and an accessible bottom sheet for secondary filters while keeping all controls inside the same single `<form>` so combined criteria never drop sibling parameters. Filter changes restart pagination, preserve focus and scroll, and replace the current URL rather than adding a history entry for each change. Back/Forward restores the displayed filter values; leaving a page cancels pending input. Invalid date ranges or incomplete record IDs retain the input for correction and keep the mobile filter sheet open with focus on the alert. Applying filters never submits a record-editing form.

## Inline disclosure and forms

The entire non-editable item summary bar toggles details immediately beneath it. The visible guidance is “Click anywhere on an item’s summary bar to expand or collapse its details.” The bar contains text/status/chevron, with no inputs, nested links or separate action buttons. Enter/Space activate its native button. Several rows can expand independently; aria-expanded/controls and unique panel IDs reflect visibility. Local Collapse restores trigger focus.

Forms, actions and navigation sit inside the expansion. Collapse preserves unfinished input and makes no domain transition. Short actions stay contextual; substantial Lease, Inspection and settlement work uses dedicated workflows. Consequential changes require owning-source review and explicit confirmation where required. Current records, original operation receipts, source evidence, saved incomplete forms and official drafts remain visibly distinct.

Home work queue rows are direct links to the owning record or action. Activate a row with Enter and use the Home return link to get back to the original filter scope.

Workflow forms keep labels visible (placeholders are examples, never labels) and mark required/optional state explicitly. They use one bottom action row with the primary action first, alongside automatic draft-save status (offering **Retry saving unfinished form** only when a draft save fails) and **Save and close** / **Discard…** controls, wrapping on narrow screens. Create labels name the action directly, such as “Create property”, “Create task”, “Record rent receipt” or “Add contact details”. Edit labels name the change, such as “Save property changes”, “Save task changes”, “Save contact details” or “Save ownership change”. Source-review controls sit with form status, and create/edit return navigation appears above the form. AI draft review uses the same action styling with its own “Save draft edits” and “Dismiss draft” actions; connection setup uses a “Create connection” action and does not offer an unfinished-form save.

Reserve confirmation dialogs for consequential lifecycle actions (void, archive with impact, lease execution/termination, settlement approval and explicit source-record closure); each confirmation names the record and irreversible consequence without repeating routine form fields. After a successful command, update the authoritative result in place, announce it and expose the next relevant step—do not auto-navigate away when the operator needs to inspect the result or retry a secondary operation. Toasts supplement the updated page and are never the sole evidence that an official write occurred.

Autosave exposes acknowledged saving/saved/failed/conflicted states (`Unsaved changes`, `Saving…`, `Draft saved <time>`, `Save failed`). Warn before abandoning unsaved short-form input until a save succeeds. Conflicts preserve input for explicit current-source review. Lost responses retain the original key and reconcile before another dispatch. File recovery stores metadata/hash and requests matching byte reselection; on resumable drafts (`draft` status, never `outcome_unknown`), operators can clear saved file metadata and choose a replacement photo or file without losing other form fields. Evidence pickers expose rear-camera capture (`capture="environment"`) alongside file selection on mobile devices, and non-previewable HEIC/HEIF photos render an explicit fallback card with a direct download link. Partial success identifies what committed: an attachment failure never invites re-entering a committed payment.

### Correction history

Show the current effective record first, paired with a compact **History** link and relevant correction labels. Financial and authoritative corrections use explicit void-and-replace flows that explain impact and preserve original records. Everyday history exposes what happened, when, the recorded actor, reasons and evidence; technical audit metadata stays secondary, and aggregates retain source-record drill-down.

## Money snapshot and Reports

Home shows period operating receipts and net expenses alongside current security
deposit obligations. Each figure opens the corresponding Finance source view.
Money → Reports defaults to month-to-date Income & expenses and also offers
Security deposits and Outstanding balances. Property and date filters carry into
record drill-downs. Current deposit obligations and outstanding balances each
show their capture time. For detailed workflow and acceptance, see
[Money reports](../active/OWNER-005_AND_MONEY_REPORTS_DESIGN.md#money--reports).

## Availability, progressive setup and information review

Loading, successful empty, unavailable, partial and retained stale results have distinct presentations. Failed money reads never show zero balances. Independent section failures preserve unaffected sections. Counts/timestamps/continuations and domain classifications come from the server. Unknown occupancy is not vacancy; no empty issue list proves a property is problem-free.

Setup is progressive and resumable: allow a minimal valid record, then offer a resumable setup checklist for applicable questions. Missing information blocks only actions that require it. Information review distinguishes **Recorded**, **Missing required information**, **Needs review** and justified **Not applicable** (never a bypass for required information). Supported areas include occupancy/availability, lease, rent tracking, deposits and maintenance review. When conditions coexist, lead with the most actionable and retain others in detail. Each gap explains why it appeared and links to its resolution. Manual acknowledgment retains review provenance and cannot fill a required gap. Relevant source changes trigger explicit renewed review; unrelated events do not expire all reviews on an arbitrary timer. Waiting names the person/event and optional follow-up; undated waiting shows `Follow-up not scheduled`. Deferring reminders never hides urgency, rewrites source deadlines or resolves the underlying issue.

## Built-in AI assistance principles

Built-in AI controls live under Settings → **AI assistance**; AI remains optional and never becomes a permanent navigation destination. Keep default presentation brief and expand setup, scope, limits and diagnostics beneath D35 summary bars.

- **Planned hosted controls.** [AI assistance](../active/ai/architecture.md) defaults off. Show qualified provider, disclosed purpose, privacy, separate mailbox and capability grants and pause/revoke controls. Keep legacy device and credential setup confined to development. Review proposals in context and Home. See [security](../active/ai/security-and-privacy.md).
- **Truthful availability and no silent fallback:** Show task availability separately (e.g., summaries Ready while transcription Unsupported). Unsupported or unavailable actions explain why and preserve manual work. Never silently fall back to cloud or another vendor; an explicit “Try with [provider]” must name the destination, preserve the draft and re-check disclosure/governance.
- **Governance and draft review:** **Pause all AI assistance** blocks new model calls; late in-flight results must still pass current governance, and existing drafts remain reviewable. Label supported drafts with **Generated with [provider/model] · On this device/Cloud service**, keep source, bounded governed input, suggestion and operator edits separate, surface stale-source conflicts and require source-checked approval through the owning domain contract.

## Accessibility, responsive layout and local operation

Target **WCAG 2.2 AA** for supported workflows. Semantic landmarks, heading order, labeled native controls, keyboard actions (Enter/Space on disclosure bars; no arrow-key accordion override since multiple rows stay open), skip navigation, `:focus-visible` contrast in both themes, error summaries linking to invalid controls, restrained live-region announcements and `prefers-reduced-motion` support govern all views. Route changes move focus to the page heading and announce the title without stealing focus during background refresh. Dialogs provide an accessible name, initial focus, focus containment, safe Escape handling and focus restoration to the invoking control.

Layout adapts primarily with CSS grid/flex and canonical `px` breakpoints (preventing rem-based breakpoint drift under 200% font-size zoom), paired with a narrow `useFormFactor()` hook strictly for swapping top-level shell navigation chrome and bottom-sheet filter triggers while keeping `<Outlet />`, forms, and disclosures mounted at one stable React tree position across resize and orientation changes:

- **≥ 1200px (`desktop`):** slim full sidebar (`11.25rem` / `180px`) and full multi-column evidence/table layouts.
- **768px–1199px (`tablet`):** collapsible icon rail (`64px` collapsed; `220px` overlay at `768–1023px`, `220px` docked at `1024–1199px`, persisted in `localStorage`), balanced 2-column Home layout without fixed-height clipping, and compact inline filter grids.
- **< 768px (`mobile`):** single content column using dynamic viewport sizing (`dvh`/`dvw`) and `overscroll-behavior: contain` on modal sheets/dialogs, sticky `52px` top bar + fixed bottom tab bar (`Home`, Slots 2–4, `More` sheet with guarded header drag-dismiss), direct-element `<ScrollStrip>` horizontal tab and jump bars with automatic active-tab reveal and edge cues, bounded 6-item Home work-queue previews with a prominent full-width **View all** button and horizontal Home section jump strip, `<FilterBarSheet>` strips with removable chips across directories and Home collections (plus touch-sized pagination), match-count Search jump strip with compact non-paginated empty groups and immediate Enter submit, `<StickyActionBar>` on full-page forms and SC 2.4.11-budgeted sticky draft inspection walkthrough progress + room jump pills (hiding or degrading to static flow whenever combined chrome exceeds 25% of viewport height, on `max-height: 520px`, virtual keyboard shrink, active inline edit, locked, `outcome_unknown`, or `conflicted` states), `<ResponsiveTable>` horizontal scroll regions (with `<= 42vw` capped sticky first columns and scroll hints) or ARIA-preserving stacked mobile detail/report cards (restoring native tables in `@media print`), quiet `None recorded.` empty detail states, universal tap-to-call/email/maps links across `/tenants`, `/parties`, and owner views, live phone bottom-bar preview in Settings, mobile-ready Central sign-in, `>= 16px` form inputs with context-appropriate mobile keyboards, and `>= 44×44px` coarse-pointer tap targets including `.button-link` section actions and `← Back to …` links (SC 2.5.8).

Content remains usable at 200% zoom and at a 320 CSS-pixel viewport without two-dimensional page scrolling (data tables use a labeled horizontal scroll region with conditional keyboard scrollability). Dynamic `scroll-padding-top` / `scroll-padding-bottom` (tracking sticky chrome heights) and fixed top-layer skip links enforce WCAG 2.2 SC 2.4.11 (Focus Not Obscured). Recorded acceptance covers WCAG 2.2 AA (`wcag2a`, `wcag2aa`, `wcag21aa`, `wcag22aa`), SC 2.4.11 focus visibility, SC 2.5.8 coarse touch targets, 200% text reflow, hosted banner stacking, and rotation persistence across `320×568`, `360×800`, `390×844`, `768×1024`, `1024×768`, and `1440×900` (`apps/web/tests/responsive-mobile-tablet.spec.ts`); these proofs do not claim exhaustive accessibility certification.

Development, testing and demos may run locally without sign-in. Responsive windows do not imply remote access. Unsupported routes explain capability limits. Files are accessed through validated APIs; secrets, source text and financial records stay out of browser storage.

## Deep dives

- [Frontend architecture](frontend-architecture.md): code, state, API and recovery boundaries.
- [Workflow guide](workflows.md): domain journeys and source authority.
- [Validation guide](validation.md): executable evidence and completed delivery records.
- [Active work](../active/README.md): remaining capabilities.
- [Synthetic demo workspace](../development/demo-workspace.md): sample data for exploring the implemented workflows.

## Hosted and planned portal workflows

The current guide documents delivered operator behavior. Stedana is **hosted-first**: [HOSTED-001](../hosting/design/mvp/delivery-plan.md#implementation-slices) delivers Admin/operator setup, managed identity, protection/recovery controls (Pilot 0 `H01–H06` LIVE / GO; `H07` automated Add Operator deployed, live smoke & email pending), `STORAGE-001` R2 evidence storage + fair-use Settings, `SUB-001`–`SUB-003` unit-based subscription/capacity controls (implemented locally, hosted qualification pending), and later `H08–H12` commercial/update controls. [PORTAL-001/002](../active/PORTALS_IMPLEMENTATION_PLAN.md) add role-scoped rent/late-fee/lease/payment views, tenant issues, and owner concerns/reports, including matching operator publication/handling UI. Reuse interaction/accessibility patterns, with tenant/owner authorization enforced by the server. Unqualified slices and portals remain planned additions, not capabilities established by core UI acceptance.

## Stedana branding

The operator workspace uses the Stedana wordmark without a tagline. Hosted workspace sign-in uses the owner lockup with “property management for small portfolios and their owners.” Both follow the app theme.
