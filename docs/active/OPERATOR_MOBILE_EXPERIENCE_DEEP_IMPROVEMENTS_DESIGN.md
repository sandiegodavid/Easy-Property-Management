# Operator Mobile Experience Deep Improvements (`UI-MOBILE-003`)

- **Status:** Complete — Design & Slices 1–4 implemented, Playwright-verified, and independently review-approved (0 open, 0 regressed); see [Checkpoint](OPERATOR_MOBILE_EXPERIENCE_DEEP_IMPROVEMENTS_CHECKPOINT.md)
- **Date:** 2026-12-28
- **Follows:** [Operator Mobile & Tablet UI Design (`UI-MOBILE-001`)](OPERATOR_MOBILE_TABLET_UI_DESIGN.md) (Complete) · [Operator Mobile UX Ergonomics & Information Density Polish (`UI-MOBILE-002`)](OPERATOR_MOBILE_UX_POLISH_DESIGN.md) (Complete)
- **Owning docs:** [Operator experience](../ui/operator-experience.md) · [Frontend architecture](../ui/frontend-architecture.md) · [Product brief](../PRODUCT_BRIEF.md) · [Architecture](../ARCHITECTURE.md) · [Feature backlog](../FEATURE_BACKLOG.md) · [Active index](README.md)
- **Backend / Schema / Audit impact:** Zero backend API, OpenAPI contract, or SQLite schema changes (`app.workspace_audit` unaffected). Strictly frontend presentation, shared `packages/ui` primitives, Central sign-in mobile polish, and Playwright/component-test verification.

---

## 1. Context & Deep Codebase Audit Findings

`UI-MOBILE-001` established the 3-tier `px` breakpoint shell (mobile top bar + 5-slot bottom tab bar + `More` sheet, tablet collapsible rail, `<BottomSheet>`, `<FilterBarSheet>`, `<StickyActionBar>`, `<ResponsiveTable>`, and `<EvidenceFilePicker>`), and `UI-MOBILE-002` resolved immediate density friction on Home and Maintenance Issue Detail.

A deeper end-to-end audit of `application/packages/ui/src/`, `application/apps/web/src/`, `application/apps/web/central/`, and `application/apps/web/src/style.css` against mobile field-operator workflows and modern web platform best practices (`responsive-design`, `css-layout`, `forms`, `accessibility`) identified **12 concrete, high-impact remaining mobile UX gaps**:

1. **Bottom-sheet scroll chaining & missing touch affordances (`packages/ui/src/components.css`, `bottom-sheet.tsx`, `filter-bar-sheet.tsx`):**
   - `.ui-bottom-sheet-backdrop`, `.ui-filter-sheet-host--open`, `.ui-bottom-sheet-body`, and `.tablet-rail[data-overlay="true"]` lack `overscroll-behavior: contain`, allowing rubber-banding / pull-to-refresh scroll chaining into the background page on iOS Safari and Android Chrome.
   - Sheets lack a visual grab-handle affordance and optional header-bar swipe-down-to-dismiss gesture (preserving Close button, backdrop scrim, Escape key, and `prefers-reduced-motion`).
2. **Legacy `100vh`/`100vw` layout rules & double-tap delay (`apps/web/src/style.css`):**
   - `#main-content` (`style.css:1212`), `.shell` (`style.css:1333`), `.home-disclosure-help > p` (`style.css:1015`), and `.ui-dialog` / `.managed-security-dialog` (`style.css:7323`) still use `100vh`/`100vw` instead of dynamic viewport units (`dvh` / `%` / `100dvw`), causing mobile browser address-bar jumps or scrollbar overflow (`.tablet-rail` at `style.css:1774-1775` already pairs `100vh` with `100dvh`).
   - Interactive controls lack `touch-action: manipulation`, leaving double-tap-zoom friction on rapid mobile taps (inspection checkmarks, tabs, filter chips, disclosure rows).
3. **Unoptimized mobile `<dialog>` modals (`components.css`, `new-tenant-dialog.tsx`, `managed-security.tsx`):**
   - `NewTenantDialog` (`new-tenant-dialog.tsx:177`) has no close button in its header, no `overscroll-behavior: contain`, and no mobile sticky header/action-bar adaptation when the virtual keyboard shrinks the viewport on `360×800` phones.
   - `.managed-security-dialog` buttons wrap loosely without comfortable mobile stacking or safe-area bottom spacing.
4. **Horizontal scrollable tab/jump strips hide the active tab & lack scroll cues (`.page-tabs`, `.money-subtabs`, `.home-jump-strip`):**
   - Navigating directly to `/money?tab=reporting` (active tab in `Money views` `.page-tabs` at `money.tsx:178`) or `/properties/:id/maintenance` (`shell.tsx:462`), or using `work.tsx:153,162`, `intake.tsx:66`, `money.tsx:190,203`, or `home.tsx:200` on a `360px` phone leaves active off-screen tabs scrolled out of view with no auto-scroll into view and no left/right overflow fade affordances.
5. **Central Sign-In Portal is unstyled & missing safe-area support on phones (`central/index.html:5`, `src/central/style.css`, `src/central/main.tsx`, `hosted-session.tsx`):**
   - `central/index.html:5` omits `viewport-fit=cover`.
   - `src/central/main.tsx:310` renders `<section className="operator-sign-in">`, while imported `../admin/style.css` only styles `section.auth-shell` / `section.admin-shell` / `section.admin-panel` (though `src/admin/style.css:118-127` already sets `font-size: max(1rem, 1em)` and `min-height: 2.75rem` on controls). This leaves the hosted operator sign-in screen without card framing, safe-area `body` padding, narrow-screen card padding, or full-width mobile buttons.
6. **Six narrow-screen `<ResponsiveTable>` detail/list tables still force cramped horizontal scrolling & clipped captions, and stacked tables lose ARIA roles & print layout:**
   - Across all **11** `<ResponsiveTable>` surfaces in the Operator app:
     - **3** already use `stackOnMobile` (`quote-context.tsx:260`, `concern-context.tsx:150`, `command.tsx:2562` settlement diff), but `components.css:483-489` sets `display: block` on `table`/`tbody`/`tr`/`th`/`td` without explicit ARIA table roles (stripping implicit `table`/`row`/`cell` roles in Chromium/WebKit) and scopes the rule to `@media (max-width: 767px)` rather than `@media screen and (max-width: 767px)` (breaking narrow-viewport print).
     - **6** compact 3–5 column tables across 5 files still rely on `stickyFirstColumn` + `.receipt-allocation-table { min-width: 30rem }` / `.reporting-table { white-space: nowrap }` (forcing horizontal scroll on every phone) and place visible `<caption>` inside `.ui-table-scroll` where it clips:
       1. `money-outstanding-balances.tsx:194` (`Property and unit`, `Lease`, `Timing`, `Balance`)
       2. `rent-receipt-detail.tsx:266` (`Rental period`, `Due date`, `Applied on`, `Amount applied`)
       3. `expense-detail.tsx:156` (`Refunds`)
       4. `expense-detail.tsx:253` (`Correction history`)
       5. `rent-context.tsx:114` (`ScheduleChargeTable`: `Rent period`, `Due date`, `Rent expected`)
       6. `inspection-summary.tsx:280` (`Condition comparison table`: all-`<td>` rows for `Move-in observation`, `Move-out observation`, `Result`, `Follow-up`)
     - **2** genuine multi-column matrix/statement tables (`money-reporting.tsx:719` `By property` operating report and `rent-print.tsx:100` `Statement periods`) belong in horizontal-scroll mode, but `components.css` places no width cap on sticky first columns at `< 768px` (allowing wide property names to consume > 60% of a `360px` phone screen) and surfaces no mobile horizontal-scroll hint when overflowing.
7. **Unstacked multi-column grids & alignment bugs on `< 768px` (`style.css`):**
   - `.property-overview-suite-status` (`style.css:2736–2740`) hardcodes `minmax(0, 1fr) minmax(0, 3fr)` plus a nested 2-column `.property-overview-status-facts` with **zero `< 768px` override**, squeezing 3 columns into ~85px tracks on phones.
   - `.lease-directory-card dl` (`style.css:4802`) hardcodes `repeat(2, minmax(0, 1fr))` even at `320px`.
   - `.page-as-of` (`style.css:1394`) clears `float: none` on `< 768px` but leaves `text-align: right` active, stranding timestamps on the right edge above left-aligned mobile headings.
   - `.parent-back-link` renders as a ~21px inline link instead of a `>= 44px` thumb-friendly back link on mobile/coarse pointers.
   - `.money-period-filter` (`context-reads.tsx:2304`) stacks two full-width date inputs instead of a compact side-by-side pair on `360–767px`.
8. **Field Inspection Walkthrough lacks sticky progress & room-switching ergonomics (`inspections.tsx`, `inspection-checklist.tsx`):**
   - Conducting a move-in/move-out walkthrough on a phone renders 6–10 rooms and 40+ observations in a single tall scroll (~15+ screens). Once past Room 1, operators lose sight of completion progress (`X / Y complete`) and must scroll all the way back to the top to switch rooms (`room` URL param at `inspections.tsx:460,491`) or toggle *Show unfinished observations*.
   - `InspectionObservationCard` action buttons (`Mark completed`, `Edit`, `Attach evidence`, `Save and next`) have flat visual hierarchy, and `InspectionChecklist` reorder/remove buttons stack awkwardly on `360px` screens.
9. **Suboptimal mobile virtual keyboards & missing `inputMode`/`enterKeyHint` (`fields.tsx`, `deposit-fin013-panels.tsx`, `search.tsx`, `home-collection-page.tsx`, directory search inputs):**
   - Deposit panel amount (`deposit-fin013-panels.tsx:523`) is `<input type="text">` without `inputMode="decimal"`.
   - Generic schema `Fields` (`fields.tsx:673–702`) renders `type="text"` for phone/email contact `value` fields instead of `type="tel"`/`type="email"`, and omits `inputMode="numeric"` on pure integer fields (as does `home-collection-page.tsx:90`).
   - Search fields across `search.tsx`, `context-reads.tsx`, `tenant-directory.tsx`, `providers.tsx`, `expense-context.tsx`, `maintenance-context.tsx`, and `concern-filters.tsx` omit `enterKeyHint="search"`, and `search.tsx` has no Enter/submit flush to bypass its 250ms debounce when the user taps the mobile keyboard's Search button.
   - *(Deliberate non-change for correctness: US ZIP+4 / non-US `postalCode` in `property-edit-fields.tsx:151` intentionally keeps standard text input rather than `inputMode="numeric"` so `-` and alphanumeric codes remain typeable on iOS; third-party Tenant/Owner/Property forms intentionally omit personal `autoComplete` tokens per WCAG SC 1.3.5 so mobile Safari/Chrome do not autofill the operator's personal Contacts/home address onto managed records.)*
10. **Home Collection ("View all") omits `<FilterBarSheet>` & uses tiny inline pagination links (`home-collection-page.tsx`, `home-inventory-page.tsx`):**
    - Tapping *"View all Needs action (36 items)"* from Home lands on `.home-collection-toolbar`, which dumps Property filter, Upcoming horizon, Page size, and Refresh inline (~320px tall on a phone) instead of using `<FilterBarSheet>`.
    - `← Previous`, `Next →`, and `Next inventory page` are unstyled inline `<a>` links (~20px tall) instead of `>= 44px` `.button-link` pagination controls.
11. **Global Search buries matches beneath empty `0`-match groups on mobile (`search.tsx`):**
    - Searching for a tenant or lease renders all 8 groups vertically at full height even when 6–7 groups have `0 matches`, forcing heavy scrolling before finding hits, and omits the semantic `<search>` landmark.
12. **Unfinished Forms action safety, Tap-to-Call gap on `/parties`, & Settings bottom-bar preview (`recovery-page.tsx`, `identity-detail.tsx:296`, `identity.tsx:532`, `preferences.tsx`):**
    - `recovery-page.tsx` renders `Continue editing: <title>` as a bare text link beside a bordered `Discard` button, inverting visual emphasis and inviting accidental discard taps on small screens.
    - `IdentityDetail` (`identity-detail.tsx:296`) passes `linkContacts={tenantPage}` and `identity.tsx:532` omits `linkContacts`, disabling `tel:` / `mailto:` / Maps links whenever a person is opened outside `/tenants` (e.g., via `/parties` from Search, Leases, or Maintenance).
    - `Settings → Appearance and navigation` (`preferences.tsx`) explains mobile bottom-bar ordering in prose but does not show a live capability-filtered preview of which 4 pinned tabs (`Home` + Slots 2–4 + `More`) the operator's current ordering produces.

---

## 2. Design Principles & Non-Negotiable Invariants

All changes preserve 100% of `UI-MOBILE-001`, `UI-MOBILE-002`, and `docs/ui/operator-experience.md` invariants:

- **100% feature parity:** Zero workflows, fields, statuses, counts, or sections removed on mobile.
- **Canonical `px` breakpoints only:** `(max-width: 767px)`, `(min-width: 768px) and (max-width: 1199px)`, `(min-width: 1200px)` (with narrow `<= 359px` / `360px–767px` sub-grid refinements where needed for `320px` reflow).
- **Zero remounting across resize/rotation:** `<Outlet />`, forms, `DynamicFilterForm` controls, `DisclosureRow` dirty panels, and inspection observation drafts stay mounted at one stable React tree position across `390×844` ↔ `768×1024` ↔ `1024×768`.
- **Existing test & domain contract preservation:**
  - Keep existing `window.confirm()` hooks intact where Playwright suites explicitly exercise `page.once("dialog", ...)` (`recovery-page.spec.ts`, `unfinished-forms.spec.ts`, `form-focus.spec.ts`, `work.spec.ts`, `portfolio-status.spec.ts`, `restart-restore.spec.ts`).
  - Keep `#home-filters` and all 8 `SearchGroup` `<section aria-label="... search results">` landmarks, visible `<h3>` group headings, and `"No matching records on this page."` text mounted and accessible.
  - Keep `<nav class="page-tabs">` itself as the direct horizontal scroll container (`page-tabs.spec.ts:89-111`).
  - Preserve ARIA table semantics (`role="table"`, `role="rowgroup"`, `role="row"`, `role="columnheader"`, `role="rowheader"`, `role="cell"`) on all stacked `<ResponsiveTable stackOnMobile>` tables so screen readers and `money.spec.ts:489` work identically at `390px` and `1440px`.
  - Preserve `FormData(form)` single-form submission inside `<DynamicFilterForm>` + `<FilterBarSheet>`, never leak raw UUIDs into `FilterChip` labels (`home-collections.spec.ts:272`), and preserve Home round-trip `fromOn`/`throughOn` parameters (`home-collections.spec.ts:192-194`).
- **WCAG 2.2 AA compliance:**
  - `axe-core` (`wcag2a`, `wcag2aa`, `wcag21aa`, `wcag22aa`) passes with `0` violations in both Light and Dark themes.
  - **SC 2.4.11 (Focus Not Obscured):** Every sticky bar (`MobileTopBar`, `StickyActionBar`, and the mobile `InspectionWalkthroughBar`) enforces a **combined** top-chrome height budget (`mobileTopBar + walkthroughBar <= 25%` of viewport height), degrades to `position: static` on `@media (max-height: 520px)`, virtual-keyboard `visualViewport` shrink, or active inline observation editing, keeps invariant sticky/static geometry, and cleans up CSS custom properties (`--inspection-walkthrough-bar-height`) on unmount/static/resize.
  - **SC 2.5.8 (Target Size Minimum):** Interactive controls on `< 768px` and `@media (pointer: coarse)` maintain `>= 44×44px` (`--tap-min: 2.75rem`), while preserving explicit inline-prose exceptions.
  - **SC 1.3.5 (Identify Input Purpose):** Restrict personal `autoComplete` tokens to self-identifying user inputs (such as Central sign-in), never third-party Tenant/Owner/Property forms.
  - **Modern web standards:** Dynamic viewport units (`dvh`/`dvw`/`%`), `overscroll-behavior: contain` on nested scroll containers/overlays, axis-scoped `touch-action` (never `touch-action: none` on scrollable regions), semantic `<search aria-label="...">` landmark, and `prefers-reduced-motion` parity.

---

## 3. Detailed Proposals & Cohesive Implementation Slices

Implementation is organized into **4 cohesive, independently reviewable and testable slices**.

---

### Slice 1 — Sheet/Dialog Ergonomics, Dynamic Viewport Stability, Scroll Strips & Central Sign-In

- **Status:** Complete (Approved) — see [Checkpoint](OPERATOR_MOBILE_EXPERIENCE_DEEP_IMPROVEMENTS_CHECKPOINT.md#slice-1)
- **Target files:**
  - `application/packages/ui/src/bottom-sheet.tsx`
  - `application/packages/ui/src/filter-bar-sheet.tsx`
  - `application/packages/ui/src/scroll-strip.tsx` (new)
  - `application/packages/ui/src/index.ts`
  - `application/packages/ui/src/components.css`
  - `application/apps/web/src/app/shell.tsx`
  - `application/apps/web/src/shared/home.tsx`
  - `application/apps/web/src/workflows/money.tsx`
  - `application/apps/web/src/workflows/work.tsx`
  - `application/apps/web/src/workflows/intake.tsx`
  - `application/apps/web/src/workflows/new-tenant-dialog.tsx`
  - `application/apps/web/src/app/managed-security.tsx`
  - `application/apps/web/src/app/hosted-session.tsx`
  - `application/apps/web/src/style.css`
  - `application/apps/web/central/index.html`
  - `application/apps/web/src/central/style.css`
  - `application/apps/web/component-tests/responsive-primitives.spec.ts`
  - `application/apps/web/component-tests/central-identity.spec.ts`
- **Deliverables:**
  1. **Scroll-chaining isolation & shared `useSheetDragDismiss` hook (`bottom-sheet.tsx`, `filter-bar-sheet.tsx`, `components.css`):**
     - Add `overscroll-behavior: contain` to `.ui-bottom-sheet-backdrop`, `.ui-filter-sheet-host--open`, `.ui-bottom-sheet-body`, and `.tablet-rail[data-overlay="true"]`.
     - Add a decorative `.ui-bottom-sheet-handle` (`aria-hidden="true"`) above `.ui-bottom-sheet-header` on both `BottomSheet` and open `FilterBarSheet`.
     - Implement one shared `useSheetDragDismiss({ open, onDismiss, panelRef })` hook in `bottom-sheet.tsx` consumed by both `BottomSheet` and `FilterBarSheet` (DRY/SRP):
       - Scoped strictly to the handle/header bar (`touch-action: pan-x` on the handle/header only — never blocking `.ui-bottom-sheet-body` scrolling).
       - Ignores events originating inside interactive descendants (`target.closest("button, a, input, select, textarea, summary, label")`) and non-primary mouse buttons (`pointerType === "mouse" && button !== 0`) so `.ui-bottom-sheet-close` clicks are never swallowed.
       - Dismisses through `onDismiss` (`handleClose` in `FilterBarSheet`, clearing `localError` and restoring focus to `triggerRef`) when dragged `>= 72px` downward; snaps back cleanly on release `< 72px` or `pointercancel`.
       - Unconditionally resets any inline `transform` / drag state in an effect whenever `open` turns `false` or form-factor leaves `mobile` (ensuring mounted `FilterBarSheet` never remains visually shifted).
       - Respects `prefers-reduced-motion: reduce` (no animated drag-back transition).
  2. **Dynamic viewport units & `touch-action` (`style.css`, `components.css`):**
     - Upgrade remaining `100vh` / `100vw` rules (`#main-content` at `style.css:1212`, `.shell` at `style.css:1333`, `.home-disclosure-help > p` at `style.css:1015`, `.ui-dialog` / `.managed-security-dialog` at `style.css:7323`) to `100dvh` (paired with `100vh` fallback line immediately above where appropriate) and `%` / `100dvw` so mobile address-bar transitions never jump or overflow.
     - Add `touch-action: manipulation` on interactive buttons, links, summaries, tabs, and jump-strip anchors.
  3. **Mobile `<dialog>` ergonomics (`components.css`, `style.css`, `new-tenant-dialog.tsx`, `managed-security.tsx`):**
     - Add an accessible header close button to `NewTenantDialog` with explicit `aria-label="Close new tenant dialog"` (disabled while `busy`, matching Escape behavior and avoiding accessible-name collision with the footer `"Close"` button in `unknown`/`committed` states).
     - Style `.ui-dialog` and `.managed-security-dialog` on `< 768px` with `overscroll-behavior: contain`, `max-height: 90dvh`, compact `1rem` padding, `max-inline-size: calc(100% - 1.5rem)`, sticky header/action separation when scrolling long dialog forms, and comfortable `>= 44px` stacked/wrapped footer buttons with safe-area bottom inset.
  4. **Shared direct-element `ScrollStrip` primitive (`packages/ui/src/scroll-strip.tsx`):**
     - Renders `<nav>` or `<div>` directly as the **single scroll container** (forwarding `className`, `aria-label`, `role`, and standard props with zero wrapper elements so `page-tabs.spec.ts:89-111` asserts `flexWrap === "nowrap"`, `scrollWidth > clientWidth`, and `scrollLeft > 0` directly on `<nav class="page-tabs">`).
     - Automatically calls `scrollIntoView({ block: "nearest", inline: "nearest", behavior: reducedMotion ? "auto" : "smooth" })` on the active `[aria-current="page"], [aria-selected="true"]` child on mount and active-key/route changes (never stealing keyboard focus).
     - Tracks `data-scroll-left` / `data-scroll-right` via `ResizeObserver` + passive `scroll` listener and renders subtle pinned edge cues via `box-shadow: inset ...` (mirroring `ResponsiveTable` in `components.css:458-468`) rather than absolute pseudo-elements inside the scrolling track.
     - Wire onto **all** horizontal tab/jump strips:
       - Property/Owner `.page-tabs` (`shell.tsx:462`)
       - Money views `.page-tabs` (`money.tsx:178` — where `Reports` lives!) and `.money-subtabs` (`money.tsx:190, 203`)
       - Maintenance/Work `.page-tabs` (`work.tsx:153, 162`)
       - Intake `.page-tabs` (`intake.tsx:66`)
       - Home `.home-jump-strip` (`home.tsx:200`)
  5. **Mobile-ready Central Sign-In Portal & Demo Sign-In (`central/index.html:5`, `src/central/style.css`, `hosted-session.tsx`, `style.css`):**
     - Add `viewport-fit=cover` to `application/apps/web/central/index.html:5`.
     - Style `section.operator-sign-in` in `application/apps/web/src/central/style.css` (building cleanly on `src/admin/style.css:118-127`, which already sets `font-size: max(1rem, 1em)` and `min-height: 2.75rem` on controls) with Light/Dark card surface framing matching `auth-shell`, safe-area `body` padding (`max(1rem, env(safe-area-inset-*))`), compact narrow-screen card padding, and full-width mobile buttons on `< 768px`.
     - Polish the demo workspace sign-in view in `hosted-session.tsx` on `< 768px` with full-width `>= 44px` primary button and clean spacing.
- **Acceptance Criteria:**
  - Opening `More` or `FilterBarSheet` at `390×844` sets `overscroll-behavior: contain` on sheet backdrop/body, renders `.ui-bottom-sheet-handle`, supports header drag-down dismiss without swallowing `.ui-bottom-sheet-close` clicks, handles `pointercancel`, clears inline `transform` on close/resize to tablet, and preserves keyboard Escape / Tab focus trap / focus restoration.
  - Opening `/money?tab=reporting` or `/properties/:id/maintenance` at `360×800` auto-scrolls the active tab into view inside `<nav class="page-tabs">`, displays edge scroll cues when overflowing, and passes `page-tabs.spec.ts` unchanged.
  - Central sign-in (`/central/index.html`) renders inside a framed Light/Dark card with `0px` horizontal overflow, `>= 44px` full-width buttons, and `>= 16px` inputs at `320×568` and `390×844`.
  - `NewTenantDialog` renders cleanly at `360×800` with `aria-label="Close new tenant dialog"` (distinct from footer `Cancel`/`Close`) and `0` WCAG 2.2 AA violations.

---

### Slice 2 — Stacked Mobile Data Tables (with Preserved ARIA Semantics & Print Isolation) & Multi-Column Grid Fixes

- **Status:** Complete (Approved) — see [Checkpoint](OPERATOR_MOBILE_EXPERIENCE_DEEP_IMPROVEMENTS_CHECKPOINT.md#slice-2)
- **Target files:**
  - `application/packages/ui/src/responsive-table.tsx`
  - `application/packages/ui/src/components.css`
  - `application/apps/web/src/workflows/money-outstanding-balances.tsx`
  - `application/apps/web/src/workflows/rent-receipt-detail.tsx`
  - `application/apps/web/src/workflows/expense-detail.tsx`
  - `application/apps/web/src/workflows/rent-context.tsx`
  - `application/apps/web/src/workflows/inspection-summary.tsx`
  - `application/apps/web/src/workflows/money-reporting.tsx`
  - `application/apps/web/src/workflows/quote-context.tsx`
  - `application/apps/web/src/workflows/concern-context.tsx`
  - `application/apps/web/src/workflows/command.tsx`
  - `application/apps/web/src/style.css`
  - `application/apps/web/tests/responsive-mobile-tablet.spec.ts`
- **Deliverables:**
  1. **ARIA-safe stacked tables, CSS width/wrap resets & `@media print` isolation (`responsive-table.tsx`, `components.css`, `style.css`):**
     - Export a tiny `STACKED_TABLE_ROLES` constant / helper from `@epm/ui` (`table: { role: "table" }`, `rowgroup: { role: "rowgroup" }`, `row: { role: "row" }`, `columnheader: { role: "columnheader" }`, `rowheader: { role: "rowheader" }`, `cell: { role: "cell" }`) and apply those explicit ARIA roles across **all 9** `stackOnMobile` tables (the 3 existing ones in `quote-context.tsx`, `concern-context.tsx`, `command.tsx` + the 6 newly stacked tables below) so Chromium/WebKit preserve full `table`/`row`/`cell` semantics even when CSS switches cells to `display: block`/`grid` on mobile (preserving screen-reader table navigation and `money.spec.ts:489` at `390px`!).
     - Scope `[data-stack-mobile="true"]` CSS in `components.css` strictly to **`@media screen and (max-width: 767px)`** and add an explicit `@media print` reset in `style.css` so printing from a narrow viewport always renders native print tables.
     - Inside `@media screen and (max-width: 767px)` for `[data-stack-mobile="true"]`, explicitly reset `table { min-width: 0; }` and `:is(th, td) { white-space: normal; overflow-wrap: anywhere; }` so `.receipt-allocation-table` (`min-width: 30rem`, `td:last-child { white-space: nowrap }`) and `.reporting-table` (`white-space: nowrap`) never overflow `320px`/`390px` screens.
     - On `@media screen and (max-width: 767px)`, cap `.ui-table-scroll[data-sticky-col="true"] :is(th, td):first-child` to `max-width: min(11rem, 42vw)` with `white-space: normal; overflow-wrap: anywhere` so the 2 retained horizontal-scroll matrices (`money-reporting.tsx:719` `By property` operating report and `rent-print.tsx:100` `Statement periods`) never lose > 42% of a phone screen to the sticky column.
     - Expose `data-scrollable="true"` on `.ui-table-scroll` whenever `scrollWidth > clientWidth + 1` and show a quiet non-interactive mobile scroll cue (`Swipe horizontally to view all columns`) on overflowing non-stacked matrix tables (`money-reporting.tsx:719`).
  2. **Convert 6 detail/list tables across 5 files to stacked mobile comparison cards (`stackOnMobile` + explicit ARIA roles + structured `data-label` + unclipped captions):**
     1. `money-outstanding-balances.tsx:194`: stack `Property and unit` + bold `Balance` on the card header row, with `Timing` and `View lease` cleanly below (`0px` horizontal scroll at `320–767px`, full semantic `<table>` at `>= 768px`).
     2. `rent-receipt-detail.tsx:266`: mark `<caption>` `ui-sr-only` (keeping the exact accessible name `"Original rent allocations"` / `"Rent allocations"` for `getByRole("table", { name })`; descriptive intro text already renders above) and stack `Rental period` + `Amount applied` in the mobile card header with `Due date` and `Applied on` labeled cleanly below.
     3. `expense-detail.tsx:156` (`Refunds`) & `expense-detail.tsx:253` (`Correction history`): keep `ui-sr-only` `<caption>` (section headings already label each table) and stack `Date` + `Amount` + `Status` pill in the mobile card header with Notes & Void/Replacement/Record actions cleanly below.
     4. `rent-context.tsx:114` (`ScheduleChargeTable`): render visible caption text as a `<p className="ui-muted">` above `<ResponsiveTable>` while retaining `ui-sr-only` `<caption>` on `<table>`, stacking `Rent period` + `Rent expected` in the card header with `Due date` and proration details below.
     5. `inspection-summary.tsx:280` (`Condition comparison table`): add explicit `data-label="Move-in observation"`, `data-label="Move-out observation"`, `data-label="Result"`, and `data-label="Follow-up"` across all `<td>` cells (supporting its all-`<td>` row structure cleanly on mobile while preserving exact desktop and `print = true` table output).
  3. **Fix remaining unstacked multi-column grids & mobile alignment bugs (`style.css`):**
     - `.property-overview-suite-status`: switch to `grid-template-columns: minmax(0, 1fr)` on `< 768px`, with `.property-overview-status-facts` switching to `1fr` on `<= 359px` and `repeat(2, minmax(0, 1fr))` on `360–767px`.
     - `.lease-directory-card dl`: tighten mobile gap (`0.65rem`) and collapse to `1fr` at `<= 359px`.
     - `.page-as-of`: set `text-align: left` at `@media (max-width: 767px)`.
     - `.parent-back-link`: set `display: inline-flex; align-items: center; min-height: var(--tap-min)` on `@media (max-width: 767px), (pointer: coarse)`.
     - `.money-period-filter`: render `Money from` and `Money through` side-by-side (`repeat(2, minmax(0, 1fr))`) on `360–767px`, collapsing to `1fr` at `<= 359px`.
- **Acceptance Criteria:**
  - All 6 newly stacked tables + 3 previously stacked tables preserve `getByRole("table", { name })` / `row` / `cell` accessibility at `390×844` (passing `money.spec.ts:489`), render as clean vertical cards with `0px` table horizontal overflow at `320×568` and `390×844`, and render as standard tables at `768×1024`, `1440×900`, and in `@media print`.
  - `By property` operating report (`money-reporting.tsx`) caps its sticky Property column to `<= 42%` of viewport width at `360×800` and `390×844` and displays the horizontal scroll cue only when overflowing.
  - Multi-unit property overview (`.property-overview-suite-status`), `.page-as-of` left alignment, `.money-period-filter` 2-col date row, and `.parent-back-link` (`>= 44px` height) verify cleanly at `320×568` and `390×844`.

---

### Slice 3 — Field Inspection Walkthrough Ergonomics & Mobile Keyboard Precision

- **Status:** Complete (Approved) — see [Checkpoint](OPERATOR_MOBILE_EXPERIENCE_DEEP_IMPROVEMENTS_CHECKPOINT.md#slice-3)
- **Target files:**
  - `application/apps/web/src/workflows/inspections.tsx`
  - `application/apps/web/src/workflows/inspection-checklist.tsx`
  - `application/apps/web/src/workflows/fields.tsx`
  - `application/apps/web/src/workflows/deposit-fin013-panels.tsx`
  - `application/apps/web/src/shared/search.tsx`
  - `application/apps/web/src/shared/context-reads.tsx`
  - `application/apps/web/src/shared/home-collection-page.tsx`
  - `application/apps/web/src/workflows/tenant-directory.tsx`
  - `application/apps/web/src/workflows/providers.tsx`
  - `application/apps/web/src/workflows/expense-context.tsx`
  - `application/apps/web/src/workflows/maintenance-context.tsx`
  - `application/apps/web/src/workflows/concern-filters.tsx`
  - `application/apps/web/src/style.css`
  - `application/apps/web/tests/responsive-mobile-tablet.spec.ts`
- **Deliverables:**
  1. **Mobile-first Field Inspection Walkthrough (`inspections.tsx`, `inspection-checklist.tsx`, `style.css`):**
     - Enhance `Walkthrough controls` on draft inspections with:
       - Live completion progress summary (`X of Y observations complete`) + labeled semantic `<progress value={completed} max={total} />`.
       - Horizontal `<ScrollStrip>` of room jump pills (`All rooms`, `<Room> (done/total)`) bound to the existing **`room` URL query parameter via `navigateRoom`** (`inspections.tsx:460, 491`), keeping the existing `Room` `<select>` synchronized for desktop/keyboard/test compatibility.
       - Sticky positioning on `< 768px` (`top: calc(var(--mobile-topbar-height) + var(--safe-top))`) with strict **combined SC 2.4.11 height budget**:
         - Measures combined top sticky height (`mobileTopBarHeight + walkthroughBarHeight <= 25%` of `visualViewport?.height ?? window.innerHeight`) and automatically degrades to `position: static` (`data-sticky-static="true"`) when combined chrome exceeds `25%`, on `@media (max-height: 520px)`, when `visualViewport` shrinks for a virtual keyboard, or while any inline observation editor is open (listening to the existing `inspection-edit` event / active draft state).
         - Keeps padding/border height invariant across sticky and static states so `ResizeObserver` never oscillates (mirroring `StickyActionBar`).
         - Syncs `--inspection-walkthrough-bar-height` into `--scroll-pad-top: calc(var(--mobile-topbar-height) + var(--safe-top) + var(--inspection-walkthrough-bar-height, 0px) + 0.75rem)` (`style.css:1927`) and removes `--inspection-walkthrough-bar-height` from `document.documentElement` on unmount, static fallback, non-draft status, or resize to `>= 768px`.
     - In `InspectionObservationCard`:
       - Give `Mark completed` (when open) and `Save and next` / `Save` clear primary accent styling, with `.observation-card-actions` cleanly wrapped at `>= 44px` tap height on mobile.
       - Inside edit mode, lay out `.observation-edit-grid` cleanly at `360–767px` and keep the labeled `Condition` `<select>` intact alongside optional quick-tap condition chips that update the exact same `change({ conditionState })` handler.
     - In `InspectionChecklist`: style move-up / move-down / remove action rows cleanly on `< 768px` with `>= 44px` tap targets and subtle danger styling on `Remove area` / `Remove observation`.
  2. **Mobile keyboard, `inputMode`, & `enterKeyHint` precision (respecting SC 1.3.5 & ZIP+4):**
     - `deposit-fin013-panels.tsx:523`: add `inputMode="decimal"` to the amount input.
     - `fields.tsx:673–702`: infer `type="tel"` when `key === "value" && values.methodKind === "phone"`, `type="email"` when `key === "value" && values.methodKind === "email"`, and add `inputMode="numeric"` on pure integer (`type="number"`) fields.
     - `home-collection-page.tsx:90`: add `inputMode="numeric"` on `Page size`.
     - Search inputs (`search.tsx`, `context-reads.tsx`, `tenant-directory.tsx`, `providers.tsx`, `expense-context.tsx`, `maintenance-context.tsx`, `concern-filters.tsx`): add `enterKeyHint="search"`.
     - `search.tsx`: wrap search controls in `<search aria-label="Search workspace records"><form onSubmit={flushSearch}>...</form></search>` so tapping the mobile keyboard's **Search** button (`Enter`) flushes the pending search query immediately without waiting 250ms.
     - *(Preserves standard text input on `property-edit-fields.tsx:151` `postalCode` for US ZIP+4 hyphens and non-US postal codes, and omits personal `autoComplete` tokens on third-party Tenant/Owner/Property forms per WCAG SC 1.3.5.)*
- **Acceptance Criteria:**
  - On a `390×844` draft inspection with multiple rooms, the walkthrough bar displays live completion progress, switches rooms in one tap via `room` URL param pills, degrades to static whenever combined top chrome exceeds 25% of viewport height (including `320×568`, `844×390` landscape, virtual keyboard, or active inline observation edit), cleans up `--inspection-walkthrough-bar-height` on exit/resize, and keeps focused observation cards unobscured (SC 2.4.11).
  - Existing `leasing-inspections.spec.ts` passes without regression.
  - Updated inputs expose exact expected `type`, `inputMode`, and `enterKeyHint` attributes, and pressing Enter in `MetadataSearch` flushes the query immediately.

---

### Slice 4 — High-Frequency Mobile Screens: Home Collection Filters, Search, Unfinished Forms, Tap-to-Call Contacts, Settings Preview & Final Acceptance

- **Status:** Complete (Approved) — see [Checkpoint](OPERATOR_MOBILE_EXPERIENCE_DEEP_IMPROVEMENTS_CHECKPOINT.md#slice-4)
- **Target files:**
  - `application/apps/web/src/shared/home-collection-page.tsx`
  - `application/apps/web/src/shared/home-property-filter.tsx`
  - `application/apps/web/src/shared/home-inventory-page.tsx`
  - `application/apps/web/src/shared/search.tsx`
  - `application/apps/web/src/shared/recovery-page.tsx`
  - `application/apps/web/src/workflows/identity-detail.tsx`
  - `application/apps/web/src/workflows/identity.tsx`
  - `application/apps/web/src/app/destinations.ts`
  - `application/apps/web/src/app/shell.tsx`
  - `application/apps/web/src/app/preferences.tsx`
  - `application/apps/web/src/style.css`
  - `application/apps/web/tests/responsive-mobile-tablet.spec.ts`
  - `docs/ui/operator-experience.md`
  - `docs/ui/frontend-architecture.md`
  - `docs/active/OPERATOR_MOBILE_EXPERIENCE_DEEP_IMPROVEMENTS_CHECKPOINT.md` (new)
  - `manual/` (affected operator workflow pages)
- **Deliverables:**
  1. **Home Collection `<FilterBarSheet>` & touch pagination (`home-collection-page.tsx`, `home-property-filter.tsx`, `home-inventory-page.tsx`, `style.css`):**
     - Export and reuse `useSelectedProperty` from `home-property-filter.tsx` (reusing the exact TanStack Query key `scope.key("home-selected-property", propertyId)` with zero extra API calls and safe fallback label `"Property filter"`, guaranteeing raw property UUIDs never appear in the `FilterChip` — preserving `home-collections.spec.ts:272`).
     - Wrap `.home-collection-filters` controls inside `<FilterBarSheet>` (keeping `<DynamicFilterForm aria-label="Collection filters">` single-form `FormData` intact) with active removable filter chips (`Property`, `Horizon`, `Page size`) and a compact `Refresh collection` button beside it.
     - Synchronize `horizonDays` and `limit` controls with URL params via value-based `key` (or controlled values) so removing a `FilterChip` immediately updates the mounted sheet DOM and never re-submits stale values.
     - Ensure `onClear` resets only `propertyId`, `horizonDays` (`"7"`), and `limit` (`50`) while **preserving Home round-trip `fromOn` / `throughOn`** parameters (`home-collections.spec.ts:192-194`).
     - Add `.home-collection-filters` to the inline filter-bar CSS selector (`style.css:2188-2208`) so desktop/tablet inline layout stays intact.
     - Style `.home-collection-pagination` links (`← Previous`, `Next →`) and `home-inventory-page.tsx` `Next inventory page` as `.button-link` controls (`>= 44px` tap height, balanced mobile bar).
  2. **Global Search mobile match-count jump strip & compact empty groups (`search.tsx`, `style.css`):**
     - Render a horizontal `<ScrollStrip>` match-count jump bar above results linking to every group with `matchingTotal > 0` or `availability === "unavailable"` (e.g., `Tenants (2)` · `Leases (1)`), with `scroll-margin-top: var(--scroll-pad-top)` on each group `<section id="search-group-<kind>">`.
     - Gate mobile `search-group--empty` compaction strictly on `group.matchingTotal === 0 && !group.items?.length && !cursor` (so empty paginated pages with an active `cursor` retain full pagination controls) and apply compaction purely via CSS while keeping the `<h3>` heading and `"No matching records on this page."` visible and accessible (`search-coverage.spec.ts:78-80`, `context-reads.spec.ts:1431`).
  3. **Unfinished Forms visual action hierarchy (`recovery-page.tsx`, `style.css`):**
     - Style `Continue editing` / `View submission` as a primary `.button-link` (`>= 44px`), `Check submission` as a primary accent button, and `Discard` as a clearly separated danger-outline secondary button.
  4. **Universal Tap-to-Call / Email / Maps (`identity-detail.tsx:296`, `identity.tsx:532`, `style.css`):**
     - Default `linkContacts = true` on `ContactList` (covering `/tenants`, `/parties`, `identity.tsx:532`, and Owner views uniformly) and ensure `.person-contact-value a` has comfortable `>= 44px` tap height on coarse pointers / `< 768px`.
  5. **DRY Capability-Filtered Settings Mobile Bottom-Bar Preview (`destinations.ts`, `shell.tsx`, `preferences.tsx`, `style.css`):**
     - Extract a shared `orderedNavigationDestinations(destinationOrder, capabilities)` helper in `destinations.ts` used by both `shell.tsx:565-572` and `preferences.tsx`.
     - Display a live 5-slot mobile bottom bar preview (`Home` · Slot 2 · Slot 3 · Slot 4 · `More`) computed via `selectMobileNavigationDestinations(orderedNavigationDestinations(draft.destinationOrder, bootstrap.capabilities), draft.hiddenDestinationIds, draft.destinationOrder)` right inside the **Navigation** settings card as the operator reorders or hides destinations, with `>= 44px` touch targets on `.settings-nav-order button` and `.settings-links a`.
  6. **Device-matrix Playwright acceptance & documentation sync:**
     - Extend `responsive-mobile-tablet.spec.ts` to verify all Slice 1–4 improvements across `320×568`, `360×800`, `390×844`, `768×1024`, `1024×768`, and `1440×900` in Light & Dark themes (including WCAG 2.2 AA `axe-core`, SC 2.4.11 focus visibility, SC 2.5.8 touch targets, 200% zoom, and rotation continuity).
     - Update `docs/ui/operator-experience.md`, `docs/ui/frontend-architecture.md`, `manual/`, and record the completion checkpoint.
- **Acceptance Criteria:**
  - Tapping `View all Needs action` on `390×844` shows the compact `<FilterBarSheet>` strip + `Refresh collection`, displays human-readable property chip labels (zero raw UUIDs), keeps `horizonDays`/`limit` synchronized on chip removal, preserves `fromOn`/`throughOn` on Clear, and renders `>= 44px` `.button-link` pagination controls (`home-collections.spec.ts` passes 100%).
  - Searching on `390×844` surfaces a match-count jump strip above results, jumps cleanly below `.mobile-top-bar` to matched groups, and renders `0`-match non-paginated groups compactly with visible `<h3>` headings (`search-coverage.spec.ts` and `context-reads.spec.ts` pass 100%).
  - `Unfinished forms` renders `Continue editing` as a primary `>= 44px` button-link distinct from danger-outlined `Discard` (`recovery-page.spec.ts` and `unfinished-forms.spec.ts` pass 100%).
  - Opening any person via `/parties?identity=...` or `/tenants?identity=...` renders tappable `tel:` / `mailto:` / Maps links (`>= 44px` height on coarse pointers).
  - Reordering/hiding destinations in `Settings → Appearance and navigation` updates the capability-filtered live mobile bottom-bar preview immediately.

---

## 4. Validation & Test Matrix

| Validation Area | Coverage & Assertions |
| --- | --- |
| **Happy paths** | Verified across `320×568`, `360×800`, `390×844`, `768×1024`, `1024×768`, and `1440×900` in Light & Dark themes: sheet `overscroll-behavior: contain` & shared `useSheetDragDismiss` header drag-dismiss; direct-element `ScrollStrip` active-tab auto-scroll & edge cues across all tab bars; Central sign-in mobile card; 6 newly stacked + 3 existing stacked mobile tables with preserved ARIA roles + capped matrix sticky column; fixed multi-unit property overview grid & left-aligned `.page-as-of`; sticky mobile inspection walkthrough progress & `room` pills; input `type`/`inputMode`/`enterKeyHint` + Search Enter flush; Home collection `<FilterBarSheet>` + touch pagination; Search match-count jump strip + compact empty groups; Recovery primary/danger action hierarchy; universal `/parties` tap-to-call; Settings live capability-filtered mobile bottom-bar preview. |
| **Invalid combinations / edge states** | `0` search matches across all groups (no empty jump strip rendered); paginated empty search group (`cursor` present does NOT compact); `0` observations in a draft inspection room; `320×568` ultra-narrow reflow for all stacked tables, `.money-period-filter`, `.property-overview-suite-status`, `.lease-directory-card`, and Central sign-in; landscape `844×390` (`max-height: 520px`), `320×568` combined top-chrome > 25%, virtual-keyboard shrink, and active inline observation edit static degradation for sticky walkthrough bar & `<StickyActionBar>`; `pointercancel` and resize-while-open transform reset on `FilterBarSheet`; `prefers-reduced-motion: reduce` instant sheet dismiss & non-animated `scrollIntoView`; `@media print` native table rendering from narrow viewports; 200% font-size zoom reflow with `0px` unintended horizontal overflow. |
| **WCAG 2.2 AA, SC 2.4.11 & SC 2.5.8** | `axe-core` (`wcag2a`, `wcag2aa`, `wcag21aa`, `wcag22aa`) returns `0` violations in Light and Dark themes on every touched surface (including Central sign-in, `NewTenantDialog`, stacked tables with `getByRole("table"\|"row"\|"cell")` at `390px`, Inspection walkthrough, Search, Recovery, Settings); keyboard focus and anchor jumps (`#search-group-*`, `#observation-*`) land unobscured below sticky bars (SC 2.4.11); coarse-pointer interactive targets meet `>= 44×44px` (SC 2.5.8); third-party forms omit personal `autoComplete` tokens (SC 1.3.5). |
| **Rotation & mounted-state continuity** | Rotating `390×844` ↔ `768×1024` ↔ `1024×768` keeps open Home collection filters, inspection observation drafts (`sessionStorage` + form values), `NewTenantDialog` input, and `BottomSheet`/`FilterBarSheet` mounted state (with zero leftover drag `transform`) intact without losing edits. |
| **Idempotency / retry / rollback** | N/A for new backend mutations (zero write-contract changes); existing inspection observation idempotent patch/conflict resolution, `NewTenantDialog` recovery/replay, and `recovery-page.tsx` reconcile/discard flows verified unaffected. |
| **Persistence / schema / backup & restore** | N/A — zero SQLite DDL, migration, or backup-format changes (`app.workspace_audit` unaffected). |
| **Query-budget / N+1 constraints** | Zero additional API requests introduced across all 4 slices (`useSelectedProperty` shares the existing `home-selected-property` query key; `orderedNavigationDestinations` / `selectMobileNavigationDestinations` and Search match-count jump strip compute purely from already-fetched query data). |
| **Lint, typecheck & build gates** | `npm run lint` (`--max-warnings 0`), `npm run format:check`, `npm run typecheck`, `npm run build`, `npm run build:central`, `npm run package:web`, plus focused Playwright suites (`responsive-mobile-tablet.spec.ts`, `component-tests/responsive-primitives.spec.ts`, `component-tests/central-identity.spec.ts`, `page-tabs.spec.ts`, `home-layout.spec.ts`, `home-collections.spec.ts`, `leasing-inspections.spec.ts`, `money.spec.ts`, `search-coverage.spec.ts`, `context-reads.spec.ts`, `recovery-page.spec.ts`, `unfinished-forms.spec.ts`, `shell.spec.ts`, `work.spec.ts`). |

---

## 5. Slice Progress & Checkpoints

| Slice | Scope | Status | Review | Checkpoint |
| --- | --- | --- | --- | --- |
| **Design** | `UI-MOBILE-003` proposals & 4-slice plan | Approved | Approved (12/12 resolved) | — |
| **Slice 1** | Sheet/Dialog ergonomics, dynamic viewports, `ScrollStrip`, Central sign-in | Complete | Approved (4/4 resolved) | [Slice 1](OPERATOR_MOBILE_EXPERIENCE_DEEP_IMPROVEMENTS_CHECKPOINT.md#slice-1) |
| **Slice 2** | 6 stacked mobile tables (with ARIA & print safety), sticky-col cap, unstacked grid & alignment fixes | Complete | Approved (3/3 resolved) | [Slice 2](OPERATOR_MOBILE_EXPERIENCE_DEEP_IMPROVEMENTS_CHECKPOINT.md#slice-2) |
| **Slice 3** | Field inspection walkthrough bar & mobile keyboard/input precision | Complete | Approved (2/2 resolved) | [Slice 3](OPERATOR_MOBILE_EXPERIENCE_DEEP_IMPROVEMENTS_CHECKPOINT.md#slice-3) |
| **Slice 4** | Home collection filters, Search jump strip, Recovery, Tap-to-Call, Settings preview, final verification | Complete | Approved (2/2 resolved) | [Slice 4](OPERATOR_MOBILE_EXPERIENCE_DEEP_IMPROVEMENTS_CHECKPOINT.md#slice-4) |
