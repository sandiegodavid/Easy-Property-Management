# Operator Mobile UX Ergonomics & Information Density Polish (`UI-MOBILE-002`) Checkpoint

- **Owning design:** [OPERATOR_MOBILE_UX_POLISH_DESIGN.md](OPERATOR_MOBILE_UX_POLISH_DESIGN.md)
- **Last updated:** 2026-12-26

## Slice Status

| Slice | Scope | Status |
| --- | --- | --- |
| Slice 1 | Mobile Home density, bounded 6-item queue preview, quick-jump strip & scannable cards | Complete |
| Slice 2 | Mobile Detail ergonomics, stacked Provider quotes cards, quiet empty states & uniform section headers | In progress |

## Slice 1 Summary (2026-12-26)

- **Bounded mobile Home preview (`application/apps/web/src/shared/home.tsx`, `home-sections.tsx`, `style.css`):**
  - Capped Home `Needs action`, `Waiting`, and `Upcoming` tabs to `MOBILE_PREVIEW_LIMIT = 6` items on `formFactor === "mobile"` (`< 768px`) and disabled eager multi-page `useHomeCardItems` prefetching on mobile, replacing the top inline link with a prominent full-width `.home-view-all-cta` (`>= 44px` tap target) immediately below the preview.
  - Preserved full multi-page desktop/tablet behavior unchanged.
- **Mobile Home quick-jump strip (`home.tsx`, `home-sections.tsx`, `style.css`):**
  - Added `<nav className="home-jump-strip" aria-label="Jump to Home section">` (`Work queue`, `Money`, `Calendar`, `Review`, `Inventory`) targeting `#home-section-*` anchors with `scroll-margin-top: var(--scroll-pad-top)` so anchored headings clear `.mobile-top-bar` (SC 2.4.11).
- **Streamlined mobile Home header & card polish (`home.tsx`, `home-sections.tsx`, `style.css`):**
  - Hid the duplicate `Tasks` link inside `.home-queue-links` on `< 768px` (already pinned in `MobileTopBar`) and left-aligned `Conversations`.
  - Switched `.home-rent-balances dl` to a compact 3-column horizontal KPI row (`repeat(3, minmax(0, 1fr))`, graceful wrap at `< 360px`).
  - Deduplicated the `Urgent` badge in `HomeRow` when `.ui-urgent-badge` is already shown before the title.
  - Improved `.home-urgent-callout` readability (`0.8125rem`, `line-height: 1.4`) and tightened mobile `.home-item-card` spacing.
- **Verification:**
  - Added dedicated Slice 1 test in `application/apps/web/tests/home-layout.spec.ts`.
  - `npm run lint` (`eslint . --max-warnings 0`): passed.
  - `npm run format:check`: passed.
  - `npm run typecheck` (291 source files): passed.
  - `npm run package:web`: passed.
  - `npx playwright test --config playwright.config.ts apps/web/tests/home-layout.spec.ts`: **13 passed**.
  - `npx playwright test --config playwright.config.ts apps/web/tests/responsive-mobile-tablet.spec.ts`: **7 passed**.
  - Zero SQLite schema or backend changes (`app.workspace_audit` unaffected).
