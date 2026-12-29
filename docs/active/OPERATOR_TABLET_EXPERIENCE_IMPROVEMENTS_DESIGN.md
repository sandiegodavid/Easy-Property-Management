# Operator Tablet Experience Improvements (`UI-TABLET-001`)

- **Status:** Completed — All 4 Slices Approved (`0 open, 0 regressed`)
- **Date:** 2026-12-29
- **Follows:** Completed `UI-MOBILE-001`–`UI-MOBILE-003` (documented in [Operator experience](../ui/operator-experience.md) and [Frontend architecture](../ui/frontend-architecture.md))
- **Owning docs:** [Operator experience](../ui/operator-experience.md) · [Frontend architecture](../ui/frontend-architecture.md) · [Product brief](../PRODUCT_BRIEF.md) · [Architecture](../ARCHITECTURE.md) · [Feature backlog](../FEATURE_BACKLOG.md) · [Active index](README.md)
- **Backend / Schema / Audit impact:** Zero backend API, OpenAPI contract, or SQLite schema changes (`app.workspace_audit` unaffected). Strictly frontend layout, shared `packages/ui` responsive primitives, tablet chrome/interaction ergonomics, Admin/Central tablet polish, and Playwright/component-test verification.

---

## 1. Context & Deep Codebase Audit Findings

`UI-MOBILE-001`–`UI-MOBILE-003` delivered a strong mobile (`< 768px`) foundation and introduced the tablet (`768px–1199px`) collapsible navigation rail (`64px` collapsed; `220px` overlay at `768–1023px`, `220px` docked at `1024–1199px`). However, an end-to-end audit of `application/apps/web/src/`, `application/packages/ui/src/`, `application/apps/web/admin/`, and `application/apps/web/central/` reveals that out of 51 `@media` blocks in `style.css` and `components.css`, nearly every responsive upgrade targeted `@media (max-width: 767px)` or `@media (min-width: 1200px)`, leaving tablet viewports (`768×1024`, `820×1180`, `1024×768`, `1180×820`, `1194×834`, and split-screen / docked-rail states) as an awkward middle tier between phone and desktop.

Specifically, the codebase audit confirmed **10 concrete, high-impact tablet UX gaps**:

1. **Bloated dual-row top chrome wastes ~177px on every tablet screen (`style.css:1207-1255, 1369-1391, 1793-1803`, `shell.tsx:629-650`):**
   - At `768–1199px`, `#main-content > .ui-brand` stays visible at full desktop height (`--workspace-header-height: 6.8125rem` = `109px`), AND `.workspace-toolbar` drops to `position: static` inside `.workspace-body` with `padding-bottom: 1rem; margin-bottom: 1.5rem;` (~`68px` more). Together they burn ~`177px` (~23% of a `1024×768` landscape iPad) before the page heading appears.
   - `.workspace-toolbar a` (`Search (Ctrl/⌘ K)`, `Unfinished forms`, `← Back to Home`) is omitted from the `@media (pointer: coarse)` `min-height: var(--tap-min)` rule (`style.css:6297-6306`), leaving toolbar links under `44px` tall on touch tablets.
   - Unlike the mobile top bar, tablets have no direct `Tasks` shortcut in the top bar once navigated away from Home.
2. **Tablet overlay rail ergonomics, sticky touch tooltips & missing safe-area insets (`mobile-navigation.tsx:351-571`, `style.css:1804-1934`):**
   - When `TabletRail` opens as an overlay drawer (`768–1023px`, `data-overlay="true"][data-expanded="true"]`), background `.skip-link`, top chrome, `.workspace-body`, and outer `.hosted-session-banner` are not marked `inert` (unlike `BottomSheet`), `document.body` scroll is not locked, and the drawer lacks a native horizontal swipe-left-to-close gesture.
   - Collapsed rail label tooltips (`style.css:1899-1919`) activate on `:hover` without `@media (hover: hover)`, causing sticky lingering tooltips after tapping a nav icon on touch tablets.
   - `.tablet-rail` and `.workspace-body` omit `env(safe-area-inset-left/right/bottom)` padding on `768–1199px`, letting controls sit flush against iPad curved corners and home indicators in landscape.
3. **Cramped Property Workspace fixed-scroll chrome on tablet (`style.css:364-403`):**
   - `@media (min-width: 768px) and (min-height: 521px)` locks `#main-content:has(.property-workspace)` to `height: 100dvh; overflow: hidden;` so `.property-workspace-content` scrolls internally. On a `1024×768` tablet, `177px` top chrome + `44px` back link + `~145px` `.property-workspace-header` = `~366px` of fixed chrome, leaving only `~402px` (and even less when hosted banners stack or under 200% zoom) for `.property-workspace-content`, which also lacks `overscroll-behavior: contain`.
4. **Viewport-width CSS misses narrow content widths when the tablet rail expands or in portrait (`style.css:2865, 6064, 6417, 6714, 6775, 6804, 7135`):**
   - Inside `.shell--tablet`, `.workspace-body` is only `~652px` wide at `768×1024` portrait (`768 - 64 - 52`) and `~752px` wide at `1024×768` landscape with the docked `220px` rail expanded (`1024 - 220 - 52`).
   - Six hard-coded multi-column grids only collapse at `@media (max-width: 767px)`: `.issue-detail-grid`, `.provider-detail-sections`, `.maintenance-create-grid`, `.tidy-form-grid--two-col`, `.property-address-city-row`, and `.property-overview-suite-status`. At `652px` content width, 2-column detail sections squeeze to `~314px` each.
   - `.maintenance-quote-table` (`min-width: 58rem` = `928px`) overflows BOTH `768×1024` (`652px`) and `1024×768` with expanded docked rail (`752px`), yet only stacks into cards at `@media screen and (max-width: 767px)`.
5. **Tablet data tables lack horizontal scroll cues & sticky-column caps (`components.css:495-599`, `responsive-table.tsx`, `rent-print.tsx:100-104`):**
   - `.ui-table-scroll-hint` (`Swipe horizontally to view all columns`) is `display: none` at `>= 768px`, even when `By property` operating report (`money-reporting.tsx`) overflows horizontally on tablets, and `Statement periods` (`rent-print.tsx:100-104`) omits `scrollHint` altogether.
   - Sticky first-column width capping (`max-width: min(11rem, 42vw)`) applies only at `max-width: 767px`; on `768px` portrait tablets, long property names can claim over half the horizontal scroll window across both horizontal-only tables and `stackOnMobile` tables that stay horizontal at `768–1199px`.
   - `DisclosureRow` (`.ui-summary`) only receives spacious touch padding (`0.875rem 1rem`) and status pill polish at `@media (max-width: 767px)`, not on coarse-pointer tablets.
6. **Field Inspection Walkthrough bar ignores tablets (`inspections.tsx:690-740`, `style.css:3910-3969`):**
   - iPads are a primary field-walkthrough device, yet `InspectionWalkthroughBar` gates sticky positioning strictly on `isMobile` (`< 768px`). On `768–1199px`, the progress bar and room jump pills scroll away immediately.
   - `.inspection-observation-grid` uses `minmax(min(100%, 23rem), 1fr)` (`368px`). At `1024×768` with the docked rail expanded (`752px` content width minus scrollbar), `2 × 368 + 16 = 752px` drops to a single stretched column instead of maintaining balanced 2-column walkthrough cards.
7. **Full-page form actions & coarse-pointer interactive controls on tablet (`sticky-action-bar.tsx`, `components.css:435-465`, `home-disclosure-help.tsx`, `style.css:997-1035, 3951, 6297-6319, 7305`):**
   - `StickyActionBar` (`scope="page"`) only activates sticky behavior on `< 768px` and does not subscribe to `window.visualViewport` for virtual-keyboard shrink detection. On portrait tablets (`768×1024`, `820×1180`), primary Save/Cancel controls sit at the bottom of long Create/Edit forms without sticky ergonomics.
   - `DisclosureHelp` (`home-disclosure-help.tsx:13-29`) uses `onClick={() => setDismissed(false)}` and `:hover`/`:focus-within`, so tapping the `ⓘ` icon on a touch tablet cannot toggle the tooltip closed, its button lacks coarse-pointer `min-width: var(--tap-min)` (only inheriting `min-height: var(--tap-min)` from `style.css:6298`), and `inset-inline-end: 0` in `.filter-label` (`style.css:1016-1029`) can clip off the left edge when a filter sits in column 1 of a tablet grid.
   - `.task-filter-chip` (`style.css:7305`) and `.observation-condition-chip` (`style.css:3951`) inherit `min-height: var(--tap-min)` from `@media (pointer: coarse) { button }` (`style.css:6298`), but should be explicitly verified with comfortable coarse-pointer inline padding and tap targets.
8. **Tablet Home layout pushes secondary sections below the fold in landscape & wraps filters unevenly in portrait (`style.css:1035-1056`, `home.tsx:195-325`):**
   - At `1024×768` / `1180×820` landscape, `.home-work` spans `grid-column: 1 / -1` with unbounded height, pushing `.home-side` (`Calendar and appointments`, `Information review`) and Row 2 `<HomeSummaries />` (`Money snapshot`, `Inventory`) far below the fold whenever `Needs action` has 10+ items.
   - At `768×1024` portrait, `.home-filter-fields` wraps 5 flex items into uneven ragged rows, and the `<ScrollStrip>` Home quick-jump strip (`home.tsx:200`) is hidden (`isMobile` only), forcing long vertical scrolling to reach Money or Inventory.
9. **Uneven flex-wrap directory & collection filter bars on tablet (`style.css:2333-2353, 4829-4842, 7038-7060`):**
   - On `768–1199px`, `FilterBarSheet` renders inline (appropriate for tablet), and while `.maintenance-directory-filters`, `.provider-directory-filters`, and `.tenant-directory-filters` already use CSS Grid, the flex-wrap filter bars (`.read-filters` outside `.money-period-filter`, `.lease-directory-filters`, and `.home-collection-filters`) produce ragged rows and orphaned Clear/Refresh buttons.
10. **Admin portal omits tablet safe-area insets and table-scroll ergonomics (`admin/index.html:5`, `admin/style.css`):**
    - While `central/index.html:5` already sets `viewport-fit=cover` and `central/style.css:1-4` already applies `env(safe-area-inset-*)` body padding (and has no `.table-wrap`), `admin/index.html` lacks `viewport-fit=cover` and `admin/style.css` lacks `env(safe-area-inset-*)` body padding and `overscroll-behavior: contain` / tablet spacing polish on `.table-wrap`, `.admin-shell`, `.filters`, and `.detail-grid`.

---

## 2. Architecture & Design Principles

- **Container-driven responsiveness (`@container workspace` at `>= 768px`):** Per modern web best practices (`size-aware-styling`, `form-factor-adaptation`, `responsive-table`), make `#workspace-content` a named inline-size container (`container: workspace / inline-size;`) **scoped to `@media (min-width: 768px)`** so components adapt cleanly to actual available content width across portrait (`~652px`), docked-expanded landscape (`~752px`), and collapsed-rail landscape (`~908px`), while **never** creating a stacking context on mobile (`< 768px`) that would trap `<FilterBarSheet>` (`.ui-filter-sheet-host--open`, `z-index: 50`) behind sibling `.mobile-top-bar` / `.mobile-bottom-bar` (`z-index: 30`). Existing `@media (max-width: 767px)` collapse rules stay intact as the baseline for mobile, standalone component test fixtures (no `#workspace-content`), and browsers without `@container` support (`@supports not (container-type: inline-size)`).
- **Single-brand, valid ARIA & selector stability:** Keep exactly **one** visible `img.workspace-brand` at every viewport (`320px`–`1440px`), preserve `aside.tablet-rail` (`data-expanded`, `data-overlay`, `epm.tablet.rail.expanded` reload persistence), comply strictly with W3C ARIA in HTML (no nested `<header>`, no `role="dialog"` directly on `<aside>`), keep desktop (`>= 1200px`) and mobile (`< 768px`) contracts intact, and preserve all existing test hooks (`shell.spec.ts`, `context-reads.spec.ts`, `home-layout.spec.ts`, `home-workflows.spec.ts`, `home-drilldowns.spec.ts`, `home-collections.spec.ts`, `portfolio-status.spec.ts`, `work.spec.ts`, `responsive-mobile-tablet.spec.ts`).
- **Touch + keyboard hybrid ergonomics:** Tablets frequently combine touch (`pointer: coarse`, `hover: none`) with hardware keyboards/trackpads (`hover: hover`, `:focus-visible`, `Ctrl/⌘+K`, `Escape`). Gate hover-only tooltips behind `@media (hover: hover)` while keeping `:focus-visible` and tap-toggle interactions universally reachable, enforce `>= 44×44px` hit areas on `@media (pointer: coarse)` (SC 2.5.8), and enforce SC 2.4.11 (`scroll-padding-top` / `scroll-padding-bottom`, `<= 25%` combined sticky chrome budget) across all sticky tablet bars.
- **Zero backend / schema churn & zero extra API calls:** All improvements operate strictly on already-fetched data and frontend CSS/TSX.
- **Explicit non-goals:**
  - No changes to canonical breakpoints (`< 768px` mobile, `768–1199px` tablet, `>= 1200px` desktop; `1024–1199px` docked tablet rail).
  - No new third-party dependencies, polyfills, or backend/OpenAPI changes.
  - No replacement of `window.confirm()` flows relied upon by existing browser tests.

---

## 3. Cohesive Implementation Slices

### Slice 1 — Unified Tablet Top Chrome, Overlay Drawer Ergonomics & Property Workspace Space Recovery

- **Status:** Completed — Approved (`6ca24623`, 0 open / 0 regressed) ([Checkpoint](OPERATOR_TABLET_EXPERIENCE_IMPROVEMENTS_CHECKPOINT.md#slice-1--unified-tablet-top-chrome-overlay-drawer-ergonomics--property-workspace-space-recovery))
- **Target files:**
  - `application/apps/web/src/app/shell.tsx`
  - `application/apps/web/src/app/mobile-navigation.tsx`
  - `application/apps/web/src/style.css`
  - `application/apps/web/tests/responsive-mobile-tablet.spec.ts`
- **Deliverables:**
  1. **Unified `.tablet-top-bar` & `.shell--tablet` grid-row geometry (`shell.tsx`, `mobile-navigation.tsx`, `style.css`):**
     - Hide `#main-content:has(.shell--tablet) > .ui-brand` on `768–1199px` and render a single unified `<header className="tablet-top-bar" aria-label="Workspace bar">` spanning `grid-column: 1 / -1; grid-row: 1;` inside `.shell--tablet` (`min-height: calc(var(--tablet-topbar-height) + var(--safe-top))`, `--tablet-topbar-height: 3.5rem` / `56px`).
     - Update `.shell--tablet` on `768–1199px` to own the full viewport height (`min-height: 100dvh; grid-template-rows: auto minmax(0, 1fr);`) with explicit `grid-row: 2;` on `.tablet-rail` and `.workspace-body` (and `min-height: 0;` on `.workspace-body` so Property Workspace's fixed-scroll flex chain constrains row 2 cleanly to `minmax(0, 1fr)` without clipping `.property-workspace-content`). Update `--workspace-header-height: calc(var(--tablet-topbar-height) + var(--safe-top))` on `768–1199px` so sticky/overlay heights stay exact.
     - Inside `<header className="tablet-top-bar">`, place `<h1 className="tablet-top-bar-brand"><Link to="/home" aria-label="Stedana home"><StedanaBrand variant="operator" /></Link></h1>` on the left (`max-height: 28px`) and a `<div className="workspace-toolbar">` (NOT a nested `<header>`) on the right containing `Search (Ctrl/⌘ K)` (`#search-entry`), `Tasks` (`/tasks`), `Unfinished forms` (with count badge), and `<HomeReturn />`. Reset `.tablet-top-bar .workspace-toolbar` spacing/border (`padding-bottom: 0; margin-bottom: 0; border-bottom: 0;`) so `style.css:1793-1803` never inflates `.tablet-top-bar` above `<= 68px`, and use `flex-wrap: wrap` so `200%` zoom never overlaps brand and toolbar links.
     - Keep `.home-tasks-desktop-only` (`Tasks` inside `.home-queue-links` in `home.tsx:249`) visible on tablet so `home-layout.spec.ts:886` remains untouched, while `.tablet-top-bar`'s `Tasks` link gives operators direct access from all non-Home pages as well.
     - Enforce `min-height: var(--tap-min)` (`44px`) on `.tablet-top-bar a` / `.workspace-toolbar a` on `768–1199px` / `(pointer: coarse)`.
  2. **Upgraded `TabletRail` overlay ARIA, `inert`, scroll lock & guarded swipe-left (`mobile-navigation.tsx`, `shell.tsx`, `style.css`):**
     - Preserve `<aside className="tablet-rail">` as the outer element (`shell.spec.ts:429` contract). Per W3C ARIA in HTML (`<aside>` cannot take `role="dialog"`), when `isOverlayOpen` is true set `role="none"` on `<aside className="tablet-rail">` and omit `aria-label` from `<aside>`, placing `role="dialog" aria-modal="true" aria-label="Workspace navigation"` on an inner drawer wrapper `<div className="tablet-rail-inner">` (when collapsed or docked, `<aside>` keeps its implicit `complementary` landmark role + `aria-label="Workspace navigation"`, and `.tablet-rail-inner` has no dialog role).
     - While `isOverlayOpen` is true (`useLayoutEffect` with full cleanup on collapse/dock/unmount), apply `inert` to `.skip-link`, `.tablet-top-bar`, `.workspace-body`, AND any outer `.hosted-session-banner` outside `#main-content` (`hosted-session.tsx:192`, `managed-security.tsx:596`), and lock `document.body.style.overflow = "hidden"` (restoring the prior value on cleanup, matching `useSheetDialog`).
     - Add a guarded horizontal swipe-left-to-close gesture on the open overlay drawer: ignore non-primary pointers / non-primary mouse buttons; record start `(x, y)` on `pointerdown` **without** calling `setPointerCapture`; abort tracking if vertical scroll dominates first (`|dy| >= 12px && |dy| >= |dx|`); defer `setPointerCapture(pointerId)` and inline `transform` tracking strictly until horizontal swipe-left intent is confirmed (`dx <= -12px && |dx| > |dy|`); dismiss at `dx <= -56px`; suppress only a trailing synthetic `click` if a drag actually engaged (so taps on `<NavLink>` / `<button>` inside the rail activate natively); and clear inline `transform` on `pointerup`, `pointercancel`, `lostpointercapture`, close, dock, or unmount.
     - Gate collapsed rail `:hover` tooltips behind `@media (hover: hover)` while retaining `:focus-visible` tooltips universally so touch-only tablets never display stuck tooltips after tapping an icon.
     - Add `env(safe-area-inset-left/right/bottom)` padding to `.tablet-rail` and `.workspace-body` on `768–1199px`, and compact `.hosted-session-banner` spacing on `768–1199px` into a clean slim flex row without hiding status/actions.
  3. **Property Workspace tablet space recovery (`style.css`):**
     - Tighten `.property-workspace-header` margins/spacing on `768–1199px` and add `overscroll-behavior: contain` to `.property-workspace-content`.
     - Guard the fixed `100dvh` inner-scroll lock on `768–1199px` to `@media (min-width: 768px) and (max-width: 1199px) and (min-height: 680px)` (keeping desktop `>= 1200px` at `min-height: 521px` so `context-reads.spec.ts:542` at `1280×720` is untouched) and release inner-scroll lock when hosted banners (`.hosted-maintenance-banner`, `.workspace-degraded-banner`) stack above `.property-workspace`, ensuring `.shell--tablet` row 2 (`minmax(0, 1fr)`) constrains `.workspace-body` cleanly when locked.
- **Acceptance Criteria:**
  - At `768×1024` and `1024×768`, top chrome height drops from ~`177px` to `<= 68px` (single visible `img.workspace-brand`, no nested `<header>`, `Search`, `Tasks`, `Unfinished forms`, and `← Back to Home` all `>= 44px` tall on coarse pointers, zero overlap at `200%` zoom).
  - Opening the overlay rail at `768×1024` keeps `aside.tablet-rail` (`role="none"`), sets `role="dialog" aria-modal="true"` on `.tablet-rail-inner`, marks `.skip-link`, `.tablet-top-bar`, `.workspace-body`, and outer `.hosted-session-banner` `inert`, locks `document.body` scroll, supports guarded swipe-left dismissal (without breaking rail `<NavLink>` taps) and `pointercancel` snap-back, restores focus cleanly on Escape/scrim/swipe, passes `axe-core` WCAG 2.2 AA with 0 violations, and leaves `shell.spec.ts`, `home-workflows.spec.ts`, `home-drilldowns.spec.ts`, and `home-collections.spec.ts` passing 100%.
  - Collapsed rail icons on touch-emulated tablets (`hover: none`) do not leave lingering hover tooltips; keyboard `:focus-visible` still reveals tooltips.
  - Property Workspace at `768×1024` and `1024×768` passes WCAG 2.2 AA (`axe-core`) with `0px` horizontal overflow, zero clipping of `.property-workspace-content`, and `>= 110px` more visible content height.

---

### Slice 2 — Container-Query Adaptive Grids (`@container workspace`) & Tablet Data Table Ergonomics

- **Status:** Completed — Approved (`62ab3371`, 0 open / 0 regressed) ([Checkpoint](OPERATOR_TABLET_EXPERIENCE_IMPROVEMENTS_CHECKPOINT.md#slice-2--container-query-adaptive-grids-container-workspace--tablet-data-table-ergonomics))
- **Target files:**
  - `application/packages/ui/src/components.css`
  - `application/packages/ui/src/responsive-table.tsx`
  - `application/apps/web/src/style.css`
  - `application/apps/web/src/workflows/rent-print.tsx`
  - `application/apps/web/component-tests/responsive-primitives-fixture.tsx`
  - `application/apps/web/component-tests/responsive-primitives.spec.ts`
  - `application/apps/web/tests/responsive-mobile-tablet.spec.ts`
- **Deliverables:**
  1. **Named workspace container scoped to `>= 768px` (`style.css`):**
     - Declare `#workspace-content { container: workspace / inline-size; }` strictly inside `@media (min-width: 768px)` so `#workspace-content` never creates a stacking context on mobile (`< 768px`) that would trap `<FilterBarSheet>` (`.ui-filter-sheet-host--open`) beneath `.mobile-top-bar` / `.mobile-bottom-bar`. Retain all existing `@media (max-width: 767px)` collapse rules as the baseline for mobile, standalone component-test fixtures, and browsers without `@container` support (`@supports not (container-type: inline-size)`).
     - Adapt hard-coded multi-column grids cleanly via `@container workspace` at `>= 768px`:
       - `.issue-detail-grid` → `1fr` when container `< 48rem` (`768px`, stacking both `768×1024` portrait and `1024×768` with docked rail expanded, while staying 2-col at `1024×768` collapsed rail `~908px` and desktop)
       - `.provider-detail-sections` → `1fr` when container `< 48rem`
       - `.maintenance-create-grid` → `1fr` when container `< 44rem` (`704px`, stacks in portrait, stays 2-col in landscape)
       - `.tidy-form-grid--two-col` → `1fr` when container `< 42rem` (`672px`)
       - `.property-address-city-row` → `minmax(0, 1fr) minmax(0, 1fr)` (City spanning full width / balanced 2-col) when container `< 44rem`
       - `.property-overview-suite-status` → `1fr` when container `< 44rem`
  2. **Container-aware Maintenance Quote comparison cards (`style.css`, `components.css`, `responsive-table.tsx`):**
     - Inside `@media screen and (min-width: 768px) { @container workspace (inline-size < 52rem) { ... } }` (`832px`), supply BOTH the full base stacked-table rules for `.maintenance-quote-scroll[data-stack-mobile="true"]` (visually-hidden `thead`, `table/tbody/tr/th/td { display: block }`, `td[data-label]::before { content: attr(data-label) ": "; }`, `position: static; box-shadow: none; max-width: none` sticky-column reset) AND the quote-specific comparison card grid overrides (`style.css:7177-7242`), keeping `@media print` native tables completely untouched.
     - Update `syncStackedTableRoles` in `responsive-table.tsx` so it detects stacked rendering via actual computed layout (`getComputedStyle(table).display === "block"` inside `ResizeObserver` / media changes) in addition to `max-width: 767px`, ensuring ARIA `table`/`rowgroup`/`row`/`cell`/`rowheader` roles stay synced whenever `.maintenance-quote-scroll` stacks on tablet and revert cleanly when expanded to table layout.
  3. **Tablet `ResponsiveTable` scroll hints, definite sticky-column cap & `DisclosureRow` touch comfort (`components.css`, `rent-print.tsx`):**
     - Show `.ui-table-scroll-hint` on overflowing non-stacked tables (`data-scrollable="true"`) across `@media screen and (max-width: 1199px)` (not just `< 768px`), and pass `scrollHint` to `Statement periods` in `rent-print.tsx:100-104`.
     - Add a definite tablet sticky first-column cap at `@media screen and (min-width: 768px) and (max-width: 1199px)` on `.ui-table-scroll[data-sticky-col="true"] :is(th, td):first-child` (covering both horizontal-only tables and `stackOnMobile` tables that stay horizontal on tablet, while stacked `.maintenance-quote-scroll` resets `position: static; max-width: none`):
       `max-width: min(14rem, 28vw); max-width: min(14rem, 34cqi); white-space: normal; overflow-wrap: anywhere;` (at `768×1024`, `34cqi` of `652px` = `221.7px` = `34.0%`, `28vw` fallback = `215px` = `33.0%`; at `1024×768`, capped at `14rem` = `224px` = `<= 30%`, never resolving against an overflowing `table-layout: auto` width).
     - Add `@media (pointer: coarse)` padding/spacing polish (`padding: 0.75rem 1rem; gap: 0.75rem; min-height: var(--tap-min)`) on `.ui-summary` so `DisclosureRow` items feel spacious on touch tablets without changing desktop mouse density.
- **Acceptance Criteria:**
  - At `390×844` mobile, `#workspace-content` has `container-type: normal` (no stacking context), and `<FilterBarSheet>` remains above `.mobile-top-bar` and `.mobile-bottom-bar`.
  - At `768×1024` portrait (`~652px` content width) AND `1024×768` landscape with docked rail expanded (`~752px` content width), `.issue-detail-grid` and `.provider-detail-sections` stack to 1 clean column, while collapsing the rail at `1024×768` (`~908px` content width) smoothly expands them back to 2 columns via `@container workspace`.
  - Maintenance quote comparison renders zero-overflow stacked cards with hidden `thead`, visible `::before` labels, static first column, and synced ARIA `table`/`row`/`cell` roles at `768×1024`, and prints as a native table under `@media print`.
  - `By property` (`money-reporting.tsx`), `Statement periods` (`rent-print.tsx`), and `stackOnMobile` + `stickyFirstColumn` tables cap their sticky first column to `<= 34%` of visible `.ui-table-scroll` container width and display `.ui-table-scroll-hint` when overflowing at `768×1024` and `1024×768`.

---

### Slice 3 — Tablet Field Inspection Walkthrough, Tablet Sticky Form Actions & Touch Controls

- **Status:** Completed — Approved (`ff178a4e`, 0 open / 0 regressed) ([Checkpoint](OPERATOR_TABLET_EXPERIENCE_IMPROVEMENTS_CHECKPOINT.md#slice-3--tablet-field-inspection-walkthrough-tablet-sticky-form-actions--touch-controls))
- **Target files:**
  - `application/apps/web/src/workflows/inspections.tsx`
  - `application/apps/web/src/shared/home-disclosure-help.tsx`
  - `application/packages/ui/src/sticky-action-bar.tsx`
  - `application/packages/ui/src/components.css`
  - `application/apps/web/src/style.css`
  - `application/apps/web/component-tests/responsive-primitives.spec.ts`
  - `application/apps/web/tests/responsive-mobile-tablet.spec.ts`
- **Deliverables:**
  1. **Tablet sticky `InspectionWalkthroughBar` & 2-col landscape observation cards (`inspections.tsx`, `style.css`):**
     - Extend `InspectionWalkthroughBar` sticky support from `isMobile` (`< 768px`) to `isCompact` (`<= 1199px`, i.e., mobile + tablet):
       - Compute `topBarHeight = isMobile ? (document.querySelector(".mobile-top-bar")?.getBoundingClientRect().height ?? 52) : 0` so tablet never wrongly deducts `52px` from its `25%` SC 2.4.11 budget.
       - On tablet (`768–1199px`), stick at `top: 0` (since `.tablet-top-bar` scrolls cleanly out of view), measuring `barHeight <= viewportHeight * 0.25` and automatically degrading to `position: static` on short viewports (`<= 520px`), virtual-keyboard shrink (`visualViewport.height < innerHeight - 100`), or active inline observation edit.
       - Publish `--inspection-walkthrough-bar-height` into tablet `--scroll-pad-top: calc(var(--inspection-walkthrough-bar-height, 0px) + 0.75rem)` and clean up on unmount / static / desktop resize (`>= 1200px`).
     - Adjust `.inspection-observation-grid` to `repeat(auto-fit, minmax(min(100%, 20.5rem), 1fr))` so landscape tablets (`1024×768`, `1180×820`) render clean 2-column observation cards even when the docked `220px` rail is expanded (`~752px` content width).
  2. **Tablet `scope="page"` `StickyActionBar` with `visualViewport` keyboard detection & invariant spacing (`sticky-action-bar.tsx`, `components.css`, `style.css`):**
     - Enable sticky positioning for `StickyActionBar` (`scope="page"` only — leaving `scope="inline"` DisclosureRow forms in flow) on tablet (`768–1199px`) when `min-height: 521px`, not `disabled`, no virtual-keyboard shrink (`window.visualViewport` subscription checking `vv.height < window.innerHeight - 100`), and `barHeight <= viewportHeight * 0.25`.
     - Gate `activeStickyBarHeights` registration strictly on `(isMobile || (isTablet && scope === "page"))` so `scope="inline"` DisclosureRow bars never pollute `--active-sticky-bar-height` on tablet.
     - Define tablet invariant padding/border (`padding-block`, `border-top`) and `--sticky-bar-pad-x` (`style.css:7826`) on `.ui-sticky-action-bar[data-sticky-scope="page"]` at `768–1199px` so `ResizeObserver` cannot oscillate between sticky and static states and buttons retain horizontal breathing room inside `.command-editor`.
     - Sync `--active-sticky-bar-height` into tablet `--scroll-pad-bottom: calc(var(--active-sticky-bar-height, 0px) + 0.75rem)` so keyboard-focused form controls never hide behind the sticky bar (SC 2.4.11), and release cleanly on unmount / static / desktop resize (`>= 1200px`).
  3. **Touch-ready `DisclosureHelp` state machine & chip target verification (`home-disclosure-help.tsx`, `style.css`):**
     - Upgrade `DisclosureHelp` with an explicit `open` + `dismissed` state machine (`aria-expanded={open}`, `data-open={open}`, `data-dismissed={dismissed}`):
       - CSS shows `<p role="tooltip">` when `[data-open="true"]`, OR `:not([data-dismissed="true"]):focus-within` (preserving programmatic `.focus()` visibility required by `portfolio-status.spec.ts:112, :1368`), OR inside `@media (hover: hover)` when `:not([data-dismissed="true"]):hover`.
       - Clicking/tapping toggles cleanly: if `open` is true, set `open = false, dismissed = true` (immediately closing even while focused!); if `open` is false, set `open = true, dismissed = false`. `onFocus` clears `dismissed` (so keyboard Tab / `.focus()` reveals the tooltip); `Escape` and outside `pointerdown` set `open = false, dismissed = true`; `onBlur` leaving the wrapper resets `open = false, dismissed = false`.
     - Add `min-width: var(--tap-min)` (alongside `min-height: var(--tap-min)`) on `.home-disclosure-help > button` under `@media (pointer: coarse)` so hit targets are `>= 44×44px`.
     - Prevent left-edge tooltip clipping in `.filter-label > .home-disclosure-help > p` by aligning to `inset-inline-start: 0; inset-inline-end: auto; max-width: min(20rem, calc(100vw - 2rem));` inside `.filter-label` (matching `.ownership-date-heading` at `style.css:3438`).
     - Verify `.task-filter-chip` (`style.css:7305`) and `.observation-condition-chip` (`style.css:3951`) maintain `>= 44px` height and comfortable coarse-pointer inline padding on `@media (pointer: coarse)`.
  4. **SC 2.4.11 test helper extension (`responsive-mobile-tablet.spec.ts`):**
     - Extend `assertFocusNotObscured` (`responsive-mobile-tablet.spec.ts:219-224`) to include `.inspection-walkthrough-bar:not([data-sticky-static="true"])` so Tab traversal checks explicitly verify the sticky tablet walkthrough bar.
- **Acceptance Criteria:**
  - On a draft inspection at `768×1024` and `1024×768`, `InspectionWalkthroughBar` sticks within the `<= 25%` SC 2.4.11 budget (`topBarHeight = 0` on tablet), keeps focused `#observation-*` cards unobscured below it (verified by `assertFocusNotObscured`), degrades to static during inline Edit / `max-height: 520px` / `visualViewport` shrink, and renders 2 observation columns at `1024×768` even with the docked rail expanded.
  - On a full-page create/edit form (e.g., `/tasks?workflow=task.create`) at `768×1024`, `<StickyActionBar scope="page">` sticks cleanly at the bottom with invariant spacing, publishes `--active-sticky-bar-height` (while `scope="inline"` does not), degrades cleanly on tall/short/disabled/`visualViewport` shrink, and passes SC 2.4.11 Tab focus traversal + 200% zoom checks.
  - `DisclosureHelp` preserves `.focus()` visibility (`portfolio-status.spec.ts` passes 100%), toggles open and closed cleanly on repeated taps at `768×1024` (`hasTouch: true`), closes on outside tap and `Escape`, never clips off the left viewport edge in `.filter-label`, and meets `>= 44×44px` coarse-pointer sizing.

---

### Slice 4 — Tablet Home Landscape/Portrait Split, Balanced Filter Grids, Admin/Central Tablet Polish & Final Acceptance

- **Status:** Completed — Approved (`493ca09e`, 0 open / 0 regressed) ([Checkpoint](OPERATOR_TABLET_EXPERIENCE_IMPROVEMENTS_CHECKPOINT.md#slice-4--tablet-home-landscapeportrait-split-balanced-filter-grids-admincentral-tablet-polish--final-acceptance))
- **Target files:**
  - `application/apps/web/src/shared/home.tsx`
  - `application/apps/web/src/style.css`
  - `application/apps/web/admin/index.html`
  - `application/apps/web/src/admin/style.css`
  - `application/apps/web/src/central/style.css`
  - `application/apps/web/tests/home-layout.spec.ts`
  - `application/apps/web/tests/responsive-mobile-tablet.spec.ts`
  - `docs/ui/operator-experience.md`
  - `docs/ui/frontend-architecture.md`
  - `manual/daily-operation.md`
  - `manual/leases-and-inspections.md`
  - `docs/active/OPERATOR_TABLET_EXPERIENCE_IMPROVEMENTS_CHECKPOINT.md` (new)
  - `docs/active/README.md`
- **Deliverables:**
  1. **Orientation- & container-aware Tablet Home (`home.tsx`, `style.css`, `home-layout.spec.ts`):**
     - Render `<ScrollStrip className="home-jump-strip">` when `isMobile || isTablet` (staying unmounted on desktop `>= 1200px`), and hide `.home-jump-strip` via `@container workspace (inline-size >= 50rem)` so wide landscape tablets omit it while narrow portrait tablets (`768×1024`, `820×1180`, or `1024×768` docked-rail expanded) get one-tap jumps to `Work queue`, `Money`, `Calendar`, `Review`, and `Inventory`. Update `home-layout.spec.ts:885` accordingly (asserting `.home-jump-strip` is visible on `768×1024` portrait tablet and hidden on wide `1024×768` collapsed-rail landscape tablet, while `.home-tasks-desktop-only` remains visible in `.home-queue-links`).
     - When `@container workspace (inline-size >= 50rem)` on tablet (`768–1199px`, e.g., `1024×768` collapsed rail or `1180×820` docked rail):
       - Render `.home-grid` as a crisp asymmetric 2-column split (`grid-template-columns: minmax(0, 1.45fr) minmax(0, 1fr); grid-template-rows: auto auto; align-items: stretch;`), placing `.home-work` on the left and restoring `.home-side { display: flex; flex-direction: column; gap: 1rem; min-height: 0; }` (`Calendar and appointments` + `Information review`) directly beside it in Row 1, with Row 2 `<HomeSummaries />` (`Money snapshot` + `Inventory`) immediately below.
       - Cap `.home-work` to `max-height: clamp(24rem, 58dvh, 38rem)` and explicitly port the desktop flex + internal-scroll rules (`.home-work > [role="tabpanel"]:not([hidden])`, `.home-live`, `.home-grid .home-section`, `.home-grid .home-section > .ui-region`, `.home-grid .ui-region > div[aria-busy] { flex: 1; min-height: 0; overflow-y: auto; scrollbar-gutter: stable; }`) so `.home-work` scrolls cleanly instead of clipping and Row 2 summaries remain immediately reachable.
     - When `@container workspace (inline-size < 50rem)` on tablet (portrait `768×1024` / `820×1180`, or `1024×768` docked rail expanded): preserve `.home-work { grid-column: 1 / -1; max-height: none; }` above the 2-column `.home-side` (`display: contents`) + `<HomeSummaries />` cards (matching `home-layout.spec.ts:555-568`), and render `.home-filter-fields` in a balanced 2-column tablet grid (Property + Horizon; From + Through; clean Clear button placement).
  2. **Balanced Tablet Directory & Collection Filter Grids (`style.css`):**
     - On `768–1199px`, upgrade the flex-wrap filter bars (`.read-filters:not(.money-period-filter)`, `.lease-directory-filters`, `.home-collection-filters`) to balanced CSS Grid (`grid-template-columns: repeat(auto-fit, minmax(min(100%, 13rem), 1fr)); align-items: end;`), applying `width: 100%` strictly to text/date/select controls (`input:not([type="checkbox"]):not([type="radio"]), select`) so checkboxes/radios keep natural sizing, keeping `.read-filters.money-period-filter` and already-grid bars (`.tenant-directory-filters` with `minmax(0, 1fr) auto`, `.maintenance-directory-filters`, `.provider-directory-filters`) intact, and aligning `.ui-filter-inline-clear` cleanly on its track (`align-self: end; justify-self: start;`).
  3. **Admin & Central Portals Tablet Polish (`admin/index.html`, `admin/style.css`, `central/style.css`):**
     - Add `viewport-fit=cover` to `admin/index.html` and `env(safe-area-inset-*)` body padding + `overscroll-behavior: contain` on `.table-wrap` in `admin/style.css`, plus tablet `768–1199px` `.admin-shell` padding, `.filters` alignment, and `.detail-grid` breathing room (noting `central/index.html` already includes `viewport-fit=cover` and `central/style.css` already applies `env(safe-area-inset-*)`; refine `central/style.css` tablet card/spacing polish only where beneficial).
  4. **Tablet Device-Matrix Playwright Verification & Docs Sync:**
     - Add dedicated `UI-TABLET-001` tests in `responsive-mobile-tablet.spec.ts` covering `768×1024`, `820×1180`, `1024×768` (rail collapsed & expanded), and `1180×820` across Light & Dark themes, coarse touch (`hasTouch: true`), 200% zoom, WCAG 2.2 AA `axe-core`, SC 2.4.11 focus visibility, SC 2.5.8 touch targets, and portrait↔landscape rotation continuity.
     - Update `docs/ui/operator-experience.md`, `docs/ui/frontend-architecture.md`, `manual/daily-operation.md`, `manual/leases-and-inspections.md`, `docs/active/README.md`, and write `docs/active/OPERATOR_TABLET_EXPERIENCE_IMPROVEMENTS_CHECKPOINT.md`.
- **Acceptance Criteria:**
  - At `1024×768` (rail collapsed) and `1180×820` (rail expanded), Home displays `.home-work` (scrollable within `clamp(24rem, 58dvh, 38rem)`) and `.home-side` (`Calendar and appointments`, `Information review`) side by side above the fold with Row 2 `<HomeSummaries />` (`Money snapshot`, `Inventory`) immediately below and `.home-jump-strip` hidden; at `768×1024` portrait, Home renders a balanced 2-column filter grid, visible `<ScrollStrip>` `.home-jump-strip`, full-width uncapped `.home-work`, and 2-column side/summary cards with `0px` overflow.
  - All directory and Home collection filter bars align cleanly in balanced rows at `768×1024` and `1024×768` (preserving `.tenant-directory-filters` checkbox layout and `.money-period-filter`), and all impacted suites (`home-collections.spec.ts`, `home-layout.spec.ts`, `home-workflows.spec.ts`, `home-drilldowns.spec.ts`, `context-reads.spec.ts`, `shell.spec.ts`, `portfolio-status.spec.ts`, `work.spec.ts`, `leasing-inspections.spec.ts`, `money.spec.ts`, and `responsive-mobile-tablet.spec.ts`) pass 100%.
  - Admin & Central portal component tests (`admin-identity.spec.ts`, `admin-lite.spec.ts`, `central-identity.spec.ts`) pass cleanly at `768×1024` and `1024×768` with zero overflow.

---

## 4. Validation & Test Matrix

| Validation Area | Coverage & Assertions |
| --- | --- |
| **Happy paths** | Verified at `768×1024`, `820×1180`, `1024×768` (rail collapsed & expanded), and `1180×820` (plus desktop `1440×900` & mobile `390×844` regression checks) in Light & Dark themes: unified `.tablet-top-bar`, overlay drawer inner `role="dialog"` + `inert` + body scroll lock + guarded swipe-left-to-close + `hover: hover` tooltip gate, `@container workspace` (scoped `>= 768px`) grid/quote-card adaptation on rail toggle & rotation, tablet `ResponsiveTable` scroll hints & `<= 34%` definite sticky-column cap, sticky tablet `InspectionWalkthroughBar` + 2-col landscape observation cards, tablet `StickyActionBar` on full-page forms, tap-toggle `DisclosureHelp`, orientation/container-aware tablet Home split, balanced tablet filter grids, and Admin/Central safe-area polish. |
| **Invalid combinations / edge states** | `max-height: 520px` short tablet landscape or virtual-keyboard shrink (`visualViewport` drop) degrades sticky walkthrough bar & `StickyActionBar` to static and clears CSS height vars; `disabled` (locked/`outcome_unknown`/conflicted) form disables sticky bar; `pointercancel` / `lostpointercapture` / rotating portrait→landscape mid-swipe resets overlay rail `transform` cleanly; hosted banner stack (`maintenance` + `capacity` + `degraded`) releases Property Workspace `100dvh` lock so content stays scrollable; `200%` root font-size zoom at `768×1024` and `1024×768` causes `0px` horizontal overflow and zero top-bar overlap; `@media print` restores native quote/data tables; mobile `< 768px` keeps `container-type: normal` so `FilterBarSheet` stays above mobile bars. |
| **WCAG 2.2 AA, SC 2.4.11 & SC 2.5.8** | `axe-core` (`wcag2a`, `wcag2aa`, `wcag21aa`, `wcag22aa`) returns `0` violations in Light & Dark themes across tablet viewports (including open overlay drawer); Tab traversal on tablet forms and sticky inspection walkthrough lands unobscured (`assertFocusNotObscured` covers `.inspection-walkthrough-bar:not([data-sticky-static="true"])`, SC 2.4.11); coarse-pointer touch targets (`hasTouch: true` at `768×1024`) meet `>= 44×44px` on `.tablet-top-bar a`, `.tablet-rail`, `.ui-summary`, `DisclosureHelp`, `.task-filter-chip`, `.observation-condition-chip`, and `.page-tabs` (SC 2.5.8); overlay rail sets `inert` on `.skip-link`, `.tablet-top-bar`, `.workspace-body`, and outer `.hosted-session-banner`, locks body scroll, and restores focus on dismiss. |
| **Rotation & mounted-state continuity** | Rotating `768×1024 ↔ 1024×768` and toggling the docked rail keeps `<Outlet />`, open form drafts, inspection observation edits, and filter inputs mounted with zero lost edits or stuck transforms. |
| **Idempotency / retry / rollback** | N/A — zero backend write-contract changes; existing inspection, form recovery, and navigation preference saves verified unaffected. |
| **Persistence / schema / backup & restore** | N/A — zero SQLite DDL, migration, or backup changes (`app.workspace_audit` unaffected). |
| **Query-budget / N+1 constraints** | Zero additional API requests introduced across all 4 slices. |
| **Lint, typecheck & build gates** | `npm run format:check`, `npm run lint` (`--max-warnings 0`), `npm run typecheck`, `npm run build`, `npm run build:admin`, `npm run build:central`, `npm run package:web`, plus focused component & Playwright suites: `responsive-primitives.spec.ts`, `admin-lite.spec.ts`, `admin-identity.spec.ts`, `central-identity.spec.ts`, `responsive-mobile-tablet.spec.ts`, `shell.spec.ts`, `home-layout.spec.ts`, `home-collections.spec.ts`, `home-workflows.spec.ts`, `home-drilldowns.spec.ts`, `context-reads.spec.ts`, `portfolio-status.spec.ts`, `work.spec.ts`, `leasing-inspections.spec.ts`, and `money.spec.ts`. |

---

## 5. Slice Progress & Checkpoints

| Slice | Scope | Status | Review | Checkpoint |
| --- | --- | --- | --- | --- |
| **Design** | `UI-TABLET-001` audit & 4-slice plan | Approved | Approved (`4b43c347`, 0 open / 0 regressed) | — |
| **Slice 1** | Unified tablet top chrome, overlay drawer ergonomics, Property Workspace space recovery | Completed | Approved (`6ca24623`, 0 open / 0 regressed) | [Checkpoint](OPERATOR_TABLET_EXPERIENCE_IMPROVEMENTS_CHECKPOINT.md#slice-1--unified-tablet-top-chrome-overlay-drawer-ergonomics--property-workspace-space-recovery) |
| **Slice 2** | `@container workspace` (`>= 768px`) adaptive grids, tablet quote cards, table scroll hints & definite sticky-col cap | Completed | Approved (`62ab3371`, 0 open / 0 regressed) | [Checkpoint](OPERATOR_TABLET_EXPERIENCE_IMPROVEMENTS_CHECKPOINT.md#slice-2--container-query-adaptive-grids-container-workspace--tablet-data-table-ergonomics) |
| **Slice 3** | Tablet sticky inspection walkthrough bar, tablet `StickyActionBar` (`visualViewport`), tap-toggle `DisclosureHelp` & touch chips | Completed | Approved (`ff178a4e`, 0 open / 0 regressed) | [Checkpoint](OPERATOR_TABLET_EXPERIENCE_IMPROVEMENTS_CHECKPOINT.md#slice-3--tablet-field-inspection-walkthrough-tablet-sticky-form-actions--touch-controls) |
| **Slice 4** | Tablet Home landscape/portrait split, balanced filter grids, Admin/Central polish & final verification | Completed | Approved (`493ca09e`, 0 open / 0 regressed) | [Checkpoint](OPERATOR_TABLET_EXPERIENCE_IMPROVEMENTS_CHECKPOINT.md#slice-4--tablet-home-landscapeportrait-split-balanced-filter-grids-admincentral-tablet-polish--final-acceptance) |
