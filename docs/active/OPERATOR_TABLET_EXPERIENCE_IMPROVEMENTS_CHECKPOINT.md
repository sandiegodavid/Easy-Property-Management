# Operator Tablet Experience Improvements (`UI-TABLET-001`) Checkpoint

- **Owning design:** [OPERATOR_TABLET_EXPERIENCE_IMPROVEMENTS_DESIGN.md](OPERATOR_TABLET_EXPERIENCE_IMPROVEMENTS_DESIGN.md)
- **Branch:** `tablet_ui_improve`
- **Backend / Schema / Audit impact:** None (`app.workspace_audit` unaffected — strictly frontend layout, UI primitives, and test/doc updates).

---

## Phase 0 — Design Review

- **Draft commit:** `106255af`
- **Revised commit:** `4b43c347` (addressed all 10 findings: 4 P0, 4 P1, 2 P2)
- **Approval commit:** `06e18f56` (`Review` subagent verdict: **APPROVED — 0 open, 0 regressed**)
- **Review record:** [UI-TABLET-001_DESIGN_REVIEW_COMMENTS.txt](../pending_code_review_comments/UI-TABLET-001_DESIGN_REVIEW_COMMENTS.txt) · [UI-TABLET-001_DESIGN_REVIEW_RESPONSE.txt](../pending_code_review_comments/UI-TABLET-001_DESIGN_REVIEW_RESPONSE.txt)

---

## Slice 1 — Unified Tablet Top Chrome, Overlay Drawer Ergonomics & Property Workspace Space Recovery

- **Status:** Completed — Approved (`6ca24623`, 0 open / 0 regressed)
- **Initial commit:** `de023ac4` · **Approved commit:** `6ca24623`
- **Review record:** [UI-TABLET-001_SLICE1_de023ac4_REVIEW_COMMENTS.txt](../pending_code_review_comments/UI-TABLET-001_SLICE1_de023ac4_REVIEW_COMMENTS.txt) · [UI-TABLET-001_SLICE1_de023ac4_REVIEW_RESPONSE.txt](../pending_code_review_comments/UI-TABLET-001_SLICE1_de023ac4_REVIEW_RESPONSE.txt)
- **Changed files:**
  - `application/packages/ui/src/tokens.css` (`--tablet-topbar-height: 3.5rem`)
  - `application/apps/web/src/app/mobile-navigation.tsx` (`TabletTopBar`, `TabletRail` inner dialog ARIA, widened `inert` + body scroll lock, guarded swipe-left-to-close with deferred pointer capture & `pointercancel`/`lostpointercapture` cleanup)
  - `application/apps/web/src/app/shell.tsx` (mount `TabletTopBar` on tablet, desktop-only `<header className="workspace-toolbar">`)
  - `application/apps/web/src/style.css` (`.shell--tablet` 2-row grid geometry, `.tablet-top-bar`, `@media (hover: hover)` tooltip gate, safe-area insets, compact tablet `.hosted-session-banner`, Property Workspace tablet spacing + `min-height: 680px` & hosted-banner release guard + `overscroll-behavior: contain`)
  - `application/apps/web/tests/responsive-mobile-tablet.spec.ts` (`UI-TABLET-001 Slice 1` verification)
- **Validation:**
  - `npm run format:check`, `npm run lint` (`--max-warnings 0`), `npm run typecheck` (292 files), `npm run package:web`
  - Focused Playwright suites: `responsive-mobile-tablet.spec.ts`, `shell.spec.ts`, `context-reads.spec.ts`, `home-workflows.spec.ts`, `home-drilldowns.spec.ts`, `home-collections.spec.ts`, `home-layout.spec.ts`

---

## Slice 2 — Container-Query Adaptive Grids (`@container workspace`) & Tablet Data Table Ergonomics

- **Status:** Completed — Approved (`62ab3371`, 0 open / 0 regressed)
- **Initial commit:** `23645ddd` · **Approved commit:** `62ab3371`
- **Review record:** [UI-TABLET-001_SLICE2_23645ddd_REVIEW_COMMENTS.txt](../pending_code_review_comments/UI-TABLET-001_SLICE2_23645ddd_REVIEW_COMMENTS.txt) · [UI-TABLET-001_SLICE2_23645ddd_REVIEW_RESPONSE.txt](../pending_code_review_comments/UI-TABLET-001_SLICE2_23645ddd_REVIEW_RESPONSE.txt)
- **Changed files:**
  - `application/apps/web/src/style.css` (`#workspace-content { container: workspace / inline-size; }` scoped strictly to `@media (min-width: 768px)`, `@container workspace` adaptive rules for `.issue-detail-grid`, `.provider-detail-sections`, `.maintenance-create-grid`, `.tidy-form-grid--two-col`, `.property-address-city-row`, `.property-overview-suite-status`, and complete `@media screen and (min-width: 768px) { @container workspace (inline-size < 52rem) }` stacked `.maintenance-quote-scroll` card rules)
  - `application/packages/ui/src/responsive-table.tsx` (computed `display === "block"` stacked layout detection in `updateEdges` for container-driven ARIA role sync & scroll-hint gating)
  - `application/packages/ui/src/components.css` (`.ui-table-scroll-hint` visible on `@media screen and (max-width: 1199px)`, definite tablet sticky-column cap `min(13rem, 27vw)` / `min(13rem, 31cqi)` across `.ui-table-scroll[data-sticky-col="true"]`, coarse-pointer `.ui-summary` padding/spacing)
  - `application/apps/web/src/workflows/rent-print.tsx` (added `scrollHint` to `Statement periods` `ResponsiveTable`)
  - `application/apps/web/component-tests/responsive-primitives-fixture.tsx` & `responsive-primitives.spec.ts` (tablet scroll hint & `<= 34%` sticky-col cap tests)
  - `application/apps/web/tests/responsive-mobile-tablet.spec.ts` (`UI-TABLET-001 Slice 2` test covering mobile non-stacking `#workspace-content`, `@container workspace` rail-toggle grid/quote adaptation, print restore, and `By property` sticky-column cap)
- **Validation:**
  - `npm run format:check`, `npm run lint` (`--max-warnings 0`), `npm run typecheck` (292 files), `npm run package:web`
  - `npm run test:components -- apps/web/component-tests/responsive-primitives.spec.ts` (10/10 passed)
  - `npm run test:web -- apps/web/tests/responsive-mobile-tablet.spec.ts apps/web/tests/work.spec.ts` (92/92 passed)

---

## Slice 3 — Tablet Field Inspection Walkthrough, Tablet Sticky Form Actions & Touch Controls

- **Status:** Completed — Approved (`ff178a4e`, 0 open / 0 regressed)
- **Initial commit:** `cd56d744` · **Approved commit:** `ff178a4e`
- **Review record:** [UI-TABLET-001_SLICE3_cd56d744_REVIEW_COMMENTS.txt](../pending_code_review_comments/UI-TABLET-001_SLICE3_cd56d744_REVIEW_COMMENTS.txt) · [UI-TABLET-001_SLICE3_cd56d744_REVIEW_RESPONSE.txt](../pending_code_review_comments/UI-TABLET-001_SLICE3_cd56d744_REVIEW_RESPONSE.txt)
- **Changed files:**
  - `application/apps/web/src/workflows/inspections.tsx` (`InspectionWalkthroughBar` extended to `isCompact = isMobile || isTablet`, `topBarHeight = isMobile ? (... ?? 52) : 0`, SC 2.4.11 budget & `visualViewport` shrink degradation, clean `--inspection-walkthrough-bar-height` teardown)
  - `application/packages/ui/src/sticky-action-bar.tsx` (tablet `scope="page"` sticky support, `window.visualViewport` keyboard-shrink detection, `stickySupported = isMobile || (isTablet && scope === "page")` height-var gating)
  - `application/packages/ui/src/components.css` (tablet `scope="page"` invariant padding/border & sticky rules)
  - `application/apps/web/src/shared/home-disclosure-help.tsx` (explicit `open` + `dismissed` + `focused`/`hovered` state machine with `aria-expanded`, outside `pointerdown`, `Escape`, and dynamic viewport-clamping tooltip alignment preventing both left- and right-edge clipping)
  - `application/apps/web/src/style.css` (tablet `--scroll-pad-top`/`--scroll-pad-bottom` syncing, `20.5rem` `.inspection-observation-grid`, tablet walkthrough bar sticky/static rules, tablet `--sticky-bar-pad-x`, `@media (hover: hover)` `DisclosureHelp` hover gate, coarse-pointer `>= 44×44px` `DisclosureHelp` button & chip comfort sizing)
  - `application/apps/web/component-tests/responsive-primitives.spec.ts` (tablet `StickyActionBar` `scope="page"` vs `scope="inline"` + short/disabled/desktop degradation)
  - `application/apps/web/tests/responsive-mobile-tablet.spec.ts` (`assertFocusNotObscured` `.inspection-walkthrough-bar` selector + `UI-TABLET-001 Slice 3` end-to-end verification)
- **Validation:**
  - `npm run format:check`, `npm run lint` (`--max-warnings 0`), `npm run typecheck` (292 files), `npm run package:web`
  - `npm run test:components -- apps/web/component-tests/responsive-primitives.spec.ts` (11/11 passed)
  - `npm run test:web -- apps/web/tests/responsive-mobile-tablet.spec.ts` (14/14 passed)
  - `npm run test:web -- apps/web/tests/leasing-inspections.spec.ts` (54/54 passed)
  - `npm run test:web -- apps/web/tests/portfolio-status.spec.ts` (46/46 passed)

---

## Slice 4 — Tablet Home Landscape/Portrait Split, Balanced Filter Grids, Admin/Central Tablet Polish & Final Acceptance

- **Status:** Completed — Approved (`493ca09e`, 0 open / 0 regressed)
- **Approved commit:** `493ca09e` (approved on first pass, 0 open / 0 regressed)
- **Changed files:**
  - `application/apps/web/src/shared/home.tsx` (render `<ScrollStrip className="home-jump-strip">` on `isMobile || isTablet`, hidden via `@container workspace (inline-size >= 50rem)`)
  - `application/apps/web/src/style.css` (orientation/container-aware tablet Home: asymmetric 2-col split + restored flex `.home-side` + capped scrollable `.home-work` at `@container workspace (inline-size >= 50rem)`, balanced 2-col `.home-filter-fields` at `< 50rem`, balanced tablet CSS Grid for `.read-filters:not(.money-period-filter)`, `.lease-directory-filters`, and `.home-collection-filters` excluding checkboxes/radios and spanning alert/status lines)
  - `application/apps/web/admin/index.html`, `application/apps/web/src/admin/style.css`, `application/apps/web/src/central/style.css` (`viewport-fit=cover`, safe-area body padding, `.table-wrap { overscroll-behavior: contain; }`, tablet spacing polish)
  - `application/apps/web/tests/home-layout.spec.ts` (updated tablet portrait/landscape `.home-jump-strip` assertions)
  - `application/apps/web/tests/responsive-mobile-tablet.spec.ts` (`UI-TABLET-001 Slice 4` full tablet device matrix `768×1024`, `820×1180`, `1024×768`, `1180×820` in Light & Dark themes, rotation continuity, and balanced filter grids)
  - `docs/ui/operator-experience.md`, `docs/ui/frontend-architecture.md`, `manual/daily-operation.md`, `manual/leases-and-inspections.md`, `docs/active/README.md`, `docs/active/OPERATOR_TABLET_EXPERIENCE_IMPROVEMENTS_DESIGN.md`
- **Validation:**
  - `npm run format:check`, `npm run lint` (`--max-warnings 0`), `npm run typecheck` (292 files), `npm run build:admin`, `npm run build:central`, `npm run package:web`
  - `npm run test:components -- apps/web/component-tests/responsive-primitives.spec.ts apps/web/component-tests/admin-identity.spec.ts apps/web/component-tests/admin-lite.spec.ts apps/web/component-tests/central-identity.spec.ts` (41/41 passed)
  - `npm run test:web -- apps/web/tests/responsive-mobile-tablet.spec.ts` (15/15 passed)
  - `npm run test:web -- apps/web/tests/home-layout.spec.ts apps/web/tests/home-collections.spec.ts apps/web/tests/home-workflows.spec.ts apps/web/tests/home-drilldowns.spec.ts` (35/35 passed)
  - `npm run test:web -- apps/web/tests/shell.spec.ts apps/web/tests/context-reads.spec.ts` (40/40 passed)
  - `npm run test:web -- apps/web/tests/money.spec.ts` (92/92 passed)
