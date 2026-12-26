# Operator Mobile & Tablet UI (`UI-MOBILE-001`) Checkpoint

- **Owning design:** [OPERATOR_MOBILE_TABLET_UI_DESIGN.md](OPERATOR_MOBILE_TABLET_UI_DESIGN.md)
- **Last updated:** 2026-12-26

## Slice Status

| Slice | Scope | Status | Review |
| --- | --- | --- | --- |
| Slice 1 | Unified breakpoint tokens, safe-area foundations & `packages/ui` primitives | Complete | Approved (`79cfab02` / `b865b767`) |
| Slice 2 | Responsive App Shell, Hosted Chrome Bridge & Mobile Search | Complete | Approved (`60930b2b` / `fbec1edb`) |
| Slice 3 | Home, Directories & Contextual Workspaces | Complete | Approved (`d425ba5d` / `d1f56a5a`) |
| Slice 4 | Money, Late Fees & Reports Adaptive Views | Complete | Approved (`805983be` / `354efbdd`) |
| Slice 5 | Leasing, Inspections, Maintenance, Tasks & Shared Field Evidence Picker | Complete | Approved (`c1bc19ce` / `8f9b0c26`) |
| Slice 6 | Automated Device-Matrix Acceptance, WCAG 2.2 AA Audit & Docs | Complete | Approved (`60c463c8` / `45ba6361`) |

## Slice 1 Summary (2026-12-25)

- Added `viewport-fit=cover` in `application/apps/web/index.html`.
- Added canonical touch-target (`--tap-min: 2.75rem`), safe-area, sticky bar, tablet rail, z-index, and `scroll-padding-*` tokens in `application/packages/ui/src/tokens.css`.
- Implemented shared responsive primitives in `application/packages/ui/src/`:
  - `form-factor.ts` (`useFormFactor`, `useMediaQuery`, `FORM_FACTOR_QUERIES`, canonical `px` breakpoints).
  - `bottom-sheet.tsx` (`BottomSheet` with focus trap, Escape/scrim dismiss, focus restoration, body scroll lock).
  - `sticky-action-bar.tsx` (`MobileFormChromeProvider`, `useMobileFormChrome`, `StickyActionBar` with `scope="page"` ref-counting, disabled/short-viewport/zoom-height static degradation).
  - `filter-bar-sheet.tsx` (`FilterBarSheet` preserving single-`<form>` mounted children for `FormData(form)` & `InstantFilter`, blocking `Done` on validation error, focus restore).
  - `responsive-table.tsx` (`ResponsiveTable` with labeled scroll region, conditional `tabindex="0"` when overflowing, sticky first column, overflow edge shadows, column-priority classes, optional mobile stacking).
  - Upgraded `disclosure.tsx` & `components.css` for mobile `< 768px` card layout and `>= 44px` tap height without changing D35 lazy mounting or dirty-panel retention.
- Consolidated fragmented `@media` widths (`48rem`, `40rem`, `639px`, `640px`, `720px`, `800px`, `1024px`, `min-height: 650px`) in `application/apps/web/src/style.css` onto canonical `px` tiers (`767px`, `768px`, `1199px`, `min-height: 521px` / `max-height: 520px`), plus `scroll-padding-*`, coarse/mobile `>= 44px` tap targets (label-based checkbox/radio hit areas), and `>= 16px` mobile inputs.
- Added Playwright component tests (`application/apps/web/component-tests/responsive-primitives.{html,tsx,spec.ts}`).

### Slice 1 Validation
- `npm run lint`: passed (0 errors, 0 warnings)
- `npm run format:check`: passed
- `npm run typecheck`: passed (287 source files)
- `npx playwright test --config playwright.components.config.ts apps/web/component-tests/responsive-primitives.spec.ts apps/web/component-tests/components.spec.ts`: **11 passed** (3.8s)
- Re-review (`79cfab02` -> `b865b767`): 8/8 findings resolved, 0 regressions.

## Slice 2 Summary (2026-12-25)

- Added `HostedSessionActionsContext` (`application/apps/web/src/app/hosted-session-actions.tsx`) provided by `ManagedSecurity` (`managed-security.tsx`) and `SessionGate` (`hosted-session.tsx`), collapsing routine `.hosted-session-banner` chrome on `< 768px` only when the operator `.shell` is mounted while preserving urgent notices and keeping confirmation/revocation ownership in `ManagedSecurity`/`SessionGate`.
- Added `MOBILE_DEFAULT_PINNED_IDS` and `selectMobileNavigationDestinations()` in `application/apps/web/src/app/destinations.ts` implementing the deterministic mobile bottom-bar ordering rule (`Home, Properties, Money, Maintenance` by default; saved top-3 visible non-Home/non-Settings order once customized).
- Implemented `MobileTopBar`, `MobileBottomBar` (+ `More` `<BottomSheet>` with overflow/hidden destinations, Settings, Unfinished forms, feedback/invite links, workspace/backup status, and hosted sign-out actions), and `TabletRail` (`64px` collapsed, `220px` overlay at `768–1023px`, `220px` docked at `1024–1199px`, persisted in `localStorage`) in `application/apps/web/src/app/mobile-navigation.tsx`.
- Refactored `application/apps/web/src/app/shell.tsx` to wrap in `MobileFormChromeProvider`, render form-factor chrome while keeping `#workspace-content` and `<Outlet />` at one stable React tree position, keep context-aware `← Back to …` single-owned inside `#workspace-content`, fix `/renters` -> `/tenants` + `/parties` in `ROUTE_DEGRADED_MODULES`, and show non-sticky local backup-attention alerts on mobile.
- Updated navigation help copy in `application/apps/web/src/app/preferences.tsx` and mobile-optimized search controls in `application/apps/web/src/shared/search.tsx`.
- Updated `application/apps/web/tests/shell.spec.ts` covering mobile bottom bar, `More` sheet feedback/invite/sign-out/backup status, saved preference reordering, and tablet overlay/docked rail persistence.

### Slice 2 Validation
- `npm run lint`, `npm run format:check`, `npm run typecheck` (289 source files), `npm run package:web`: all passed.
- `npx playwright test --config playwright.config.ts apps/web/tests/shell.spec.ts apps/web/tests/acceptance.spec.ts`: **22 passed** (22.6s).
- `npx playwright test --config playwright.components.config.ts apps/web/component-tests/managed-security.spec.ts apps/web/component-tests/hosted-session.spec.ts`: **12 passed** (5.5s).
- Re-review (`60930b2b` -> `fbec1edb`): 6/6 findings resolved, 0 regressions.

## Slice 3 Summary (2026-12-25)

- Exported `filterError()` from `application/apps/web/src/shared/dynamic-filter-form.tsx` so `<FilterBarSheet onBeforeClose={filterError}>` validates synchronously without debounce races.
- Wrapped Properties & Owners directory filters (`application/apps/web/src/shared/context-reads.tsx`), Tenant directory filters (`application/apps/web/src/workflows/tenant-directory.tsx`), and Provider directory filters (`application/apps/web/src/workflows/providers.tsx`) in `<FilterBarSheet>` preserving single-`<DynamicFilterForm>` ownership and inline desktop/tablet grid layouts.
- Wrapped the owner concern replacement comparison table in `<ResponsiveTable label="Owner concern context comparison" stackOnMobile>` with `data-label` cells in `application/apps/web/src/workflows/concern-context.tsx`.
- Upgraded Home responsive layout (`application/apps/web/src/style.css`): balanced 2-column tablet (`768px–1199px`) layout with full-width work queue and no fixed `max-height` clipping, clean single-column mobile stacking, horizontal scroll-snapping `.page-tabs` with `>= 44px` tap height, and `>= 16px` Home filter inputs on mobile.
- Updated `application/apps/web/tests/context-reads.spec.ts` (visible brand check) and added Slice 3 mobile/tablet Home & directory `<FilterBarSheet>` verification in `application/apps/web/tests/home-layout.spec.ts`.

### Slice 3 Validation
- `npm run lint`, `npm run format:check`, `npm run typecheck` (289 source files), `npm run package:web`: all passed.
- `npx playwright test --config playwright.config.ts apps/web/tests/home-layout.spec.ts`: **12 passed** (24.5s).
- `npx playwright test --config playwright.config.ts apps/web/tests/context-reads.spec.ts apps/web/tests/tenant-directory.spec.ts apps/web/tests/page-tabs.spec.ts apps/web/tests/provider-categories.spec.ts`: **36 passed** (47.1s).
- Re-review (`d425ba5d` -> `d1f56a5a`): 6/6 findings resolved, 0 regressions.

## Slice 4 Summary (2026-12-25)

- Wrapped all Money queue and reporting filter bars in `<FilterBarSheet>` with removable `<FilterChip>`s, single-`<DynamicFilterForm>` submission (`onBeforeClose={filterError}`), non-unmounting Clear resets (`.ui-filter-reset-group`), and `display: contents` desktop/tablet grid preservation:
  - Rent (`application/apps/web/src/workflows/money.tsx`)
  - Expenses (`application/apps/web/src/workflows/expense-context.tsx`)
  - Prepaid checks (`application/apps/web/src/workflows/check-context.tsx`)
  - Owner reports (`application/apps/web/src/workflows/owner-report-context.tsx`)
  - Deposits (`application/apps/web/src/workflows/deposit-context.tsx`)
  - Late fees (`application/apps/web/src/workflows/late-fees.tsx`)
  - Reports (`application/apps/web/src/workflows/money-reporting.tsx`)
- Wrapped all 8 Money/Command `<table>` surfaces in `<ResponsiveTable>` with sticky first columns or mobile stacking and distinct accessible scroll region labels:
  - `money-reporting.tsx` ("By property operating report", `stickyFirstColumn`)
  - `money-outstanding-balances.tsx` ("Rent due" / "Unpaid late fees", `stickyFirstColumn`)
  - `expense-detail.tsx` ("Recorded refunds for this expense" & "Expense correction chain", `stickyFirstColumn`)
  - `rent-receipt-detail.tsx` ("Rent allocations" / "Original rent allocations", `stickyFirstColumn`)
  - `rent-context.tsx` (`ScheduleChargeTable`, `stickyFirstColumn`)
  - `rent-print.tsx` ("Statement periods", `stickyFirstColumn`, plus `@media print` overflow/sticky reset)
  - `command.tsx` ("Settlement changes comparison", `stackOnMobile` with `data-label` cells)
- Wired `<StickyActionBar scope={embedded ? "inline" : "page"} disabled={locked || state.draft === "conflicted" || Boolean(review)}>` in `command.tsx` and `<StickyActionBar scope="page" disabled={...}>` in `CombinedReceiptForm` (`late-fees.tsx`), preserving normal document flow on inline late-fee disclosure forms.
- Added `inputMode="decimal"` to `rent-payment-lookup.tsx` (`Amount (USD)`) and `late-fees.tsx` (`ExtraFeeAllocations`).
- Polished mobile Money subtabs (`>= 44px` tap height, horizontal scroll-snap), checkbox label hit areas, cards, and pinned `.shell > .workspace-body` to `grid-column: 2` at `>= 768px` in `style.css` to eliminate 1-frame column-1 reflow during mobile-to-desktop viewport transitions.
- Updated `application/apps/web/tests/money.spec.ts` for mobile `Expense filters` sheet interaction and added dedicated Slice 4 mobile/tablet coverage.

### Slice 4 Validation
- `npm run lint`, `npm run format:check`, `npm run typecheck` (289 source files), `npm run package:web`: all passed.
- `npx playwright test --config playwright.config.ts apps/web/tests/dynamic-filters.spec.ts apps/web/tests/late-fees.spec.ts`: **16 passed**.
- `npx playwright test --config playwright.config.ts apps/web/tests/money.spec.ts`: **92 passed**.
- Re-review (`805983be` -> `354efbdd`): 6/6 findings resolved, 0 regressions.

## Slice 5 Summary (2026-12-26)

- Extracted shared `<EvidenceFilePicker>` (`application/apps/web/src/shared/evidence-file-picker.tsx`) exposing file selection alongside rear-camera capture (`accept="image/*" capture="environment"`) and optional draft-recovery hint (`CAMERA_DRAFT_HINT`), wired across:
  - `application/apps/web/src/workflows/inspection-evidence.tsx` (`InlineInspectionEvidence`)
  - `application/apps/web/src/workflows/command.tsx` (`file.upload` covering Maintenance, Expenses, Receipts, Concerns, Leasing; `inspection.evidence.attach`; and `intake.source.import`)
- Implemented OPS-001 ephemeral camera-photo recovery rules (D4.4) in `application/apps/web/src/workflows/command.tsx`:
  - On resumable drafts (`recovered && state.command !== "outcome_unknown"`), added `"Clear saved file and choose another"` (and `"Clear saved files and choose others"` for `intake.source.import`) to clear saved file metadata while preserving all other entered fields.
  - On `outcome_unknown` replay, strictly preserved byte-exact SHA-256 verification and added explicit guidance for ephemeral camera captures inside `Submission needs checking`.
- Updated `InspectionPhoto` (`application/apps/web/src/workflows/inspection-evidence.tsx`) to render a labeled fallback (*"HEIC photo — browser preview unavailable"*) with an accessible `<FileDownload>` link for non-previewable image types (`image/heic`, `image/heif`, etc.) instead of returning `null`.
- Wrapped the remaining 2 tables in `<ResponsiveTable stickyFirstColumn>`:
  - `application/apps/web/src/workflows/inspection-summary.tsx` (`"Condition comparison table"`, preserving print view)
  - `application/apps/web/src/workflows/quote-context.tsx` (`"Provider quote comparison table"`)
- Wrapped operational filters in `<FilterBarSheet>` with removable `<FilterChip>`s, single-form `FormData` & `filterError` validation, non-unmounting Clear, and desktop/tablet `display: contents` grid preservation:
  - Leasing (`application/apps/web/src/workflows/leasing.tsx`, plus functional `setParams` with `flushSync: true` to prevent back-to-back filter drops)
  - Maintenance (`application/apps/web/src/workflows/maintenance-context.tsx`, `application/apps/web/src/workflows/work.tsx`)
  - Conversations & Tasks (`application/apps/web/src/workflows/work.tsx`)
  - Owner concerns (`application/apps/web/src/workflows/concern-filters.tsx`)
  - Retained sources / Intake (`application/apps/web/src/workflows/intake.tsx`)
- Added Slice 5 CSS rules in `application/apps/web/src/style.css` and Slice 5 Playwright coverage in `application/apps/web/tests/leasing-inspections.spec.ts` and `application/apps/web/tests/work.spec.ts`.

### Slice 5 Validation
- `npm run lint`, `npm run format:check`, `npm run typecheck` (290 source files), `npm run package:web`: all passed.
- `npx playwright test apps/web/tests/dynamic-filters.spec.ts apps/web/tests/intake.spec.ts apps/web/tests/leasing-inspections.spec.ts` + targeted Slice 5 tests: passed.
- `npx playwright test apps/web/tests/work.spec.ts` (73 existing + updated/new Slice 5 tests): passed.
- Re-review (`c1bc19ce` -> `8f9b0c26`): 7/7 findings resolved, 0 regressions.

## Slice 6 Summary (2026-12-26)

- Added the full Section 4 device-matrix & WCAG 2.2 AA acceptance suite in `application/apps/web/tests/responsive-mobile-tablet.spec.ts` covering:
  - Zero horizontal overflow (`scrollWidth <= innerWidth`) and single visible brand (`img.workspace-brand:visible` count === 1) across 18 routes × 6 viewports (`320×568`, `360×800`, `390×844`, `768×1024`, `1024×768`, `1440×900`).
  - WCAG 2.2 AA (`wcag2a`, `wcag2aa`, `wcag21aa`, `wcag22aa`) via `axe-core`, SC 2.4.11 Focus Not Obscured bounding-box + paint-order verification across route navigation and keyboard Tab traversal, and 200% root font-size zoom in Light & Dark themes across `320×568`, `390×844`, `768×1024`, `1440×900`.
  - SC 2.5.8 coarse-pointer (`hasTouch: true`) touch-target sizing (`>= 44×44px`) at `390×844` and `768×1024`.
  - Mobile bottom bar defaults, Settings reordering + hidden destination reachability in `More`, single context-aware `← Back to …` link with filter return and in-app `Unfinished form` draft guard, and tablet rail `64px` collapsed / `220px` overlay (`768×1024`) / `220px` docked (`1024×768`) reload persistence.
  - Hosted mobile chrome collapse, `More` sheet feedback/invite/sign-out confirmation dialog, and clean stacking of `HostedMaintenanceBanner`, `CapacityDraftReturn`, and `workspace-degraded-banner` at `390×844` and `768×1024`.
  - Single-form `<FilterBarSheet>` `FormData` preservation, invalid date-range blocking with `role="alert"` focus, Clear reset, Escape focus restoration, unsaved form & `DisclosureRow` state persistence across rotations, `<StickyActionBar>` short-viewport static degradation, and shared `<EvidenceFilePicker>` rear-camera markup.
- Fixed three real accessibility defects surfaced by the Slice 6 audit:
  1. `application/packages/ui/src/sticky-action-bar.tsx` & `application/apps/web/src/style.css`: published live `--active-sticky-bar-height` on `:root` (synced cleanly via `useEffect([barId, isMobile, isStatic, measuredHeight])`) and expanded mobile `--scroll-pad-bottom` with `max(...)` so Tab-focused controls above wrapped 2-row sticky bars at `320×568` never violate SC 2.4.11.
  2. `application/apps/web/src/style.css`: raised `.skip-link` to `position: fixed; z-index: calc(var(--z-sheet) + 1)` so `Skip to content` floats visibly above `.mobile-top-bar` (`z-index: 30`) when focused.
  3. `application/packages/ui/src/filter-bar-sheet.tsx`: moved `host.inert = isMobile && !sheetOpen` into `useLayoutEffect` declared before `useSheetDialog` so opening a mobile filter sheet moves initial focus into the dialog rather than leaving focus on the trigger button.
- Expanded `application/apps/web/component-tests/responsive-primitives.spec.ts` with regression assertions for `FilterBarSheet` initial dialog focus and `StickyActionBar` `--active-sticky-bar-height` publishing.
- Verified `application/apps/web/tests-hosted/operator-smoke.spec.ts` selector compatibility (requires external live hosted server at `EPM_SMOKE_BASE_URL`; not runnable standalone without a hosted container).
- Updated documentation and operator manual:
  - `docs/ui/operator-experience.md`
  - `docs/ui/frontend-architecture.md`
  - `manual/daily-operation.md`, `manual/settings-and-ai.md`, `manual/tasks-and-evidence.md`, `manual/leases-and-inspections.md`

### Slice 6 Validation
- `npm run lint` (`eslint . --max-warnings 0`): passed (0 errors, 0 warnings)
- `npm run format:check`: passed
- `npm run typecheck`: passed (291 source files)
- `npm run package:web`: passed
- `npx playwright test --config playwright.config.ts apps/web/tests/responsive-mobile-tablet.spec.ts apps/web/tests/shell.spec.ts apps/web/tests/acceptance.spec.ts`: **29 passed** (1.2m)
- `npx playwright test --config playwright.components.config.ts apps/web/component-tests/responsive-primitives.spec.ts apps/web/component-tests/managed-security.spec.ts apps/web/component-tests/hosted-session.spec.ts`: **18 passed** (5.7s)
- Re-review (`60c463c8` -> `45ba6361`): 6/6 findings resolved, 0 regressions (`ALL_RESOLVED_NO_REGRESSION`).
