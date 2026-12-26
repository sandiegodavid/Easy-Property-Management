# Operator Mobile UX Ergonomics & Information Density Polish (`UI-MOBILE-002`)

- **Status:** In progress — approved with recommended decisions (6-item mobile preview cap, mobile quick-jump strip, fixed Maintenance section order); implementing Slice 1
- **Date:** 2026-12-26
- **Follows:** [Operator Mobile & Tablet UI Design (`UI-MOBILE-001`)](OPERATOR_MOBILE_TABLET_UI_DESIGN.md) (Slices 1–6 complete)
- **Owning docs:** [Operator experience](../ui/operator-experience.md) · [Frontend architecture](../ui/frontend-architecture.md) · [Product brief](../PRODUCT_BRIEF.md) · [Feature backlog](../FEATURE_BACKLOG.md) · [Active index](README.md)
- **Backend / Schema / Audit impact:** Zero backend API, OpenAPI contract, or SQLite schema changes (`app.workspace_audit` unaffected). Strictly frontend presentation, mobile layout ergonomics, and Playwright verification.

---

## 1. Context & Observed Live-Device Findings

Live mobile inspection of `https://demo-a.epmdemo.xyz` (`h07-20261226-r1`, dark theme on a phone viewport) confirmed that the `UI-MOBILE-001` shell foundations—sticky top bar, fixed bottom tab bar, theme tokens, and zero horizontal page overflow—work cleanly, while exposing **eight concrete mobile UX friction points** across **Home** (`Your day, in view`) and **Maintenance Issue Detail** (`Urgent loss of heating`):

1. **Home `Needs action` buries the rest of Home (~6+ screens tall):** `home.tsx:227` passes eager `allItems={tab === "Needs action" && reads.full.kind !== "loading"}` to `<LiveAttention>`, dumping all 36 `Needs action` cards into one unbounded vertical stream on `< 768px`. Operators must scroll past dozens of cards before seeing **Money snapshot**, **Calendar & appointments**, **Information review**, or **Inventory**.
2. **Excessive Home header chrome & duplicated `Tasks` shortcut above the fold:** Date eyebrow, title, subtitle, `Refresh` + `Filters`, `Needs action / Waiting / Upcoming` tabs, a separate right-aligned `Conversations` + `Tasks` button row (leaving ~55% blank space on the left while **Tasks** is already pinned in `MobileTopBar`), capture timestamp, *"View all Needs action (36 items)"*, and urgent callout consume nearly half a phone viewport before item #1.
3. **Verbose Home Rent cards & duplicate `Urgent` badges:**
   - Overdue rent cards (`home-sections.tsx:203-219`) stack 3 label/value pairs (`Overdue rent`, `Unpaid late fees`, `Total due`) across 6 vertical lines (~240px per card).
   - Urgent cards (`home-sections.tsx:160-185`) render both `.ui-urgent-badge` (`Urgent`) before the title **and** a second `Urgent` `.record-pill` from `item.reasons`.
   - `.home-urgent-callout` (`style.css:813-822`) appears cramped and needs verified WCAG 2.2 AA contrast in dark mode.
4. **Provider quotes comparison table is sparse, clipped, and hides prices on mobile (`quote-context.tsx:256-315`):**
   - `<caption>` (*"Received quotes — compare each offer before assigning work"*) lives inside `.ui-table-scroll` and clips at the right edge of the viewport.
   - Off-screen columns (`Work dates and terms`, `Status and actions`) wrap tall (~10 lines), forcing **every row to ~220px tall** with empty dark vertical space beneath each provider name.
   - **Quoted total** and **Status**—the two fields operators compare first—are pushed off-screen and require horizontal scrolling.
5. **Empty `None recorded` sections look like clickable bordered buttons (`work-records.tsx:37-51`):** `RecordDisclosure` always renders `<button className="record-disclosure-toggle">None recorded</button>` even when `count === 0` (`Appointments`, `Provider assignments`, `Budget & cost notes`, `Linked paid expenses`). They look identical to action buttons, invite false taps, and add ~350px of vertical height above **Provider quotes** (which has 3 active records).
6. **Flat action hierarchy on Maintenance Issue Detail (`work-records.tsx:1032-1057`):** `Start work` sits alone on row 1 above a gap, styled identically to `Edit issue`, `Resolve issue`, and `Cancel issue` with no primary accent emphasis or visual distinction for destructive actions.
7. **Inconsistent section header actions on Detail pages (`work-records.tsx:1352-1363`):** `Follow-up tasks`, `Appointments`, `Provider assignments`, `Budget & cost notes`, `Linked paid expenses`, `Provider quotes`, and `Work journal` use right-aligned `.button-link` controls inside `.record-detail-heading`, whereas `Photos and documents` renders a plain underlined text link below `<h3>`, and `Conversations` renders two stacked left-aligned buttons below its heading.
8. **Loose top metadata card on Detail pages:** `.issue-detail-facts` stacks `Category`, `Recorded`, and `Reported by` vertically on mobile, spending ~70–80px more height above the fold than a compact 2-column metadata grid.

---

## 2. Design Decisions

### P1. Bounded Mobile Home Preview + Quick-Jump Strip
- **Bounded mobile preview (`< 768px`):** On `formFactor === "mobile"`, Home's `Needs action`, `Waiting`, and `Upcoming` tabs show a bounded preview of the top **6 items** (urgent items always first, preserving server ordering) rather than eagerly fetching and rendering all 36+ items inline.
  - Disable eager `useHomeCardItems` extra-page fetching when `formFactor === "mobile"` (reduces mobile network/DOM work and keeps Home fast).
  - Render a prominent, full-width **"View all Needs action (36 items) →"** button-link immediately below the 6 preview cards (preserving all active Home filters and scroll/return context into `/home/collections/needs_action`).
  - Keep **desktop (`>= 1200px`)** and **tablet (`768px–1199px`)** behavior unchanged.
- **Mobile Home section jump strip (`< 768px`):** Add a single compact horizontally scrollable anchor strip (`Needs action` · `Money` · `Calendar` · `Review` · `Inventory`, using semantic `href="#home-..."` anchors with `scroll-margin-top: var(--scroll-pad-top)`) so an operator can jump straight to any Home section in one tap.

### P2. Streamlined Mobile Home Header Chrome
- On `< 768px`:
  - Place `Refresh` and `Filters` compactly beside the heading (or in a tight single row) with `>= 44×44px` coarse-pointer tap height.
  - Hide the duplicate `Tasks` link inside `.home-queue-links` on `< 768px` (since **Tasks** is already pinned in `MobileTopBar` at `< 768px`; keep `Tasks` visible on tablet/desktop where `MobileTopBar` is absent).
  - Align the remaining `Conversations` shortcut cleanly with the queue header (left-aligned or inline secondary chip, never stranded on the far right with 55% blank space on the left).
  - Tighten the *"Updating…"* / *"View all"* metadata spacing inside `.home-live` so item #1 starts near the top half of the initial mobile viewport.

### P3. High-Density, Scannable Home Cards & Dark-Mode Callout Contrast
- **3-column Rent KPI row (`home-sections.tsx`, `style.css`):** Override generic `dl` mobile stacking for `.home-rent-balances dl` so `Overdue rent`, `Unpaid late fees`, and `Total due` render side-by-side in a 3-column compact grid (`grid-template-columns: repeat(3, minmax(0, 1fr))` on `>= 360px`, graceful 2-column auto-fit at `320px`), cutting Rent card height nearly in half.
- **Deduplicate `Urgent` badge (`home-sections.tsx:160-185`):** When `urgent === true` (`.ui-urgent-badge` is already rendered next to the title), filter out `reason.code === "urgent"` from `badges` so `Urgent` appears exactly once per card.
- **Compact mobile Home cards (`< 768px`):** Tighten `.home-item-card` vertical padding (`0.65rem 0.8rem`) and `.ui-summary-badges` gap so single-line/inspection cards scan quickly without sacrificing `>= 44px` tap target height.
- **Dark-mode `.home-urgent-callout` readability (`style.css`):** Verify computed WCAG AA contrast (`>= 4.5:1`) for `.home-urgent-callout` in both Light and Dark themes (using readable `--text` or high-contrast `--danger` foreground on `--danger-soft` with a `0.8125rem` font size).

### P4. Mobile Stacked Quote Comparison Cards (`quote-context.tsx`)
- **Unclipped description:** Move *"Received quotes — compare each offer before assigning work"* out of the horizontal scroll container into a wrapping `<p className="ui-muted quote-comparison-caption">` above `<ResponsiveTable>`, keeping a visually hidden (`ui-sr-only`) `<caption>` on `<table>` for screen-reader table semantics.
- **Mobile comparison card presentation (`< 768px`):** Keep the semantic `<table>` for `>= 768px` (tablet/desktop), and transform rows into **stacked comparison cards** on `< 768px` (via CSS `@media (max-width: 767px)` card layout / `stackOnMobile` + structured `data-label` cells, preserving zero-remount mounted state across rotation):
  - **Card header:** Provider link + Option label (`Option 1`) on the left, **Quoted total** bold & prominent on the right.
  - **Body:** Concise work scope, compact labeled facts (`Estimated work`, `Received`, `Valid through`, `Terms`), and `Documents and history (N)` disclosure.
  - **Footer:** Status pill + action controls cleanly aligned without wrapping into tall narrow columns.
- Result: zero clipped text, zero 220px whitespace voids, and immediate price/status comparison with zero horizontal scrolling on phones.

### P5. Quiet Empty States in `RecordDisclosure` (`work-records.tsx`)
- Update `RecordDisclosure` (`work-records.tsx:37-51`):
  - When `count === 0`, render plain muted text `<p className="record-detail-note">None recorded.</p>` (matching `Follow-up tasks`, `Work journal`, and `Photos and documents`) instead of a bordered `<button className="record-disclosure-toggle">None recorded</button>`.
  - When `count > 0`, retain the interactive disclosure toggle button (`${count} recorded`, `aria-expanded={open}`) with `>= 44px` mobile tap height.
- Audit all callers of `RecordDisclosure` and any sibling detail sections (Task detail, Owner Concern detail, Lease detail, Expense/Rent detail) for the same empty-state-as-button pattern so empty sections never masquerade as buttons.

### P6. Primary/Secondary Action Hierarchy & Uniform Section Headers on Detail Pages
- **Unified Issue action bar (`work-records.tsx:1032-1057`, `style.css`):**
  - Give the primary next workflow transition (`Start work` when open) a filled primary accent button class (`.primary-button`: `--accent` background, `--canvas` text, high contrast in both Light and Dark themes) and integrate it cleanly into the same horizontal flex/grid action group as `<CommandLinks>` (no orphan row gap).
  - Style secondary actions (`Edit issue`, `Resolve issue`) consistently as secondary outline buttons and give `Cancel issue` subtle danger/muted outline styling so accidental taps are avoided.
- **Consistent section headers (`work-records.tsx:1352-1363`, `work.tsx`):**
  - Update **Photos and documents** (`Issue evidence`) to use `.record-detail-heading` with `<h3>Photos and documents</h3>` on the left and `<Link className="button-link">Attach issue evidence</Link>` on the right (`>= 44px` touch target).
  - Update **Conversations** linked section on Maintenance Issue Detail to use the same `.record-detail-heading` pattern (`Record linked conversation` as right-aligned `.button-link`, with `All linked conversations` as a clean compact secondary link/action).
- **Compact detail metadata card (`< 768px`):** Lay out `.issue-detail-facts` as a 2-column grid (`Category` | `Reported by`, with `Recorded` spanning full width when needed) on `360px+` phones (collapsing cleanly to 1 column at `320px`), reclaiming ~70–80px above the fold.

### P7. Mounted-State & Feature-Parity Invariants
- All `UI-MOBILE-001` invariants remain strict:
  - **100% feature parity:** No desktop workflow, status, count, or action is removed on mobile—`View all Needs action (N items)` retains full paginated access to every item.
  - **Canonical `px` breakpoints only** (`max-width: 767px`, `min-width: 768px`, `min-width: 1200px`).
  - **Zero remounting across rotation:** Switching between `390×844` ↔ `768×1024` ↔ `1024×768` keeps forms, disclosures, and query caches mounted.
  - **WCAG 2.2 AA compliance:** All touch targets `>= 44×44px` on coarse pointers (SC 2.5.8), focus never obscured (SC 2.4.11), and color contrast `>= 4.5:1` in Light and Dark themes.

---

## 3. Implementation Plan (2 Cohesive Slices)

### Slice 1 — Mobile Home Density, Bounded Queue Preview & Scannable Cards
- **Files:** `application/apps/web/src/shared/home.tsx`, `application/apps/web/src/shared/home-sections.tsx`, `application/apps/web/src/style.css`, `application/apps/web/tests/home-layout.spec.ts`, `application/apps/web/tests/responsive-mobile-tablet.spec.ts`.
- **Deliverables:**
  1. Mobile (`< 768px`) bounded preview of top 6 items per Home work-queue tab (disabling eager `allItems` multi-page fetch on mobile) + prominent full-width `View all <Tab> (N items)` link immediately below.
  2. Compact mobile section quick-jump strip (`Needs action`, `Money`, `Calendar`, `Review`, `Inventory`) with `scroll-margin-top` clearance below `.mobile-top-bar`.
  3. Streamlined mobile Home header (hiding redundant `Tasks` link inside `.home-queue-links` on `< 768px`, left-aligning/integrating `Conversations`, tightening `Refresh` + `Filters`).
  4. 3-column horizontal KPI row for `.home-rent-balances dl` (`>= 360px`, graceful wrap at `320px`).
  5. Deduplicated `Urgent` badge in `HomeRow` (no double `Urgent` pill).
  6. Verified dark-mode & light-mode WCAG AA contrast on `.home-urgent-callout` and tighter mobile card density.
- **Acceptance Criteria:**
  - On `390×844` with `> 10` `Needs action` items, Home displays at most 6 preview cards inside the `Needs action` tab plus the full-width `View all Needs action (N items)` link, and `Money` snapshot is reachable within <= 2 viewport heights (down from 6+).
  - Urgent Home cards render exactly one `Urgent` indicator (not two).
  - Overdue Rent cards render `Overdue rent`, `Unpaid late fees`, and `Total due` on one horizontal row at `390×844` with `0px` horizontal overflow at `320×568`.
  - Desktop (`1440×900`) and tablet (`768×1024`, `1024×768`) Home layouts and tests remain completely green.

### Slice 2 — Mobile Detail Ergonomics, Stacked Quote Comparison & Uniform Section Actions
- **Files:** `application/apps/web/src/workflows/quote-context.tsx`, `application/apps/web/src/workflows/work-records.tsx`, `application/apps/web/src/workflows/work.tsx`, `application/apps/web/src/style.css`, `application/apps/web/tests/work.spec.ts`, `application/apps/web/tests/responsive-mobile-tablet.spec.ts`, plus `docs/ui/operator-experience.md` / `manual/` check.
- **Deliverables:**
  1. `QuoteComparison` (`quote-context.tsx`): move descriptive subtitle outside horizontal scroll container (retaining accessible `sr-only` `<caption>`) and render clean stacked mobile comparison cards on `< 768px` with `Provider` + bold `Quoted total` in the card header, status badge, concise scope/terms, and zero 220px whitespace voids.
  2. `RecordDisclosure` (`work-records.tsx`): render quiet muted `None recorded.` text when `count === 0` (button only when `count > 0`) and audit sibling detail pages for identical empty-state button noise.
  3. Issue Detail action hierarchy: primary accent styling for `Start work` inline in a unified action group with secondary `Edit issue`, `Resolve issue`, and subtly destructive `Cancel issue`.
  4. Standardize `Photos and documents` and `Conversations` headers onto `.record-detail-heading` + `.button-link` (`>= 44px` tap target).
  5. Compact 2-column `.issue-detail-facts` grid at `360px–767px` (single-column at `320px`).
- **Acceptance Criteria:**
  - On `390×844` Maintenance Issue Detail with 3 quotes, the subtitle wraps fully without clipping, **Quoted total** for all 3 quotes is visible without horizontal scrolling, and each quote card height reflects its actual content without blank whitespace columns.
  - Empty sections (`Appointments`, `Provider assignments`, `Budget & cost notes`, `Linked paid expenses`) render muted `None recorded.` text (0 `<button>` elements with text `None recorded`).
  - `Start work` renders with distinct primary accent styling inline with issue actions; `Attach issue evidence` renders as a right-aligned `.button-link` inside `.record-detail-heading` with `>= 44px` coarse-pointer tap height.
  - All existing `work.spec.ts`, `home-layout.spec.ts`, `responsive-mobile-tablet.spec.ts`, `shell.spec.ts`, and `acceptance.spec.ts` suites pass with 0 WCAG 2.2 AA violations in Light and Dark themes.

---

## 4. Validation & Test Matrix

| Validation Area | Coverage & Assertions |
| --- | --- |
| **Happy paths** | Mobile (`320×568`, `390×844`), tablet (`768×1024`, `1024×768`), and desktop (`1440×900`) Home preview cap + `View all` drill-down + section jump anchors; Rent 3-column KPI row; deduplicated `Urgent` badge; Maintenance Issue Detail primary action bar, quiet `None recorded.` empty states, uniform section headers, and stacked `Provider quotes` cards showing `Quoted total` without horizontal scroll. |
| **Invalid combinations / edge states** | `0` items in `Needs action` (no redundant `View all` truncation), `1–6` items (all shown), `> 6` items (capped to 6 on mobile with `View all (N items)`), `320×568` ultra-narrow wrap for Rent KPIs & `.issue-detail-facts`, `count === 0` vs `count > 0` in `RecordDisclosure`, archived provider / replaced quote badges inside mobile quote cards, and 200% font-size zoom reflow. |
| **WCAG 2.2 AA, SC 2.4.11 & SC 2.5.8** | `axe-core` (`wcag2a`, `wcag2aa`, `wcag21aa`, `wcag22aa`) returns `0` violations in both Light and Dark themes (specifically validating `.home-urgent-callout`, `.primary-button`, and stacked quote cards); quick-jump anchor scroll lands cleanly below `.mobile-top-bar` (SC 2.4.11); coarse-pointer (`hasTouch: true`) buttons/links meet `>= 44×44px` (SC 2.5.8). |
| **Rotation & mounted-state continuity** | Rotating `390×844` ↔ `768×1024` ↔ `1024×768` preserves active Home tab, open Home filters, open `RecordDisclosure` panels (`count > 0`), and quote `Documents and history` disclosures without remounting. |
| **Idempotency / retry / rollback** | N/A for new mutations (zero write-contract changes); existing `Start work` transition and `Refresh` retry paths verified unaffected. |
| **Persistence / schema / backup & restore** | N/A — zero SQLite DDL, migration, or backup-format changes (`app.workspace_audit` unaffected). |
| **Query-budget / N+1 constraints** | Improved on mobile: disabling eager `useHomeCardItems` extra-page prefetching on `< 768px` Home reduces initial mobile `/api/operator/home` collection page requests to 1 (strictly fewer requests than before; zero N+1 queries introduced). |
| **Lint, typecheck & build gates** | `npm run lint` (`--max-warnings 0`), `npm run format:check`, `npm run typecheck`, `npm run package:web`, plus Playwright `home-layout.spec.ts`, `work.spec.ts`, `responsive-mobile-tablet.spec.ts`, `shell.spec.ts`, and `acceptance.spec.ts`. |

---

## 5. Confirmed Decisions (2026-12-26)

1. **Mobile Home preview cap:** **6 items** per work-queue tab on `< 768px` (urgent items pinned first, disabling eager multi-page prefetch on mobile, with a prominent full-width **View all \<Tab\> (N items)** CTA right below).
2. **Mobile Home quick-jump strip:** **Enabled** — compact horizontal section jump strip (`Needs action` · `Money` · `Calendar` · `Review` · `Inventory`) at the top of mobile Home with `scroll-margin-top` clearance below `.mobile-top-bar`.
3. **Maintenance Detail empty section order:** **Keep fixed predictable order** with quiet muted 1-line `None recorded.` text when `count === 0`.
