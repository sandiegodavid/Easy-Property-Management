# Operator Tablet Experience Improvements (`UI-TABLET-001`)

- **Status:** Draft — Pending Review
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
   - When `TabletRail` opens as an overlay drawer (`768–1023px`, `data-overlay="true"][data-expanded="true"]`), background `.workspace-body` and top chrome are not marked `inert` (unlike `BottomSheet`), allowing screen readers (e.g., iPad VoiceOver) to traverse behind the drawer, and the drawer lacks a native horizontal swipe-left-to-close gesture.
   - Collapsed rail label tooltips (`style.css:1899-1919`) activate on `:hover` without `@media (hover: hover)`, causing sticky lingering tooltips after tapping a nav icon on touch tablets.
   - `.tablet-rail` and `.workspace-body` omit `env(safe-area-inset-left/right/bottom)` padding on `768–1199px`, letting controls sit flush against iPad curved corners and home indicators in landscape.
3. **Cramped Property Workspace fixed-scroll chrome on tablet (`style.css:364-403`):**
   - `@media (min-width: 768px) and (min-height: 521px)` locks `#main-content:has(.property-workspace)` to `height: 100dvh; overflow: hidden;` so `.property-workspace-content` scrolls internally. On a `1024×768` tablet, `177px` top chrome + `44px` back link + `~145px` `.property-workspace-header` = `~366px` of fixed chrome, leaving only `~402px` (and even less when hosted banners stack or under 200% zoom) for `.property-workspace-content`, which also lacks `overscroll-behavior: contain`.
4. **Viewport-width CSS misses narrow content widths when the tablet rail expands or in portrait (`style.css:2865, 6064, 6417, 6714, 6775, 6804, 7135`):**
   - Inside `.shell--tablet`, `.workspace-body` is only `~652px` wide at `768×1024` portrait (`768 - 64 - 52`) and `~752px` wide at `1024×768` landscape with the docked `220px` rail expanded (`1024 - 220 - 52`).
   - Six hard-coded multi-column grids only collapse at `@media (max-width: 767px)`: `.issue-detail-grid`, `.provider-detail-sections`, `.maintenance-create-grid`, `.tidy-form-grid--two-col`, `.property-address-city-row`, and `.property-overview-suite-status`. At `652px` content width, 2-column detail sections squeeze to `~314px` each.
   - `.maintenance-quote-table` (`min-width: 58rem` = `928px`) overflows BOTH `768×1024` (`652px`) and `1024×768` with expanded docked rail (`752px`), yet only stacks into cards at `@media screen and (max-width: 767px)`.
5. **Tablet data tables lack horizontal scroll cues & sticky-column caps (`components.css:495-525`, `responsive-table.tsx`):**
   - `.ui-table-scroll-hint` (`Swipe horizontally to view all columns`) is `display: none` at `>= 768px`, even when `By property` operating report (`money-reporting.tsx`) or `Statement periods` (`rent-print.tsx`) overflow horizontally on tablets.
   - Sticky first-column width capping (`max-width: min(11rem, 42vw)`) applies only at `max-width: 767px`; on `768px` portrait tablets, long property names can claim over half the horizontal scroll window.
   - `DisclosureRow` (`.ui-summary`) only receives spacious touch padding (`0.875rem 1rem`) and status pill polish at `@media (max-width: 767px)`, not on coarse-pointer tablets.
6. **Field Inspection Walkthrough bar ignores tablets (`inspections.tsx:690-740`, `style.css:3910-3969`):**
   - iPads are a primary field-walkthrough device, yet `InspectionWalkthroughBar` gates sticky positioning strictly on `isMobile` (`< 768px`). On `768–1199px`, the progress bar and room jump pills scroll away immediately.
   - `.inspection-observation-grid` uses `minmax(min(100%, 23rem), 1fr)` (`368px`). At `1024×768` with the docked rail expanded (`752px` content width minus scrollbar), `2 × 368 + 16 = 752px` drops to a single stretched column instead of maintaining balanced 2-column walkthrough cards.
7. **Full-page form actions & coarse-pointer interactive controls on tablet (`sticky-action-bar.tsx`, `components.css:435-465`, `home-disclosure-help.tsx`, `style.css:6297-6319, 7278`):**
   - `StickyActionBar` (`scope="page"`) only activates sticky behavior on `< 768px`. On portrait tablets (`768×1024`, `820×1180`), primary Save/Cancel controls sit at the bottom of long Create/Edit forms without sticky ergonomics.
   - `DisclosureHelp` (`home-disclosure-help.tsx:13-29`) uses `onClick={() => setDismissed(false)}` and `:hover`/`:focus-within`, so tapping the `ⓘ` icon on a touch tablet cannot toggle the tooltip closed, and the icon button has `padding: 0.25rem 0.5rem` (below `44×44px` on coarse pointers when overridden).
   - `.task-filter-chip` (`style.css:7278`) and `.observation-condition-chip` (`style.css:3956`) omit explicit coarse-pointer `min-height: var(--tap-min)` guarantees when rendered inside dense toolbars.
8. **Tablet Home layout pushes Money & Inventory below the fold in landscape & wraps filters unevenly in portrait (`style.css:1035-1056`, `home.tsx:195-210`):**
   - At `1024×768` / `1180×820` landscape, `.home-work` spans `grid-column: 1 / -1` with unbounded height, pushing `Money snapshot`, `Calendar`, `Information review`, and `Inventory` far below the fold whenever `Needs action` has 10+ items.
   - At `768×1024` portrait, `.home-filter-fields` wraps 5 flex items into uneven ragged rows, and the `<ScrollStrip>` Home quick-jump strip (`home.tsx:200`) is hidden (`isMobile` only), forcing long vertical scrolling to reach Money or Inventory.
9. **Uneven directory & collection filter bars on tablet (`style.css:2340-2475, 4830-4845, 7045-7070`):**
   - On `768–1199px`, `FilterBarSheet` renders inline (appropriate for tablet), but `.read-filters`, `.lease-directory-filters`, `.tenant-directory-filters`, `.provider-directory-filters`, `.maintenance-directory-filters`, and `.home-collection-filters` mix flex-wrap and unequal intrinsic input widths, producing uneven rows and orphaned Clear/Refresh buttons.
10. **Admin & Central portals omit tablet safe-area insets and table-scroll ergonomics (`admin/index.html:5`, `admin/style.css`, `central/style.css`):**
    - `admin/index.html` lacks `viewport-fit=cover`; `admin/style.css` lacks `env(safe-area-inset-*)` body padding and `overscroll-behavior: contain` / scroll cue hygiene on `.table-wrap`.

---

## 2. Architecture & Design Principles

- **Container-driven responsiveness (`@container workspace`):** Per modern web best practices (`size-aware-styling`, `form-factor-adaptation`, `responsive-table`), make `#workspace-content` a named inline-size container (`container: workspace / inline-size;`) so detail grids, form grids, quote cards, and tablet Home layouts adapt smoothly to **actual available content width** — whether the user rotates `768×1024 ↔ 1024×768`, toggles the docked `220px` rail, or uses iPad Split View. Always provide a safe fallback for browsers without `@container` support (`@supports not (container-type: inline-size)`).
- **Single-brand & selector stability:** Keep exactly **one** visible `img.workspace-brand` at every viewport (`320px`–`1440px`), preserve `aside.tablet-rail` (`data-expanded`, `data-overlay`, `epm.tablet.rail.expanded` reload persistence), keep desktop (`>= 1200px`) and mobile (`< 768px`) contracts intact, and preserve all existing ARIA roles and test hooks (`shell.spec.ts`, `context-reads.spec.ts`, `home-layout.spec.ts`, `responsive-mobile-tablet.spec.ts`).
- **Touch + keyboard hybrid ergonomics:** Tablets frequently combine touch (`pointer: coarse`, `hover: none`) with hardware keyboards/trackpads (`hover: hover`, `:focus-visible`, `Ctrl/⌘+K`, `Escape`). Gate hover-only tooltips behind `@media (hover: hover)` while keeping `:focus-visible` and tap-toggle interactions universally reachable, enforce `>= 44×44px` hit areas on `@media (pointer: coarse)` (SC 2.5.8), and enforce SC 2.4.11 (`scroll-padding-top` / `scroll-padding-bottom`, `<= 25%` combined sticky chrome budget) across all sticky tablet bars.
- **Zero backend / schema churn & zero extra API calls:** All improvements operate strictly on already-fetched data and frontend CSS/TSX.
- **Explicit non-goals:**
  - No changes to canonical breakpoints (`< 768px` mobile, `768–1199px` tablet, `>= 1200px` desktop; `1024–1199px` docked tablet rail).
  - No new third-party dependencies, polyfills, or backend/OpenAPI changes.
  - No replacement of `window.confirm()` flows relied upon by existing browser tests.

---

## 3. Cohesive Implementation Slices

### Slice 1 — Unified Tablet Top Chrome, Overlay Drawer Ergonomics & Property Workspace Space Recovery

- **Status:** Planned
- **Target files:**
  - `application/apps/web/src/app/shell.tsx`
  - `application/apps/web/src/app/mobile-navigation.tsx`
  - `application/apps/web/src/style.css`
  - `application/apps/web/tests/responsive-mobile-tablet.spec.ts`
- **Deliverables:**
  1. **Unified `.tablet-top-bar` (`shell.tsx`, `mobile-navigation.tsx`, `style.css`):**
     - Hide `#main-content:has(.shell--tablet) > .ui-brand` on `768–1199px` and render a single unified `<header className="tablet-top-bar" aria-label="Workspace bar">` spanning `grid-column: 1 / -1; grid-row: 1;` inside `.shell--tablet` (`min-height: calc(var(--tablet-topbar-height) + var(--safe-top))`, `--tablet-topbar-height: 3.5rem` / `56px`).
     - Place `<h1 className="tablet-top-bar-brand"><Link to="/home" aria-label="Stedana home"><StedanaBrand variant="operator" /></Link></h1>` on the left (`max-height: 28px`) and the `.workspace-toolbar` actions on the right (`Search (Ctrl/⌘ K)` with `#search-entry`, `Tasks`, `Unfinished forms` with count badge, and `<HomeReturn />`) with `flex-wrap: wrap` so `200%` font-size zoom never overlaps brand and toolbar links.
     - Enforce `min-height: var(--tap-min)` (`44px`) on `.tablet-top-bar a` / `.workspace-toolbar a` on `768–1199px` / `(pointer: coarse)`.
     - Set `--workspace-header-height: calc(var(--tablet-topbar-height) + var(--safe-top))` on `@media (min-width: 768px) and (max-width: 1199px)` so `aside.tablet-rail` and `.shell--tablet` heights compute cleanly with zero vertical overflow.
  2. **Upgraded `TabletRail` overlay & touch ergonomics (`mobile-navigation.tsx`, `shell.tsx`, `style.css`):**
     - When `isOverlayOpen` (`768–1023px`, expanded), apply `inert` to sibling `.tablet-top-bar` and `.workspace-body` (via `useLayoutEffect` with clean teardown on collapse/docking/unmount) and set `role="dialog" aria-modal="true"` on `aside.tablet-rail` only while `isOverlayOpen` is true (reverting to implicit `<aside>` landmark when collapsed or docked).
     - Add a guarded touch horizontal swipe-left-to-close gesture (`touch-action: pan-y`, `dx <= -56px` dismiss threshold, vertical-scroll dominance guard `|dy| > |dx|`, interactive-click pass-through when `|dx| < 12px`, and `pointercancel` / `lostpointercapture` / close / dock inline-`transform` cleanup) on the open overlay drawer.
     - Gate collapsed rail `:hover` tooltips behind `@media (hover: hover)` while retaining `:focus-visible` tooltips universally so touch-only tablets never display stuck tooltips after tapping an icon.
     - Add `env(safe-area-inset-left/right/bottom)` padding to `.tablet-rail` and `.workspace-body` on `768–1199px`.
     - Compact `.hosted-session-banner` spacing on `768–1199px` into a clean slim flex row without hiding required status/buttons.
  3. **Property Workspace tablet space recovery (`style.css`):**
     - Tighten `.property-workspace-header` margins/spacing on `768–1199px` and add `overscroll-behavior: contain` to `.property-workspace-content`.
     - Guard the fixed `100dvh` inner-scroll lock on `768–1199px` to `@media (min-width: 768px) and (min-height: 680px)` (keeping desktop `>= 1200px` at `min-height: 521px` so `context-reads.spec.ts:542` at `1280×720` is untouched) and release inner-scroll lock when hosted banners (`.hosted-maintenance-banner`, `.workspace-degraded-banner`) stack above `.property-workspace`, preventing tiny cramped scroll boxes on landscape tablets or under 200% zoom.
- **Acceptance Criteria:**
  - At `768×1024` and `1024×768`, top chrome height drops from ~`177px` to `<= 68px` (single visible `img.workspace-brand`, `Search`, `Tasks`, `Unfinished forms`, and `← Back to Home` all `>= 44px` tall on coarse pointers, zero overlap at `200%` zoom).
  - Opening the overlay rail at `768×1024` sets `role="dialog" aria-modal="true"` on `aside.tablet-rail`, marks `.workspace-body` and `.tablet-top-bar` `inert`, supports swipe-left dismissal and `pointercancel` snap-back, restores focus cleanly on Escape/scrim/swipe, and leaves `shell.spec.ts` tablet rail assertions passing 100%.
  - Collapsed rail icons on touch-emulated tablets (`hover: none`) do not leave lingering hover tooltips; keyboard `:focus-visible` still reveals tooltips.
  - Property Workspace at `768×1024` and `1024×768` passes WCAG 2.2 AA (`axe-core`) with `0px` horizontal overflow and >= 110px more visible content height.

---

### Slice 2 — Container-Query Adaptive Grids (`@container workspace`) & Tablet Data Table Ergonomics

- **Status:** Planned
- **Target files:**
  - `application/packages/ui/src/components.css`
  - `application/packages/ui/src/responsive-table.tsx`
  - `application/apps/web/src/style.css`
  - `application/apps/web/component-tests/responsive-primitives-fixture.tsx`
  - `application/apps/web/component-tests/responsive-primitives.spec.ts`
  - `application/apps/web/tests/responsive-mobile-tablet.spec.ts`
- **Deliverables:**
  1. **Named workspace container (`style.css`):**
     - Declare `container: workspace / inline-size;` on `#workspace-content` (and `container-type: inline-size;` fallback check) so components adapt to the exact available content column width across portrait (`~652px`), docked-expanded landscape (`~752px`), and collapsed-rail landscape (`~908px`).
     - Adapt hard-coded multi-column grids cleanly via `@container workspace (inline-size < 48rem)` (`768px`, covering both `768×1024` portrait and `1024×768` with docked rail expanded, while staying 2-column at `1024×768` collapsed rail `908px` and desktop!):
       - `.issue-detail-grid` → `1fr` when container `< 48rem`
       - `.provider-detail-sections` → `1fr` when container `< 48rem`
       - `.maintenance-create-grid` → `1fr` when container `< 44rem` (`704px`, stacks in portrait, stays 2-col in landscape)
       - `.tidy-form-grid--two-col` → `1fr` when container `< 42rem` (`672px`)
       - `.property-address-city-row` → `minmax(0, 1fr) minmax(0, 1fr)` (City spanning full row or balanced 2-col) when container `< 44rem`
       - `.property-overview-suite-status` → `1fr` when container `< 44rem`
  2. **Container-aware Maintenance Quote comparison cards (`style.css`, `components.css`, `responsive-table.tsx`):**
     - Switch `.maintenance-quote-scroll[data-stack-mobile="true"]` (`min-width: 58rem`) from wide horizontal table to stacked comparison cards whenever `@container workspace (inline-size < 52rem)` (`832px`, screen media only — keeping `@media print` native tables untouched and ARIA roles synced via `syncStackedTableRoles`!), eliminating awkward `175–275px` horizontal scroll on `768×1024` and docked-expanded `1024×768` tablets.
  3. **Tablet `ResponsiveTable` scroll hints, sticky-column cap & `DisclosureRow` touch comfort (`components.css`):**
     - Show `.ui-table-scroll-hint` on overflowing non-stacked matrix tables (`data-scrollable="true"`) across `@media screen and (max-width: 1199px)` (not just `< 768px`).
     - Add a tablet sticky first-column cap at `@media screen and (min-width: 768px) and (max-width: 1199px)` (`max-width: min(15rem, 34%); white-space: normal; overflow-wrap: anywhere;`) on `.ui-table-scroll[data-sticky-col="true"]:not([data-stack-mobile="true"]) :is(th, td):first-child`.
     - Add `@media (pointer: coarse)` padding/spacing polish (`padding: 0.75rem 1rem; gap: 0.75rem; min-height: var(--tap-min)`) on `.ui-summary` so `DisclosureRow` items feel spacious on touch tablets without changing desktop mouse density.
- **Acceptance Criteria:**
  - At `768×1024` portrait (`~652px` content width) AND `1024×768` landscape with docked rail expanded (`~752px` content width), `.issue-detail-grid` and `.provider-detail-sections` stack to 1 clean column, while collapsing the rail at `1024×768` (`~908px` content width) smoothly expands them back to 2 columns via `@container workspace`.
  - Maintenance quote comparison renders zero-overflow stacked cards with preserved ARIA `table`/`row`/`cell` roles at `768×1024` and prints as a native table under `@media print`.
  - `By property` operating report (`money-reporting.tsx`) caps its sticky Property column to `<= 34%` of container width and displays the horizontal scroll hint when overflowing at `768×1024` and `1024×768`.

---

### Slice 3 — Tablet Field Inspection Walkthrough, Tablet Sticky Form Actions & Touch Controls

- **Status:** Planned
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
       - On tablet (`768–1199px`), stick at `top: 0` (since `.tablet-top-bar` scrolls cleanly out of view), measuring `barHeight <= viewportHeight * 0.25` (combined with any sticky top bar height = `0` on tablet) and automatically degrading to `position: static` on short viewports (`<= 520px`), virtual-keyboard shrink (`visualViewport.height < innerHeight - 100`), or active inline observation edit.
       - Publish `--inspection-walkthrough-bar-height` into tablet `--scroll-pad-top: calc(var(--inspection-walkthrough-bar-height, 0px) + 0.75rem)` and clean up on unmount / static / desktop resize (`>= 1200px`).
     - Adjust `.inspection-observation-grid` to `repeat(auto-fit, minmax(min(100%, 20.5rem), 1fr))` so landscape tablets (`1024×768`, `1180×820`) render clean 2-column observation cards even when the docked `220px` rail is expanded (`~752px` content width).
  2. **Tablet `scope="page"` `StickyActionBar` (`sticky-action-bar.tsx`, `components.css`, `style.css`):**
     - Enable sticky positioning for `StickyActionBar` (`scope="page"` only — leaving `scope="inline"` DisclosureRow forms in flow) on tablet (`768–1199px`) when `min-height: 521px`, not `disabled`, and `barHeight <= viewportHeight * 0.25`.
     - Sync `--active-sticky-bar-height` into tablet `--scroll-pad-bottom: calc(var(--active-sticky-bar-height, 0px) + 0.75rem)` so keyboard-focused form controls never hide behind the sticky bar (SC 2.4.11), and release cleanly on unmount / static / desktop resize (`>= 1200px`).
  3. **Touch-ready `DisclosureHelp` & chip target sizing (`home-disclosure-help.tsx`, `style.css`):**
     - Upgrade `DisclosureHelp` so clicking/tapping the `ⓘ` button toggles an explicit `open` state (`aria-expanded`), supports `Escape` and outside `pointerdown` dismissal, gates hover preview behind `@media (hover: hover)`, aligns the tooltip cleanly within the container without clipping, and enforces `>= 44×44px` hit target sizing on `@media (pointer: coarse)`.
     - Ensure `.task-filter-chip` and `.observation-condition-chip` enforce `min-height: var(--tap-min)` on `@media (pointer: coarse)`.
- **Acceptance Criteria:**
  - On a draft inspection at `768×1024` and `1024×768`, `InspectionWalkthroughBar` sticks within the `<= 25%` SC 2.4.11 budget, keeps focused `#observation-*` cards unobscured below it, degrades to static during inline Edit / `max-height: 520px`, and renders 2 observation columns at `1024×768` even with the docked rail expanded.
  - On a full-page create/edit form (e.g., `/tasks?workflow=task.create`) at `768×1024`, `<StickyActionBar scope="page">` sticks cleanly at the bottom, publishes `--active-sticky-bar-height`, degrades cleanly when tall/short/disabled, and passes SC 2.4.11 Tab focus traversal + 200% zoom checks.
  - `DisclosureHelp` toggles open and closed cleanly on repeated taps at `768×1024` (`hasTouch: true`), closes on outside tap and `Escape`, and meets `>= 44×44px` coarse-pointer sizing.

---

### Slice 4 — Tablet Home Landscape/Portrait Split, Balanced Filter Grids, Admin/Central Tablet Polish & Final Acceptance

- **Status:** Planned
- **Target files:**
  - `application/apps/web/src/shared/home.tsx`
  - `application/apps/web/src/style.css`
  - `application/apps/web/admin/index.html`
  - `application/apps/web/src/admin/style.css`
  - `application/apps/web/src/central/style.css`
  - `application/apps/web/tests/responsive-mobile-tablet.spec.ts`
  - `docs/ui/operator-experience.md`
  - `docs/ui/frontend-architecture.md`
  - `manual/daily-operation.md`
  - `manual/leases-and-inspections.md`
  - `docs/active/OPERATOR_TABLET_EXPERIENCE_IMPROVEMENTS_CHECKPOINT.md` (new)
  - `docs/active/README.md`
- **Deliverables:**
  1. **Orientation- & container-aware Tablet Home (`home.tsx`, `style.css`):**
     - When `@container workspace (inline-size >= 50rem)` on tablet (`768–1199px`, e.g., `1024×768` with collapsed rail or `1180×820` / `1194×834` iPad Pro even with docked rail expanded): render `.home-grid` as a crisp asymmetric 2-column split (`minmax(0, 1.45fr) minmax(0, 1fr)`) with `.home-work` on the left (`max-height: 44rem` scrollable queue panel, matching desktop ergonomics) and `.home-side` (`Calendar`, `Information review`, `Money snapshot`, `Inventory`) visible alongside it above the fold.
     - When `@container workspace (inline-size < 50rem)` on tablet (portrait `768×1024` / `820×1180`, or `1024×768` with docked rail expanded): keep `.home-work` full width above a 2-column side grid, render `.home-filter-fields` in a clean 2-column tablet grid (Property + Horizon; From + Through; right-aligned Clear button), and display the compact `<ScrollStrip>` `.home-jump-strip` so portrait tablet operators can jump directly to `Money`, `Calendar`, `Review`, or `Inventory` in one tap.
  2. **Balanced Tablet Directory & Collection Filter Grids (`style.css`):**
     - On `768–1199px`, lay out `.read-filters`, `.lease-directory-filters`, `.tenant-directory-filters`, `.provider-directory-filters`, `.maintenance-directory-filters`, and `.home-collection-filters` with clean `grid-template-columns: repeat(auto-fit, minmax(min(100%, 13rem), 1fr))` alignment and full-width `100%` inputs/selects inside each grid track, eliminating ragged flex-wrap gaps while preserving single-`<form>` submission and `FilterBarSheet` inline mounting.
  3. **Admin & Central Portals Tablet Polish (`admin/index.html`, `admin/style.css`, `central/style.css`):**
     - Add `viewport-fit=cover` to `admin/index.html` and `env(safe-area-inset-*)` padding + `overscroll-behavior: contain` on `.table-wrap` in `admin/style.css` and `central/style.css`.
     - Improve tablet `768–1199px` `.admin-shell` padding, `.filters` alignment, and `.detail-grid` breathing room.
  4. **Tablet Device-Matrix Playwright Verification & Docs Sync:**
     - Add dedicated `UI-TABLET-001` tests in `responsive-mobile-tablet.spec.ts` covering `768×1024`, `820×1180`, `1024×768` (rail collapsed & expanded), and `1180×820` across Light & Dark themes, coarse touch (`hasTouch: true`), 200% zoom, WCAG 2.2 AA `axe-core`, SC 2.4.11 focus visibility, SC 2.5.8 touch targets, and portrait↔landscape rotation continuity.
     - Update `docs/ui/operator-experience.md`, `docs/ui/frontend-architecture.md`, `manual/daily-operation.md`, `manual/leases-and-inspections.md`, `docs/active/README.md`, and write `docs/active/OPERATOR_TABLET_EXPERIENCE_IMPROVEMENTS_CHECKPOINT.md`.
- **Acceptance Criteria:**
  - At `1024×768` (rail collapsed) and `1180×820` (rail expanded), Home displays Work Queue and side sections (`Calendar`, `Money snapshot`, etc.) side by side above the fold; at `768×1024` portrait, Home renders a clean 2-column filter grid, `<ScrollStrip>` quick-jump bar, and 2-column side cards with `0px` overflow.
  - All directory and Home collection filter bars align cleanly in balanced rows at `768×1024` and `1024×768` (`home-collections.spec.ts`, `home-layout.spec.ts`, `context-reads.spec.ts`, `shell.spec.ts`, `leasing-inspections.spec.ts`, `money.spec.ts`, and `responsive-mobile-tablet.spec.ts` pass 100%).
  - Admin & Central portal component tests (`admin-identity.spec.ts`, `admin-lite.spec.ts`, `central-identity.spec.ts`) pass cleanly at `768×1024` and `1024×768` with zero overflow.

---

## 4. Validation & Test Matrix

| Validation Area | Coverage & Assertions |
| --- | --- |
| **Happy paths** | Verified at `768×1024`, `820×1180`, `1024×768` (rail collapsed & expanded), and `1180×820` (plus desktop `1440×900` & mobile `390×844` regression checks) in Light & Dark themes: unified `.tablet-top-bar`, overlay drawer `inert` + swipe-left-to-close + `hover: hover` tooltip gate, `@container workspace` grid/quote-card adaptation on rail toggle & rotation, tablet `ResponsiveTable` scroll hints & `<= 34%` sticky-column cap, sticky tablet `InspectionWalkthroughBar` + 2-col landscape observation cards, tablet `StickyActionBar` on full-page forms, tap-toggle `DisclosureHelp`, orientation/container-aware tablet Home split, balanced tablet filter grids, and Admin/Central safe-area polish. |
| **Invalid combinations / edge states** | `max-height: 520px` short tablet landscape or virtual-keyboard shrink (`visualViewport` drop) degrades sticky walkthrough bar & `StickyActionBar` to static and clears CSS height vars; `disabled` (locked/`outcome_unknown`/conflicted) form disables sticky bar; `pointercancel` / `lostpointercapture` / rotating portrait→landscape mid-swipe resets overlay rail `transform` cleanly; hosted banner stack (`maintenance` + `capacity` + `degraded`) releases Property Workspace `100dvh` lock so content stays scrollable; `200%` root font-size zoom at `768×1024` and `1024×768` causes `0px` horizontal overflow and zero top-bar overlap; `@media print` restores native quote/data tables. |
| **WCAG 2.2 AA, SC 2.4.11 & SC 2.5.8** | `axe-core` (`wcag2a`, `wcag2aa`, `wcag21aa`, `wcag22aa`) returns `0` violations in Light & Dark themes across tablet viewports; Tab traversal on tablet forms and sticky inspection walkthrough lands unobscured (SC 2.4.11); coarse-pointer touch targets (`hasTouch: true` at `768×1024`) meet `>= 44×44px` on `.tablet-top-bar a`, `.tablet-rail`, `.ui-summary`, `DisclosureHelp`, `.task-filter-chip`, `.observation-condition-chip`, and `.page-tabs` (SC 2.5.8); overlay rail sets `inert` on background content and restores focus on dismiss. |
| **Rotation & mounted-state continuity** | Rotating `768×1024 ↔ 1024×768` and toggling the docked rail keeps `<Outlet />`, open form drafts, inspection observation edits, and filter inputs mounted with zero lost edits or stuck transforms. |
| **Idempotency / retry / rollback** | N/A — zero backend write-contract changes; existing inspection, form recovery, and navigation preference saves verified unaffected. |
| **Persistence / schema / backup & restore** | N/A — zero SQLite DDL, migration, or backup changes (`app.workspace_audit` unaffected). |
| **Query-budget / N+1 constraints** | Zero additional API requests introduced across all 4 slices. |
| **Lint, typecheck & build gates** | `npm run format:check`, `npm run lint` (`--max-warnings 0`), `npm run typecheck`, `npm run build`, `npm run build:admin`, `npm run build:central`, `npm run package:web`, plus focused component & Playwright suites (`responsive-primitives.spec.ts`, `admin-lite.spec.ts`, `admin-identity.spec.ts`, `central-identity.spec.ts`, `responsive-mobile-tablet.spec.ts`, `shell.spec.ts`, `home-layout.spec.ts`, `home-collections.spec.ts`, `context-reads.spec.ts`, `leasing-inspections.spec.ts`, `money.spec.ts`). |

---

## 5. Slice Progress & Checkpoints

| Slice | Scope | Status | Review | Checkpoint |
| --- | --- | --- | --- | --- |
| **Design** | `UI-TABLET-001` audit & 4-slice plan | Draft | Pending Review | — |
| **Slice 1** | Unified tablet top chrome, overlay drawer ergonomics, Property Workspace space recovery | Planned | Pending | — |
| **Slice 2** | `@container workspace` adaptive grids, tablet quote cards, table scroll hints & sticky-col cap | Planned | Pending | — |
| **Slice 3** | Tablet sticky inspection walkthrough bar, tablet `StickyActionBar`, tap-toggle `DisclosureHelp` & touch chips | Planned | Pending | — |
| **Slice 4** | Tablet Home landscape/portrait split, balanced filter grids, Admin/Central polish & final verification | Planned | Pending | — |
