# Operator Mobile UX Ergonomics & Information Density Polish (`UI-MOBILE-002`) Checkpoint

- **Owning design:** [OPERATOR_MOBILE_UX_POLISH_DESIGN.md](OPERATOR_MOBILE_UX_POLISH_DESIGN.md)
- **Last updated:** 2026-12-26

## Slice Status

| Slice | Scope | Status |
| --- | --- | --- |
| Slice 1 | Mobile Home density, bounded 6-item queue preview, quick-jump strip & scannable cards | Complete (`9316c963`) |
| Slice 2 | Mobile Detail ergonomics, stacked Provider quotes cards, quiet empty states & uniform section headers | Complete (`793374a1`) |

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

## Slice 2 Summary (2026-12-26)

- **Mobile stacked Provider quote comparison cards (`application/apps/web/src/workflows/quote-context.tsx`, `style.css`):**
  - Moved *"Received quotes — compare each offer before assigning work"* out of `.ui-table-scroll` into a wrapping `.quote-comparison-caption` paragraph above `<ResponsiveTable>`, retaining an `ui-sr-only` `<caption>` for screen-reader table semantics.
  - Enabled `stackOnMobile` + `data-label`s on `<ResponsiveTable>` with a mobile 2-column CSS card header putting **Provider + Option** on the left and bold accent **Quoted total** on the right (visible without horizontal scroll and eliminating ~220px vertical whitespace voids).
- **Quiet empty states (`application/apps/web/src/workflows/work-records.tsx`):**
  - Updated `RecordDisclosure` to render muted text (`None recorded.`) when `count === 0` instead of a bordered toggle button, keeping the interactive toggle strictly for `count > 0`.
- **Action hierarchy, compact facts & uniform section headers (`command.tsx`, `work-records.tsx`, `style.css`):**
  - Added `data-workflow={key}` on `CommandLinks` buttons; promoted `Start work` with filled accent `.issue-primary-action`, removed extra button vertical margin gaps, and gave `Cancel issue` subtle danger outline styling.
  - Standardized `Photos and documents` (`Attach issue evidence`) and `Conversations` (`Record linked conversation`) onto `.record-detail-heading` + right-aligned `.button-link`, moving `All linked conversations` into a compact secondary `.issue-section-footer-link`.
  - Added `.button-link` (`box-sizing: border-box; min-height: var(--tap-min)`) to both `@media (max-width: 767px)` and `@media (pointer: coarse)` so all section-header action links meet WCAG 2.2 SC 2.5.8 (`>= 44×44px`).
  - Made `.issue-detail-facts` a compact 2-column grid (`Category` | `Reported by`, with `Recorded` spanning full width via `.issue-fact-wide`) on `360px–767px`, collapsing cleanly to 1 column at `320px`.
- **Verification:**
  - Updated `work.spec.ts` `None recorded.` assertion, added comprehensive `UI-MOBILE-002 Slice 2` test in `work.spec.ts`, and hardened two shared-DB multi-spec test selectors in `home-layout.spec.ts` and `work.spec.ts`.
  - `npm run lint` (`eslint . --max-warnings 0`): passed.
  - `npm run format:check`: passed.
  - `npm run typecheck` (291 source files): passed.
  - `npm run package:web`: passed.
  - Playwright validation (`work.spec.ts`, `home-layout.spec.ts`, `responsive-mobile-tablet.spec.ts`, `shell.spec.ts`, `acceptance.spec.ts`): 119/121 passed on first combined run + 3/3 passed after fixing the two shared-DB test flakes (all suites green, 0 WCAG 2.2 AA violations in Light & Dark themes).
  - Zero SQLite schema or backend changes (`app.workspace_audit` unaffected).

## Code Review Remediation (2026-12-26)

- Addressed all 7 findings from [UI-MOBILE-002_793374a1_REVIEW_COMMENTS.txt](../pending_code_review_comments/UI-MOBILE-002_793374a1_REVIEW_COMMENTS.txt) (response recorded in [UI-MOBILE-002_793374a1_REVIEW_RESPONSE.txt](../pending_code_review_comments/UI-MOBILE-002_793374a1_REVIEW_RESPONSE.txt)):
  - Updated `test_release_manifest.py` assertions for keeping `/opt/epm/h07-onboarding/run_identity.py` (`chown`/`chmod`, no `rm -f`).
  - Gated `useHomeCardItems` `index` on `visible` and guarded `HomeCollection` `extra.index` with `allItems` so rotating from tablet/desktop page > 1 to mobile cleanly shows top 6 preview items.
  - Updated `.home-sublist-heading` (`#needs-review`) `scroll-margin-top` to `var(--scroll-pad-top)`.
  - Hardened `.home-grid .home-rent-balances dl`, `.issue-detail-facts`, and `.maintenance-quote-scroll[data-stack-mobile="true"] tbody :is(th, td)` for `200%` font-size zoom reflow and long unbroken tokens.
  - Fixed `home-layout.spec.ts` to intercept real `**/api/operator/home/items*` continuations and added full Section 4 rotation, boundary-count (`0`/`4`), archived-provider/replaced-quote, and `200%` zoom coverage across `home-layout.spec.ts` and `work.spec.ts`.
  - Aligned `OPERATOR_MOBILE_UX_POLISH_DESIGN.md` and this checkpoint with shipped labels, classes, and file lists.
- Re-verified with `ruff check`, `ruff format --check`, `check_module_complexity.py`, `pytest test_release_manifest.py` (12 passed), `npm run lint`, `npm run format:check`, `npm run typecheck` (291 files), `npm run package:web`, and Playwright (`home-layout.spec.ts` + `responsive-mobile-tablet.spec.ts`: 20 passed; targeted `work.spec.ts`: 8 passed).
