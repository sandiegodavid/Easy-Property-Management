# Operator Mobile & Tablet UI (`UI-MOBILE-001`) Checkpoint

- **Owning design:** [OPERATOR_MOBILE_TABLET_UI_DESIGN.md](OPERATOR_MOBILE_TABLET_UI_DESIGN.md)
- **Last updated:** 2026-12-25

## Slice Status

| Slice | Scope | Status | Review |
| --- | --- | --- | --- |
| Slice 1 | Unified breakpoint tokens, safe-area foundations & `packages/ui` primitives | Implemented (pending review) | Pending |
| Slice 2 | Responsive App Shell, Hosted Chrome Bridge & Mobile Search | Pending | — |
| Slice 3 | Home, Directories & Contextual Workspaces | Pending | — |
| Slice 4 | Money, Late Fees & Reports Adaptive Views | Pending | — |
| Slice 5 | Leasing, Inspections, Maintenance, Tasks & Shared Field Evidence Picker | Pending | — |
| Slice 6 | Automated Device-Matrix Acceptance, WCAG 2.2 AA Audit & Docs | Pending | — |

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
- `npx playwright test --config playwright.components.config.ts apps/web/component-tests/responsive-primitives.spec.ts apps/web/component-tests/components.spec.ts`: **11 passed** (29.3s)
