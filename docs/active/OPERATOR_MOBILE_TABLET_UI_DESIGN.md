# Operator Mobile & Tablet UI Design (`UI-MOBILE-001`)

- **Status:** Proposed design for review (no code written)
- **Date:** 2026-12-25
- **Owning docs:** [Operator experience](../ui/operator-experience.md) · [Frontend architecture](../ui/frontend-architecture.md) · [Product brief](../PRODUCT_BRIEF.md) · [Feature backlog](../FEATURE_BACKLOG.md) · [Active index](README.md)

## 1. Goal & Scope

Deliver a first-class mobile and tablet experience for the **Operator web application** with **100% feature parity** with desktop/laptop workflows, while adapting layout, navigation, data presentation, and form ergonomics to each form factor.

### In scope

- **Operator web app (`application/apps/web`)** across mobile (`< 768px`), tablet (`768px–1199px`), and desktop (`>= 1200px`).
- **Shared responsive primitives in `application/packages/ui`** (`useFormFactor`, `BottomSheet`, `StickyActionBar`, `FilterSheet`, `ResponsiveDataView`) built cleanly so upcoming **Tenant (`PORTAL-001`)** and **Owner (`PORTAL-002`)** portals inherit the same mobile/tablet foundations without reimplementation.
- **Zero backend or domain-contract changes**: all workflows continue using the existing OpenAPI contracts (`@epm/contracts`), TanStack Query caches, React Hook Form state, and `OPS-001` recovery/idempotency pipeline.

### Out of scope

- **Hosted Admin portal** (`src/admin`): remains desktop/laptop only.
- **Native mobile apps (iOS/Android)** and **offline-first PWA write queues / background sync**.
- **Two-pane tablet master-detail split views** (deferred; may be added later per view without changing the shell architecture).
- **Installable PWA manifest/service worker** (deferred; standard mobile browser with safe-area support first).

---

## 2. Confirmed Design Decisions

### D1. Canonical 3-Tier Breakpoint System

The current stylesheet (`application/apps/web/src/style.css`) has fragmented breakpoints across seven widths (`639px`, `640px`, `720px`, `767px`, `800px`, `1024px`, `1199px`). Consolidate all responsive rules onto **three canonical tiers** (matching `docs/ui/operator-experience.md`):

| Tier | Viewport width | Primary shell | Tables & lists | Forms & filters |
| --- | --- | --- | --- | --- |
| **Mobile** | `< 768px` (verified down to `320px`) | 52px top bar + fixed bottom tab bar (4 pinned + `More` sheet) | Adaptive cards (zero horizontal page scroll; wide comparison matrices use labeled scroll container) | Slide-up filter sheets; sticky bottom form action bar; single-column fields |
| **Tablet** | `768px–1199px` (portrait `768×1024` & landscape `1024×768`) | Collapsible icon rail (`64px` collapsed / `220px` expanded) + compact top bar | Compact tables with prioritized columns (`col-primary`, `col-secondary`, `col-desktop-only`) | Inline wrap-safe filter bar; 2-column form grids where space allows |
| **Desktop** | `>= 1200px` | Existing full slim sidebar | Existing full multi-column tables | Existing inline filter bars and bottom form action row |

### D2. Mobile & Tablet Navigation Architecture

#### Mobile (`< 768px`)

1. **Compact 52px Top Bar** (sticky, `padding-top: env(safe-area-inset-top)`):
   - **Left:** On top-level destinations, displays the destination title (or Stedana wordmark on Home). On detail, form, and secondary pages, displays the existing context-aware **`← Back to …`** link (preserving URL filters, tab, page, and scroll position).
   - **Right:** Global **Search** icon button (opens the existing `/search` modal/view with immediate input focus) + **Tasks** icon button (navigates to `/tasks`, preserving the Home header Tasks shortcut everywhere on mobile).
2. **Fixed Bottom Tab Bar** (5 slots, `padding-bottom: env(safe-area-inset-bottom)`):
   - **Slot 1 (fixed):** `Home`
   - **Slots 2–4 (preference-driven):** The first 3 visible, capability-enabled destinations from the operator's saved `OPS-001` navigation order (default order: `Properties`, `Money`, `Maintenance`).
   - **Slot 5 (fixed):** `More` — opens a slide-up sheet listing:
     - Remaining visible destinations (e.g., `Owners`, `Tenants`, `Leasing`, `Providers`)
     - `Settings` (always accessible)
     - Hidden destinations under a secondary "Hidden destinations" disclosure (preserving the invariant that preferences never remove obligations)
     - Hosted session controls (Feedback, Sign out) when in hosted mode.
   - **Form-route behavior:** When the operator is inside a full-page create/edit form with a sticky bottom action bar, the bottom tab bar yields to the sticky form action bar (preventing stacked fixed bars from consuming vertical space, especially on landscape phones or when the virtual keyboard opens).

#### Tablet (`768px–1199px`)

- **Collapsible Icon Rail (`64px` collapsed, `220px` expanded):**
  - Displays destination icons with accessible `aria-label` and hover/focus tooltips when collapsed; clicking the rail toggle expands labels (`220px`) as an overlay on portrait (`768–1023px`) or docked column on landscape (`1024–1199px`).
  - Collapse/expand preference is stored in lightweight local UI state (`localStorage`), independent of server-persisted destination order.
  - Top bar keeps Search (`⌘K`) and Tasks readily accessible.

### D3. Dense Data Views & Adaptive Tables

Introduce a shared `<ResponsiveDataView>` primitive in `packages/ui` (backed by CSS display rules + semantic markup):

- **Mobile (`< 768px`):** Renders **adaptive cards** instead of cramped tables for all operational lists:
  - Properties, Owners, Tenants, Providers directories
  - Leasing list & rent schedules
  - Money: Rent expectations, Rent receipts, Expenses, Security deposits, Late fees queue, and Rent Expectation Late Fees panel
  - Maintenance issues, quotes, assignments, work journal
  - Tasks & Communications
  - Each card preserves the **D35 inline-disclosure contract** (the entire non-editable summary bar is a single `<button type="button">` toggling details beneath it; no nested inputs/links inside the summary bar) or direct navigation link for Home work queue rows.
  - Card anatomy: primary identifier/title, status badge (text + supporting color/icon), 2–3 high-signal key/value facts (amount due, due date, property/unit), and disclosure chevron.
- **Tablet (`768px–1199px`):** Renders **compact semantic `<table>`** with column-priority utility classes (`ui-col-primary`, `ui-col-secondary`, `ui-col-desktop`) so essential comparison columns fit cleanly without horizontal scrolling; secondary metadata moves into the expanded disclosure row or detail view.
- **Wide comparison matrices** (e.g., Money → Reports multi-column period breakdowns): retain a semantic `<table>` inside a labeled horizontal scroll region (`role="region"`, `tabIndex={0}`) with a sticky first column and edge scroll shadows.

### D4. Forms, Filter Sheets & Field Ergonomics

1. **Slide-Up Filter Sheets on Mobile (`< 768px`):**
   - Replace multi-row stacked filter bars with a single compact strip: quick search input (where applicable) + **`Filters (N)`** button + removable active-filter chips.
   - Tapping `Filters` opens an accessible `<BottomSheet>` (`role="dialog"`, `aria-modal="true"`, focus trap, Escape/backdrop close, focus restoration) containing all filter controls, `Clear filters`, and `Done` (filters continue applying automatically and updating URL params without adding history entries).
2. **Sticky Bottom Form Action Bar on Mobile (`< 768px`):**
   - Create/edit forms render their single bottom action row inside `<StickyActionBar>`: primary submit action first (full-width or prominent), secondary `Save and close` / `Discard…` controls, and compact autosave status (`Unsaved`, `Saving…`, `Draft saved`, `Save failed` + `Retry saving unfinished form`).
   - Uses `position: sticky; bottom: 0` inside the scroll container (rather than `position: fixed`) so it stays cleanly anchored above the iOS/Android virtual keyboard without occluding focused inputs.
3. **Touch Targets, Safe Areas & Typography:**
   - Set `<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">` in `index.html`.
   - Enforce **`>= 44×44px`** minimum tap target size for buttons, tabs, disclosure bars, checkboxes/radios, icon buttons, and pagination controls on `< 768px` and `@media (pointer: coarse)`.
   - Enforce **`>= 16px` (`1rem`)** font size on `<input>`, `<select>`, and `<textarea>` on mobile/coarse pointers to prevent iOS Safari auto-zoom on focus.
   - Ensure `.page-tabs` keeps horizontal single-row scrolling with `scroll-snap-type: x proximity`, `44px` tap height, and subtle fade cues on overflow.
4. **Camera-Direct Evidence Capture (Field Use):**
   - On file upload controls used in **Inspections**, **Maintenance work journals**, **Expenses**, and **Receipts**, present a mobile-friendly upload control alongside the standard file picker:
     - **Take photo** (`<input type="file" accept="image/*" capture="environment">`) shown on coarse-pointer/mobile devices, feeding the exact same upload handler, MIME/size validation, SHA-256 recovery metadata, and `FILE-001` / `STORAGE-001` endpoint.
     - **Choose file** (`<input type="file" accept="...">`) remains always available for gallery photos and PDFs.

### D5. Architectural Boundary: CSS-First + Narrow `useFormFactor()` Chrome Hook

`docs/ui/operator-experience.md` currently states *"Layout adapts by available width using CSS grid/flex and container-aware rules (not JavaScript viewport branching)"*. This design updates that rule to a strict, bounded contract:

- **CSS-first by default:** Grids, spacing, typography, touch targets, column priorities, card-vs-table display, and safe-area padding are driven by CSS media/container queries.
- **One centralized `useFormFactor()` hook in `packages/ui`:** Uses `window.matchMedia` against the 3 canonical breakpoints (`mobile` / `tablet` / `desktop`) **exclusively for structural chrome** that requires different DOM/ARIA behavior:
  - Mounting the mobile bottom tab bar + `More` sheet vs tablet collapsible rail vs desktop sidebar.
  - Mounting the mobile filter `<BottomSheet>` dialog vs inline filter bar.
- **Form-state preservation invariant:** Route outlets, domain views, React Hook Form instances, TanStack Query caches, and `useRecoverableForm` state MUST stay mounted at the same React tree position across breakpoint transitions (e.g., rotating a tablet between `768×1024` portrait and `1024×768` landscape must never unmount or reset an in-progress form or expanded disclosure).

---

## 3. Implementation Plan (6 Cohesive Slices)

### Slice 1 — Breakpoint Tokens, Safe-Area Foundations & `packages/ui` Primitives
- Add `viewport-fit=cover` in `application/apps/web/index.html`.
- Add breakpoint, touch-target (`--tap-min: 2.75rem`), safe-area, and z-index tokens in `application/packages/ui/src/tokens.css`.
- Implement shared primitives in `application/packages/ui/src/`:
  - `useFormFactor()` (`mobile` | `tablet` | `desktop` via `matchMedia`)
  - `<BottomSheet>` (accessible slide-up dialog with focus trap, Escape/backdrop dismiss, focus restore, `prefers-reduced-motion` support)
  - `<StickyActionBar>` (sticky form footer with safe-area padding)
  - `<FilterBarSheet>` (desktop/tablet inline bar; mobile chip strip + `<BottomSheet>`)
  - `<ResponsiveDataView>` (desktop/tablet semantic table with priority columns; mobile adaptive card list)
- Consolidate the 7 fragmented `@media` widths in `application/apps/web/src/style.css` onto the 3 canonical tiers (`< 768px`, `768px–1199px`, `>= 1200px`).
- Add component unit tests in `application/apps/web/component-tests/` verifying focus containment, form-state preservation on resize, and preference-to-tab mapping.

### Slice 2 — Responsive App Shell (Mobile Top/Bottom Nav & Tablet Collapsible Rail)
- Refactor `application/apps/web/src/app/shell.tsx` to use `useFormFactor()` for shell chrome while keeping `<Outlet />` at a stable tree position across all form factors.
- Implement Mobile 52px Top Bar (context-aware `← Back` or page title + Search icon + Tasks icon) and Fixed Bottom Tab Bar (`Home` + next 3 visible operator-ordered destinations + `More` `<BottomSheet>`).
- Implement Tablet Collapsible Icon Rail (`64px` / `220px`) with accessible tooltips and expand toggle.
- Optimize Global Search (`application/apps/web/src/shared/search.tsx`) for mobile full-screen/sheet presentation with `16px` input font size.
- Ensure bottom tab bar automatically hides/yields on dedicated full-page form routes with `<StickyActionBar>`.

### Slice 3 — Home, Directories & Contextual Workspaces
- **Home (`src/shared/home.tsx`):** Clean single-column vertical stacking on mobile (`Needs action` / `Waiting` / `Upcoming` tabs, Money snapshot cards, Appointments, Coverage, Vacancies); balanced 2-column layout on tablet without fixed-height clipping.
- **Directories (`src/shared/context-reads.tsx`, `src/workflows/identity.tsx`, `src/workflows/providers.tsx`):** Convert Properties, Owners, Tenants, and Providers lists to `<ResponsiveDataView>` cards on mobile and prioritized tables on tablet; wrap directory filters in `<FilterBarSheet>`.
- **Property & Owner Workspaces:** Polish `.page-tabs` horizontal scroll + `44px` touch height, header metadata wrapping, and overview summary grids on mobile and tablet.

### Slice 4 — Money, Late Fees & Reports Adaptive Views
- Convert Rent expectations, Rent receipts, Prepaid checks, Expenses, Security deposits, and Late fees (`src/workflows/money.tsx`, `src/workflows/late-fees.tsx`) to `<ResponsiveDataView>` cards on mobile (preserving D35 summary-bar disclosures and `ExpectationLateFeesPanel`) and prioritized tables on tablet.
- Wrap Money queue/ledger filters in `<FilterBarSheet>`.
- Upgrade **Money → Reports** tables with sticky first column, labeled horizontal scroll region, and overflow fade indicators on narrow viewports.
- Ensure Rent receipt, Expense, Deposit settlement, and Late fee policy/waiver forms use `<StickyActionBar>` and `16px` numeric/decimal inputs (`inputMode="decimal"`).

### Slice 5 — Leasing, Inspections, Maintenance, Tasks & Field Ergonomics
- Convert Leasing (`src/workflows/leasing.tsx`), Inspections (`src/workflows/inspections.tsx`), Maintenance (`src/workflows/work.tsx`), Tasks, and Communications lists to `<ResponsiveDataView>` + `<FilterBarSheet>`.
- Add `<StickyActionBar>` to Lease, Inspection, Maintenance issue/quote/journal, Task, and Communication forms.
- Add mobile/coarse-pointer **Take photo** (`capture="environment"`) option alongside **Choose file** on Inspections, Maintenance work journals, Expenses, and Receipts evidence uploaders, reusing the exact `FILE-001` / `STORAGE-001` pipeline.
- Verify confirmation dialogs and D35 inline disclosures on mobile (`320px–390px`) for zero clipping and `>= 44px` tap targets.

### Slice 6 — Automated Device-Matrix Acceptance, WCAG 2.2 AA Audit & Docs
- Add Playwright responsive suite (`application/apps/web/tests/responsive-mobile-tablet.spec.ts`) covering the full device matrix (Section 4).
- Update [operator-experience.md](../ui/operator-experience.md), [frontend-architecture.md](../ui/frontend-architecture.md), and [manual/](../../manual/README.md) with the finalized mobile/tablet navigation, `useFormFactor()` boundary, and field-use guidance.

---

## 4. Validation & Test Matrix

| Area | Viewports / Conditions | Assertions |
| --- | --- | --- |
| **Zero horizontal overflow** | `320×568`, `360×800`, `390×844`, `768×1024`, `1024×768`, `1440×900` | `document.documentElement.scrollWidth <= window.innerWidth` across Home, Properties, Property Detail, Owners, Tenants, Leasing, Money (all tabs + Reports), Maintenance, Providers, Tasks, Settings |
| **Touch target sizing** | `390×844` (coarse), `768×1024` (coarse) | Primary buttons, bottom tabs, top bar icons, `.page-tabs`, D35 disclosure bars, and filter controls have `height >= 44px` and `width >= 44px` (except inline prose links) |
| **Navigation & preferences** | `390×844`, `768×1024`, `1440×900` | Bottom bar shows `Home` + first 3 visible destinations from saved order + `More`; reordering in Settings immediately updates bottom bar; hidden destinations remain reachable in `More`; tablet rail collapses/expands cleanly |
| **Filter sheets & URL state** | `390×844` | Opening `Filters` sheet traps focus, updates URL params without pushing history, shows active filter count/chips, and restores focus to trigger on close |
| **Form state across rotation** | `768×1024` ↔ `1024×768`, `390×844` ↔ `844×390` | Unsaved form input, dirty state, and open D35 disclosures persist intact across viewport resize/orientation changes |
| **Sticky form actions & recovery** | `390×844` | `<StickyActionBar>` remains visible while scrolling long forms; submit, `Save and close`, autosave status, and `OPS-001` recovery work identically to desktop |
| **Field photo capture** | `390×844` | Evidence uploaders in Inspections, Maintenance, and Expenses render `capture="environment"` camera option alongside standard file picker and upload through `POST /api/files` |
| **Accessibility (WCAG 2.2 AA)** | `320px` reflow, `390×844`, `768×1024`, `1440×900`, Light & Dark themes | Automated axe-core checks pass with 0 serious/critical violations; 200% zoom reflow passes; keyboard navigation and focus restoration verified on `More` and `Filters` sheets |
| **Frontend lint/type/build gates** | CI / local | `npm run lint`, `npm run format:check`, `npm run typecheck`, `npm run package:web` all pass cleanly |

---

## 5. Key Risks & Mitigations

1. **iOS Safari `100vh` & virtual keyboard overlap:** Use `100dvh` with `100vh` fallback and `position: sticky` (not `fixed`) for `<StickyActionBar>` so the soft keyboard never covers submit buttons or focused inputs.
2. **iOS Safari auto-zoom on inputs `< 16px`:** Enforce `font-size: max(1rem, var(--type-body))` on form inputs/selects/textareas at `< 768px` and `@media (pointer: coarse)`.
3. **Unmounting active forms on tablet rotation (`768px` ↔ `1024px`):** Keep `<Outlet />` in a single stable wrapper inside `shell.tsx`; only swap outer navigation chrome.
4. **Short landscape phone viewports (`844×390`):** Hide the bottom tab bar on form routes with `<StickyActionBar>` and cap `<BottomSheet>` max-height to `85dvh` with internal scroll.
