# Operator Mobile Experience Deep Improvements (`UI-MOBILE-003`) — Checkpoint

- **Owning design:** [OPERATOR_MOBILE_EXPERIENCE_DEEP_IMPROVEMENTS_DESIGN.md](OPERATOR_MOBILE_EXPERIENCE_DEEP_IMPROVEMENTS_DESIGN.md)
- **Branch:** `mobile_ui_improve`
- **Last updated:** 2026-12-28

---

## Design Review

- **Commit:** `e1244af2`
- **Review file:** [UI-MOBILE-003_DESIGN_REVIEW_COMMENTS.txt](../pending_code_review_comments/UI-MOBILE-003_DESIGN_REVIEW_COMMENTS.txt)
- **Response file:** [UI-MOBILE-003_DESIGN_REVIEW_RESPONSE.txt](../pending_code_review_comments/UI-MOBILE-003_DESIGN_REVIEW_RESPONSE.txt)
- **Status:** Approved (12/12 findings resolved, 0 open, 0 regressed).

---

## Slice 1

- **Scope:** Sheet/Dialog ergonomics (`overscroll-behavior: contain`, shared `useSheetDragDismiss` hook with multi-touch/final-delta/`lostpointercapture` guards, `.ui-bottom-sheet-handle`), dynamic viewport units (`dvh`/`dvw`/`%`) & `touch-action: manipulation`, mobile `<dialog>` polish (`NewTenantDialog` close button `aria-label="Close new tenant dialog"`, `.managed-security-dialog` mobile actions), direct-element horizontal-only `ScrollStrip` across all tab/jump bars (`shell.tsx`, `money.tsx`, `work.tsx`, `intake.tsx`, `home.tsx`), and mobile-ready Central Sign-In (`central/index.html` `viewport-fit=cover`, `src/central/style.css`) + Demo Sign-In (`hosted-session.tsx` with high-contrast hover state).
- **Status:** Complete — Approved (`af6e4189` -> `49b92971`; 4/4 findings resolved, 0 open, 0 regressed).
- **Review:** [UI-MOBILE-003_SLICE1_af6e4189_REVIEW_COMMENTS.txt](../pending_code_review_comments/UI-MOBILE-003_SLICE1_af6e4189_REVIEW_COMMENTS.txt) · [Response](../pending_code_review_comments/UI-MOBILE-003_SLICE1_af6e4189_REVIEW_RESPONSE.txt)
- **Validation:**
  - `npm run format:check`: PASSED
  - `npm run lint` (`eslint . --max-warnings 0`): PASSED
  - `npm run typecheck`: PASSED (292 source files)
  - `npm run build:central`: PASSED
  - `npm run package:web`: PASSED
  - `npm run test:components -- responsive-primitives.spec.ts central-identity.spec.ts hosted-session.spec.ts managed-security.spec.ts`: **30 passed**
  - `npm run test:web -- leasing-inspections.spec.ts page-tabs.spec.ts responsive-mobile-tablet.spec.ts shell.spec.ts`: **54 + 2 + 8 + 15 passed**

---

## Slice 2

- **Scope:** Preserved ARIA table semantics on all stacked `<ResponsiveTable stackOnMobile>` tables via automatic `syncStackedTableRoles` (`responsive-table.tsx`, scoped to `[stackOnMobile, children]` + `MutationObserver`, zero scroll-handler traversal), `@media screen` scoping + `@media print` restoration + higher-specificity `(0, 2, 2)` `table :is(th, td)` wrapping resets in `components.css` / `style.css`, capped mobile sticky first column (`max-width: min(11rem, 42vw)`) & `scrollHint` on matrix tables (`money-reporting.tsx`), converted 6 detail/list tables across 5 files (`money-outstanding-balances.tsx`, `rent-receipt-detail.tsx`, `expense-detail.tsx` ×2, `rent-context.tsx` with conditional `ui-stacked-amount` on single-line amounts only, `inspection-summary.tsx`) to stacked mobile cards with unclipped captions and `data-label`s, and fixed `.property-overview-suite-status`, `.lease-directory-card dl`, `.money-period-filter`, `.page-as-of` left alignment, and `>= 44px` `.parent-back-link`.
- **Status:** Complete — Approved (`3c6c1031` -> `21555104`; 3/3 findings resolved, 0 open, 0 regressed).
- **Review:** [UI-MOBILE-003_SLICE2_3c6c1031_REVIEW_COMMENTS.txt](../pending_code_review_comments/UI-MOBILE-003_SLICE2_3c6c1031_REVIEW_COMMENTS.txt) · [Response](../pending_code_review_comments/UI-MOBILE-003_SLICE2_3c6c1031_REVIEW_RESPONSE.txt)
- **Validation:**
  - `npm run format:check`, `npm run lint` (`--max-warnings 0`), `npm run typecheck` (292 source files), `npm run package:web`: PASSED
  - `npm run test:components -- responsive-primitives.spec.ts`: **9 passed**
  - `npm run test:web -- responsive-mobile-tablet.spec.ts`: **9 passed**
  - `npm run test:web -- context-reads.spec.ts`: **25 passed**
  - `npm run test:web -- leasing-inspections.spec.ts`: **54 passed**
  - `npm run test:web -- money.spec.ts` (focused allocations/refunds/corrections/outstanding/deposits on `3c6c1031`): **10 passed**

---

## Slice 3

- **Scope:** Field inspection walkthrough bar (`InspectionWalkthroughBar` in `inspections.tsx`) with live completion progress + labeled `<progress>`, horizontal `<ScrollStrip>` room jump pills bound to `room` query param via `navigateRoom` + synchronized `Room` `<select>`, combined SC 2.4.11 height budget (`mobileTopBar + bar <= 25%` of `visualViewport?.height ?? window.innerHeight`) with automatic degradation to `position: static` on short viewports / virtual keyboard / active inline observation edit and guaranteed `--inspection-walkthrough-bar-height` cleanup; `InspectionObservationCard` primary accent CTAs (`.button-primary`) + quick-tap condition chips synced with `Condition` `<select>` + `>= 44px` mobile actions; `InspectionChecklist` mobile action rows with `.button-danger` on remove controls; `<search aria-label="Search workspace records">` immediate Enter submit flush (`search.tsx`); mobile `inputMode`/`type`/`enterKeyHint` precision (`deposit-fin013-panels.tsx`, `fields.tsx`, `home-collection-page.tsx`, `search.tsx`, `context-reads.tsx`, `tenant-directory.tsx`, `providers.tsx`, `expense-context.tsx`, `maintenance-context.tsx`, `concern-filters.tsx`); and `ScrollStrip` `[aria-pressed="true"]` auto-scroll support.
- **Status:** Complete — Approved (`301b6eac` -> `b8f94a12`; 2/2 findings resolved, 0 open, 0 regressed).
- **Review:** [UI-MOBILE-003_SLICE3_301b6eac_REVIEW_COMMENTS.txt](../pending_code_review_comments/UI-MOBILE-003_SLICE3_301b6eac_REVIEW_COMMENTS.txt) · [Response](../pending_code_review_comments/UI-MOBILE-003_SLICE3_301b6eac_REVIEW_RESPONSE.txt)
- **Validation:**
  - `npm run format:check`, `npm run lint` (`--max-warnings 0`), `npm run typecheck` (292 source files), `npm run package:web`: PASSED
  - `npm run test:web -- responsive-mobile-tablet.spec.ts` (all 10 tests, including `UI-MOBILE-003 Slice 3` SC 2.4.11 bounding-box focus check + `button-secondary` vs `button-primary` + keyboard precision): **10 passed**
  - `npm run test:web -- search-coverage.spec.ts`: **16 passed**
  - `npm run test:web -- leasing-inspections.spec.ts`: **54 passed** (53 + 2/2 focused `Tenant contact duplicate confirmation` verification)

---

## Slice 4

- **Scope:** Home Collection `<FilterBarSheet>` + exported/reused `useSelectedProperty` (fallback `"Property filter"`, zero raw UUIDs) + controlled `horizonDays` & render-synced `limitEntry` (preserving focus across debounced edits while keeping chip removal / Clear / Back-Forward synced) + `fromOn`/`throughOn`-preserving `onClear` + `.button-link` touch pagination (`home-property-filter.tsx`, `home-collection-page.tsx`, `home-inventory-page.tsx`); Global Search horizontal `<ScrollStrip>` match-count jump strip (`#search-group-*`, `scroll-margin-top: var(--scroll-pad-top)`) + CSS-only mobile `.search-group--empty` compaction keeping `<h3>` visible (`search.tsx`); Unfinished Forms primary `.button-link.button-primary` / `.button-primary` vs danger-outlined `.button-danger` action hierarchy (`recovery-page.tsx`); universal Tap-to-Call/Email/Maps (`ContactList` default `linkContacts = true` in `identity-detail.tsx` + `>= 44px` coarse-pointer tap height); DRY `orderedNavigationDestinations` (`destinations.ts`, `shell.tsx`) + ARIA 1.2-compliant live capability-filtered 5-slot Phone bottom-bar preview in Settings (`preferences.tsx`) with `>= 44px` mobile targets; and synced docs (`docs/ui/operator-experience.md`, `docs/ui/frontend-architecture.md`, `manual/daily-operation.md`, `manual/leases-and-inspections.md`, `manual/settings-and-ai.md`).
- **Status:** Complete — Approved (`371579d1` -> `4d425ff5`; 2/2 findings resolved, 0 open, 0 regressed).
- **Review:** [UI-MOBILE-003_SLICE4_371579d1_REVIEW_COMMENTS.txt](../pending_code_review_comments/UI-MOBILE-003_SLICE4_371579d1_REVIEW_COMMENTS.txt) · [Response](../pending_code_review_comments/UI-MOBILE-003_SLICE4_371579d1_REVIEW_RESPONSE.txt)
- **Validation:**
  - `npm run format:check`, `npm run lint` (`--max-warnings 0`), `npm run typecheck` (292 source files), `npm run build:central`, `npm run package:web`: PASSED
  - `npm run test:web -- responsive-mobile-tablet.spec.ts` (all 11 tests covering Slices 1–4 across `320×568`, `360×800`, `390×844`, `768×1024`, `1024×768`, `1440×900` in Light & Dark themes with WCAG 2.2 AA `axe-core`, SC 2.4.11, SC 2.5.8, `Page size` focus retention, and 200% zoom): **11 passed**
  - `npm run test:web -- home-collections.spec.ts recovery-page.spec.ts unfinished-forms.spec.ts shell.spec.ts`: **36 passed** (`home-collections` + `shell` 22/22 re-verified after review fixes)
  - `npm run test:web -- search-coverage.spec.ts context-reads.spec.ts`: **41 passed**
