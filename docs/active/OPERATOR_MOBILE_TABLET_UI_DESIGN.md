# Operator Mobile & Tablet UI Design (`UI-MOBILE-001`)

- **Status:** Complete — Slices 1–6 implemented, verified, and review-approved with zero regressions; see [Checkpoint](OPERATOR_MOBILE_TABLET_UI_CHECKPOINT.md) · Follow-up polish: [UI-MOBILE-002](OPERATOR_MOBILE_UX_POLISH_DESIGN.md)
- **Date:** 2026-12-25
- **Owning docs:** [Operator experience](../ui/operator-experience.md) · [Frontend architecture](../ui/frontend-architecture.md) · [Product brief](../PRODUCT_BRIEF.md) · [Feature backlog](../FEATURE_BACKLOG.md) · [Active index](README.md) · [Checkpoint](OPERATOR_MOBILE_TABLET_UI_CHECKPOINT.md)

## 1. Goal & Scope

Deliver a first-class mobile and tablet experience for the **Operator web application** with **100% feature parity** with desktop/laptop workflows, while adapting layout, navigation, data presentation, and form ergonomics to each form factor.

### In scope

- **Operator web app (`application/apps/web`)** across mobile (`< 768px`), tablet (`768px–1199px`), and desktop (`>= 1200px`).
- **Shared responsive primitives in `application/packages/ui`** (`useFormFactor`, `BottomSheet`, `StickyActionBar`, `FilterBarSheet`, `ResponsiveTable`, and mobile-ready `DisclosureRow` upgrades) built cleanly so upcoming **Tenant (`PORTAL-001`)** and **Owner (`PORTAL-002`)** portals inherit the same mobile/tablet foundations without reimplementation.
- **Zero backend or domain-contract changes**: all workflows continue using the existing OpenAPI contracts (`@epm/contracts`), TanStack Query caches, React Hook Form state, and `OPS-001` recovery/idempotency pipeline.

### Out of scope

- **Hosted Admin portal** (`src/admin`): remains desktop/laptop only.
- **Native mobile apps (iOS/Android)** and **offline-first PWA write queues / background sync**.
- **Two-pane tablet master-detail split views** (deferred; may be added later per view without changing the shell architecture).
- **Installable PWA manifest/service worker** (deferred; standard mobile browser with safe-area support first).

---

## 2. Confirmed Design Decisions

### D1. Canonical 3-Tier Breakpoint System & Unified Units

The current stylesheet (`application/apps/web/src/style.css`) mixes seven `px` widths (`639px`, `640px`, `720px`, `767px`, `800px`, `1024px`, `1199px`), two `rem` queries (`40rem`, `48rem` at lines `282`, `912`), and a height-coupled query (`min-width: 768px and min-height: 650px` at line `356`). Under 200% root font-size zoom (`acceptance.spec.ts:62-68`), `rem` queries and `px` `matchMedia` queries diverge.

Standardize **all CSS `@media` layout breakpoints and `useFormFactor()` `window.matchMedia` queries onto identical `px` viewport units** across three canonical tiers:

| Tier | Canonical query | Primary shell | Lists & tables | Forms & filters |
| --- | --- | --- | --- | --- |
| **Mobile** | `(max-width: 767px)` (verified down to `320px`) | 52px sticky top bar + fixed bottom tab bar (4 pinned + `More` sheet) | Mobile-optimized `DisclosureRow` cards (zero horizontal page scroll); `<ResponsiveTable>` for the 9 actual `<table>` views | `<FilterBarSheet>` single-form slide-up filter sheet; `<StickyActionBar>` (static fallback on short/zoomed viewports) |
| **Tablet** | `(min-width: 768px) and (max-width: 1199px)` | Collapsible icon rail (`64px` collapsed / `220px` expanded overlay at `768–1023px`, docked at `1024–1199px`) + compact top bar | Compact `DisclosureRow` rows + prioritized `<ResponsiveTable>` columns | Inline wrap-safe filter bar; 2-column form grids where space allows |
| **Desktop** | `(min-width: 1200px)` | Existing full slim sidebar | Existing full multi-column tables and `DisclosureList` rows | Existing inline filter bars and bottom form action row |

- **200% text-zoom contract (`html { font-size: 200% }`):** Because CSS and `useFormFactor()` share `px` viewport breakpoints, structural chrome and layout CSS never split or mismatch under 200% root font-size scaling. Fixed/sticky chrome heights use bounded `rem`/flex sizing and automatically degrade `<StickyActionBar>` to static document flow when viewport height is tight (see D4.2).

---

### D2. Mobile & Tablet Navigation, Back-Link Ownership & Hosted Chrome

#### D2.1 Mobile Top Bar (`< 768px`) — Brand, Search, Unfinished Forms, Tasks

Render a single-row **52px sticky Mobile Top Bar** (`padding-top: env(safe-area-inset-top)`) across **all** operator routes:

- **Left:** Always renders `StedanaBrand` (`img.workspace-brand`) linking to `/home`, preserving brand visibility on every route including `/settings/navigation` (`shell.spec.ts:86-109`).
- **Right (compact icon buttons, `>= 44×44px`):**
  1. **Search** (`#search-entry` → `/search`, opens with immediate query focus).
  2. **Unfinished forms** (visible in the top bar whenever `unfinishedCount > 0`, showing the live `.record-pill` count badge and linking to `/settings/recovery`; always reachable in `More` even when `0`).
  3. **Tasks** (links to `/tasks`, carrying the Home header shortcut everywhere on mobile).

#### D2.2 Single Context-Aware Back-Link Ownership (No Duplication)

`docs/ui/operator-experience.md:20` requires **exactly one** context-aware **`← Back to …`** link above the main heading, with route-specific fallbacks, `data-restore-record-focus` scroll/focus restoration, and `RecoveryNavigation` unsaved-form guards.

- **Decision:** Keep the single context-aware **`← Back to …`** link (`ParentBackLink`, `DirectoryParentReturn`, `ContextNavigator`, `HomeReturn`) **inside `#workspace-content` right above the page heading** on all form factors.
- The 52px Mobile Top Bar **never** renders a duplicate back link. This guarantees zero duplicated back controls, preserves every page-owned fallback and `RecoveryNavigation` unsaved-draft guard, keeps the Stedana wordmark visible everywhere, and avoids crowding on `320px` viewports.

#### D2.3 Fixed Bottom Tab Bar & Preference Ordering

Fixed 5-slot bottom tab bar (`padding-bottom: env(safe-area-inset-bottom)`):

- **Slot 1 (fixed):** `Home`
- **Slots 2–4 (deterministic preference rule — resolves `destinations.ts` default order):**
  - `destinations.ts` keeps its existing desktop `defaultOrder` (`home, properties, owners, renters, leasing, money, maintenance, providers, settings`) unchanged so desktop users and desktop tests experience zero regressions.
  - Define `MOBILE_DEFAULT_PINNED_IDS = ["properties", "money", "maintenance"] as const`.
  - **When `destinationOrder` matches `defaultOrder` (not reordered by the operator):** Slots 2–4 select the first 3 visible, capability-enabled destinations from `MOBILE_DEFAULT_PINNED_IDS` (backfilling from remaining `defaultOrder` if any of the 3 is hidden/unavailable). This gives **`Home`, `Properties`, `Money`, `Maintenance`** out of the box.
  - **When the operator has customized `destinationOrder` in Settings → Navigation:** Slots 2–4 select the first 3 visible, capability-enabled non-`home`/non-`settings` destinations from their saved `destinationOrder`.
  - Document this rule directly in Settings → Navigation copy.
  - Fix/avoid mirroring the pre-existing `"/renters"` vs `"/tenants"` route typo (`shell.tsx:591` vs `destinations.ts:19`) in all new route-matching helpers.
- **Slot 5 (fixed):** `More` — opens an accessible `<BottomSheet>` containing:
  1. Remaining visible destinations (e.g., `Owners`, `Tenants`, `Leasing`, `Providers`)
  2. `Settings` and `Unfinished forms` (with live `unfinishedCount` badge)
  3. Hidden destinations under a secondary `"Hidden destinations"` disclosure (preferences never remove obligations)
  4. Hosted external links (`Send feedback`, `Request invite` when configured in `useFeedbackAvailability()`) — Slice 2 explicitly updates `shell.spec.ts:36-45` to open `More` on `390×844` (and also verify desktop sidebar visibility) so the test contract matches the mobile chrome intentionally.
  5. Workspace & backup status footer (hosted managed-backup notice or local backup status with timestamp; if local `backup.data.needsAttention` or `backup.isError`, show a warning dot on the `More` tab plus a non-sticky warning banner under the top bar so backup attention is never concealed).
  6. Hosted session summary & Sign-out controls via `HostedSessionActionsContext` (see D2.4).

#### D2.4 Full-Page Form Bottom-Bar Yielding (Ref-Counted Context, Not Pathname Heuristics)

Because create/edit forms mount via `?workflow=...` on directory routes and short forms also render inside `<DisclosureRow>` expansions, pathname heuristics cannot distinguish full-page forms from inline expansions.

- Introduce `MobileFormChromeContext` in `shell.tsx` exposing a ref-counted `registerFullPageForm(): () => void`.
- Only `<StickyActionBar scope="page" />` (used by dedicated full-page create/edit forms, **never** inline `DisclosureRow` forms) registers on mount and unregisters on unmount or upon transitioning to `SavedCommand` / committed state.
- While `fullPageFormCount > 0` on `< 768px`, the fixed bottom tab bar hides so it never stacks underneath `<StickyActionBar>`. Inline `DisclosureRow` forms leave the bottom tab bar visible so the operator is never trapped.

#### D2.5 Hosted Chrome (`ManagedSecurity` / `SessionGate`) & Banner Stacking Budget

Today `ManagedSecurity` (`managed-security.tsx:640-690`) and `SessionGate` (`hosted-session.tsx:167-189`) render `<header className="hosted-session-banner">` **outside** `ApplicationShell`.

- **Context bridge:** Introduce `HostedSessionActionsContext` provided by both `ManagedSecurity` and `SessionGate` wrapping `children` (`ApplicationShell`), exposing:
  - `mode: "managed" | "demo"`
  - `workspaceHost`, `readOnly`, `demoExpiresAt?`, `supportContact?`
  - `busy`, `pendingSignOut`
  - `requestSignOut(scope: "current" | "all")` — invokes the **existing** `setConfirmation({ selection })` in `ManagedSecurity` or `signOut(allDevices)` in `SessionGate`. Revocation logic and confirmation dialogs remain **100% owned** by `ManagedSecurity` / `SessionGate` (zero duplicated security logic).
- **Mobile collapse (`< 768px`):** On `< 768px`, CSS collapses the routine workspace-label and sign-out button row inside `.hosted-session-banner`, leaving `.hosted-session-banner` completely invisible unless an **active urgent notice** is present (`renewal`, `fallback`, `message`, `pending` sign-out, or read-only/demo-expiry alert). Routine session details and both `Sign out this device` / `Sign out all devices` buttons render inside the `More` sheet via `HostedSessionActionsContext`.
- **Vertical stacking budget (`< 768px`):**
  1. **Sticky (52px max):** Mobile Top Bar (`StedanaBrand`, Search, Unfinished-forms badge if `> 0`, Tasks).
  2. **Non-sticky (scrolls with content above `#workspace-content`):** Urgent `.hosted-session-status` notices, `HostedMaintenanceBanner`, `CapacityDraftReturn`, `workspace-degraded-banner`, and local backup-attention notice (if any). Keeping banners non-sticky prevents stacked headers from permanently consuming viewport height on `390×844` or `844×390` screens.

#### D2.6 Tablet Navigation (`768px–1199px`)

- **Collapsible Icon Rail:** `64px` icon-only rail (accessible `aria-label` + focus/hover tooltip) with an explicit expand/collapse toggle (`aria-expanded`).
  - At `768px–1023px` (portrait tablet): expanding opens a `220px` overlay rail with backdrop dismiss so page content is not crushed.
  - At `1024px–1199px` (landscape tablet): expanding docks a `220px` sidebar column alongside content.
  - Collapse/expand preference persists in local UI storage (`epm.tablet.rail.expanded` in `localStorage`), independent of server-persisted destination order.
- Desktop `.workspace-toolbar` (`Search`, `Unfinished forms` + count, `HomeReturn`) remains visible in a compact single row on tablet.

---

### D3. Dense Data Views: Upgrade `DisclosureRow` + Targeted `<ResponsiveTable>`

Codebase inspection confirms that directories and operational queues (Properties, Owners, Tenants, Providers, Leasing, Money queues, Maintenance, Tasks, Communications) **already render `<DisclosureList>` / `<DisclosureRow>`** (`packages/ui/src/disclosure.tsx`), which owns D35 lazy mounting, dirty-panel retention, unique panel IDs, and collapse focus restoration. Only **9 detail/comparison/report surfaces** render HTML `<table>` elements.

Instead of wrapping `DisclosureList` in a second table/card abstraction, deliver **two focused, KISS primitives** in `packages/ui`:

1. **Mobile-first `DisclosureRow` / `.ui-summary` upgrade (`packages/ui/src/disclosure.tsx` + `components.css`):**
   - Preserve 100% of D35 behavior (single `<button type="button">` summary bar, lazy-mounted dirty panels, collapse focus restoration, zero nested inputs/links in summary bar).
   - On `< 768px`, switch `.ui-summary` to a structured vertical card grid: primary `<strong>` title + urgent/status pill on row 1, `.ui-summary-text` metadata wrapping cleanly on row 2, `.ui-summary-badges` wrapping cleanly on row 3, chevron right-aligned with `>= 44×44px` tap height and clear visual card separation (`border`, `radius`, spacing).
   - On `768px–1199px`, keep compact multi-column flex/grid summary rows without clipping or awkward truncation.
2. **Targeted `<ResponsiveTable>` primitive (`packages/ui/src/responsive-table.tsx`):**
   - Wraps genuine semantic `<table>` elements in a labeled horizontal scroll region (`role="region"`, `aria-label`, `tabIndex={0}`) with sticky first column (`position: sticky; left: 0`), subtle edge-overflow shadow cues, and optional column-priority utility classes (`ui-col-primary`, `ui-col-secondary`, `ui-col-desktop`) or opt-in mobile stacked rows for simple 3-column comparison tables.
   - Applied specifically to the **9 actual `<table>` surfaces** (and reused by future `PORTAL-001` / `PORTAL-002` tables):
     1. `workflows/money-reporting.tsx` (Income & expenses / Security deposits reports)
     2. `workflows/money-outstanding-balances.tsx` (Outstanding balances report)
     3. `workflows/quote-context.tsx` (Maintenance quote comparison)
     4. `workflows/concern-context.tsx` (Owner concern context)
     5. `workflows/expense-detail.tsx` (Expense allocation & refund tables)
     6. `workflows/rent-receipt-detail.tsx` (Rent receipt allocations)
     7. `workflows/rent-context.tsx` (Rent period ledger breakdown)
     8. `workflows/inspection-summary.tsx` (Move-in / move-out inspection comparison)
     9. `workflows/command.tsx` (Deposit settlement approval diff table)

---

### D4. Forms, Filter Sheets & Field Evidence Ergonomics

#### D4.1 `<FilterBarSheet>` — Preserving `DynamicFilterForm`'s Single-Form `FormData` Contract

Directories and queues use uncontrolled inputs inside a single `<DynamicFilterForm>` (`src/shared/dynamic-filter-form.tsx`) whose `onChange` calls `form.requestSubmit()` and reads **all** sibling inputs via `new FormData(form)` and `filterFormData(form)` (`input[data-filter-instant]`).

- **Single-form DOM contract:** `<FilterBarSheet>` renders **inside** a single `<DynamicFilterForm>` (never portaling secondary filters outside `<form>`, and never unmounting sheet filter inputs when closed).
  - **Desktop / Tablet (`>= 768px`):** Renders all filter controls inline identically to today.
  - **Mobile (`< 768px`):** Renders a compact strip inside the `<form>` containing the primary quick-search input (if present), **`Filters (N)`** toggle button (showing count of active secondary filters), and removable active-filter chips. Secondary filter controls stay mounted inside a sibling sheet container within the **same `<form>`**:
    - When closed: visually hidden (`display: none` / `inert` — inputs remain connected to `<form>` so `new FormData(form)`, `input[data-filter-instant]`, and `key={navigation.reset}` include every sibling filter intact!).
    - When open: presented as a fixed bottom-sheet overlay (`role="dialog"`, `aria-modal="true"`, backdrop, focus trap, Escape dismiss, focus restore to the `Filters` button) with **`Clear filters`** and **`Done`**.
- **Validation & Reset behavior:**
  - `DynamicFilterForm` exposes its validation error state (`filterError(form)` — invalid UUID or inverted date range) to `<FilterBarSheet>`.
  - Tapping **`Done`** triggers immediate form submission/validation and **refuses to close** if `filterError(form)` is non-empty, moving focus to the `role="alert"` message inside the sheet.
  - Tapping **`Clear filters`** calls the form's existing `onReset` / URL clear flow, atomically resetting both strip and sheet controls and URL params.

#### D4.2 `<StickyActionBar>` — Recovery States, Short Viewports & Focus Not Obscured

In `command.tsx:2378-2460`, `.command-form-actions` renders only when `!locked`, while `Retry same submission` (`outcome_unknown`) and `Current source review` (`409` conflict) render **outside** `<form>`.

- **State rules:**
  - `<StickyActionBar scope="page">` wraps `.command-form-actions` **only** when `!locked` and `state.draft !== "conflicted"` and `!review`.
  - When `locked` (`submitting`, `committed`, `outcome_unknown`) or when `state.draft === "conflicted"` / `review` is active, `<StickyActionBar>` is either unmounted (matching `!locked`) or rendered in **static normal flow** so `Retry same submission` and `Current source review` are never obscured or visually disconnected from their actions.
- **Short viewport & 200% zoom degradation (WCAG 2.2 SC 2.4.11):**
  - Uses `position: sticky; bottom: 0` inside the scroll container (not `position: fixed`) with `padding-bottom: max(0.75rem, env(safe-area-inset-bottom))`.
  - Automatically falls back to `position: static` under `@media (max-height: 520px)` (landscape phones like `844×390`, short `320×568` viewports, or virtual-keyboard-compressed viewports) AND when `html` text zoom causes the bar to exceed `25%` of viewport height (`max-height` / `ResizeObserver` guard).
- **Scroll-padding invariant:** Set `scroll-padding-top` (matching the 52px top bar + safe area + 12px buffer) and `scroll-padding-bottom` (matching the bottom tab bar or sticky action bar + safe area + 12px buffer) on `html` and `#workspace-content` so keyboard focus, `#workspace-content` route-change focus (`shell.tsx:621-624`), and error-summary anchor jumps never land behind sticky bars.

#### D4.3 Touch Targets, Safe Areas & Input Typography

- Add `viewport-fit=cover` to `<meta name="viewport">` in `application/apps/web/index.html`.
- Enforce **`>= 44×44px`** touch targets on `< 768px` and `@media (pointer: coarse)` for buttons, bottom tabs, top bar icons, `.page-tabs`, D35 disclosure bars, and filter triggers.
  - **Checkboxes & radios:** Expand the wrapping `<label>` hit area to `min-height: 44px; display: inline-flex; align-items: center; gap: 0.625rem` rather than distorting native `<input type="checkbox|radio">` boxes.
  - **Explicit WCAG 2.2 SC 2.5.8 exceptions:** Inline prose links and compact inline links inside table cells retain natural text height.
- Enforce `font-size: max(1rem, var(--type-body))` (`>= 16px`) on `<input>`, `<select>`, and `<textarea>` at `< 768px` / `@media (pointer: coarse)` to prevent iOS Safari focus zoom, and apply `inputMode="decimal"` on monetary inputs.

#### D4.4 Shared Evidence & Camera Capture, OPS-001 Recovery & HEIC Fallback

`inspection-evidence.tsx:397-410` already implements `"Take a photo"` (`accept="image/*" capture="environment"`) alongside `"Evidence files"`, while `command.tsx:1989` (used by Maintenance, Expenses, Receipts, Concerns, Leasing) and `intake.source.import` (`command.tsx:2054-2120`) currently render only a plain `<input type="file">`.

1. **Extract shared `<EvidenceFilePicker>`:** Consolidate the dual picker from `inspection-evidence.tsx` into a shared component (`src/shared/evidence-file-picker.tsx`) exposing **Choose file** (`accept` matching `upload-validation.ts`) plus **Take a photo** (`accept="image/*" capture="environment"` on coarse pointers / mobile, or cleanly accessible alongside Choose file) and wire it across:
   - `inspection-evidence.tsx` (Inspections)
   - `command.tsx` evidence workflows (Maintenance work journals/issues, Expenses, Receipts, Owner concerns, Leasing documents, and `intake.source.import` where file upload applies).
2. **OPS-001 ephemeral camera-photo recovery rule:**
   - Because mobile browser camera captures (`capture="environment"`) are ephemeral temporary blobs not saved to the device photo library, resuming an OPS-001 draft that recorded `{ originalName, mediaType, sizeBytes, contentSha256 }` would otherwise dead-end the operator.
   - Distinguish the two recovery states strictly:
     - **Saved incomplete form (`draft`, never dispatched):** Show a concise mobile hint near **Take a photo** (*"Camera photos are not saved in unfinished drafts; if you leave before submitting, retake or choose from your photo library."*), and when resuming a draft with saved file metadata, provide an explicit **"Clear saved file and choose another"** button that clears `originalName` / `mediaType` / `sizeBytes` / `contentSha256` while preserving all other entered fields (notes, dates, amounts).
     - **`outcome_unknown` (dispatched attempt with uncertain response):** Retain strict byte-exact SHA-256 verification before replaying the original idempotency key (never weaken duplicate protection). Explain clearly: if the original photo came from the camera and cannot be reselected, check the owning record to confirm whether the upload committed; if not, use **Discard & start new upload** (creating a fresh idempotency key).
3. **HEIC / non-previewable image fallback:**
   - `upload-validation.ts:83` permits `image/heic` / `image/heif`, but `inspection-evidence.tsx:13, :141` currently returns `null` for image types outside `jpeg|png|gif|webp|avif`.
   - Update `InspectionPhoto` (and shared file preview rows) so non-previewable uploaded images (`image/heic`, `image/heif`, etc.) render a clear labeled fallback (*"HEIC photo — browser preview unavailable"*) with an accessible **Open / Download photo** link (`/api/files/${file.id}/content`) instead of disappearing silently.

---

### D5. Architectural Boundary: CSS-First + Narrow `useFormFactor()` Chrome Hook

Update `docs/ui/operator-experience.md` to codify:

- **CSS-first by default:** Grids, spacing, typography, touch targets, `DisclosureRow` card stacking, `<ResponsiveTable>` columns, and safe-area padding are driven by CSS media/container queries using `px` viewport units.
- **One centralized `useFormFactor()` hook in `packages/ui`:** Uses `window.matchMedia` with the exact same `px` breakpoints (`(max-width: 767px)`, `(min-width: 768px) and (max-width: 1199px)`, `(min-width: 1200px)`) **strictly for structural chrome** that needs distinct DOM/ARIA trees (mobile top/bottom nav + `More` sheet vs tablet collapsible rail vs desktop sidebar; mobile `<FilterBarSheet>` dialog semantics).
- **Mounted-state invariant:** `<Outlet />`, domain components, React Hook Form instances, TanStack Query caches, `DisclosureRow` dirty panels, and `useRecoverableForm` state MUST remain mounted at the same React tree position across breakpoint and orientation changes.

---

## 3. Implementation Plan (6 Cohesive Slices)

### Slice 1 — Unified Breakpoint Tokens, Safe-Area Foundations & `packages/ui` Primitives
- Add `viewport-fit=cover` in `application/apps/web/index.html`.
- Add breakpoint, touch-target (`--tap-min: 2.75rem`), safe-area, sticky bar height, and `scroll-padding-*` tokens in `application/packages/ui/src/tokens.css`.
- Implement/upgrade shared primitives in `application/packages/ui/src/`:
  - `useFormFactor()` (`mobile` | `tablet` | `desktop` via `px` `matchMedia`)
  - `<BottomSheet>` (accessible slide-up dialog with focus trap, Escape/backdrop dismiss, focus restore, `85dvh` max-height, `prefers-reduced-motion`)
  - `<StickyActionBar>` (`position: sticky` with short-viewport `@media (max-height: 520px)` and zoom-height static fallback, plus `scope="page"` ref-counter hook)
  - `<FilterBarSheet>` (single-`<DynamicFilterForm>` mounted-children model, active chip strip, error-preserving `Done` and atomic `Clear filters`)
  - `<ResponsiveTable>` (labeled scroll region, sticky first column, overflow shadows, column-priority classes)
  - `DisclosureRow` / `.ui-summary` mobile card layout + `>= 44px` tap targets in `disclosure.tsx` & `components.css`
- Consolidate all fragmented `@media` rules in `application/apps/web/src/style.css` (replacing `48rem`, `40rem`, `639px`, `640px`, `720px`, `800px`, `1024px`, and height-coupled `min-height: 650px`) onto the 3 canonical `px` tiers.
- Add component tests in `application/apps/web/component-tests/` covering `BottomSheet` focus containment, `FilterBarSheet` `FormData` preservation and validation, `StickyActionBar` short-viewport fallback, and form-state preservation across resize.

### Slice 2 — Responsive App Shell, Hosted Chrome Bridge & Mobile Search
- Add `HostedSessionActionsContext` in `managed-security.tsx` and `hosted-session.tsx`; collapse routine `.hosted-session-banner` controls on `< 768px` while keeping active urgent notices visible and confirmation/revocation logic owned by `ManagedSecurity`/`SessionGate`.
- Refactor `application/apps/web/src/app/shell.tsx` to render:
  - Mobile 52px sticky top bar (`StedanaBrand`, Search, Unfinished-forms badge when `> 0`, Tasks) — keeping context-aware `← Back to …` single-owned inside `#workspace-content`.
  - Mobile fixed bottom tab bar (`Home` + deterministic Slots 2–4 rule + `More` `<BottomSheet>` with remaining/hidden destinations, `Settings`, `Unfinished forms`, `Send feedback` / `Request invite`, local/hosted backup status, and hosted Sign-out controls).
  - `MobileFormChromeContext` ref counter so bottom tab bar hides only when a full-page `<StickyActionBar scope="page">` is active.
  - Tablet collapsible icon rail (`64px` collapsed; `220px` overlay at `768–1023px`, docked at `1024–1199px`, persisted in `localStorage`).
  - Stable `<Outlet />` mount position across all form factors + non-sticky banner stacking order.
- Update Settings → Navigation (`src/app/preferences.tsx`) help text to explain mobile bottom-bar ordering, and fix the `"/renters"` vs `"/tenants"` route check mismatch in `shell.tsx:591`.
- Optimize Global Search (`src/shared/search.tsx`) for mobile layout + `16px` input font size.
- Update `application/apps/web/tests/shell.spec.ts` to verify feedback/invite links in mobile `More` sheet + desktop sidebar while keeping `img.workspace-brand:visible` count `1` on all routes.

### Slice 3 — Home, Directories & Contextual Workspaces
- **Home (`src/shared/home.tsx`, `src/shared/home-collection-page.tsx`, `src/shared/home-inventory-page.tsx`):** Clean vertical stacking on mobile (`Needs action` / `Waiting` / `Upcoming`, Money snapshot, Appointments, Coverage, Vacancies); balanced 2-column tablet layout without fixed-height clipping.
- **Directories (`src/shared/context-reads.tsx`, `src/workflows/tenant-directory.tsx`, `src/workflows/identity.tsx`, `src/workflows/providers.tsx`):** Polish mobile `DisclosureRow` cards, wrap directory filters in `<FilterBarSheet>`, and ensure `44px` checkbox/radio label hit areas.
- **Property & Owner Workspaces (`src/shared/context-reads.tsx`, `src/workflows/portfolio.tsx`, `src/workflows/portfolio-status.tsx`, `src/workflows/concern-context.tsx`):** Polish `.page-tabs` horizontal scroll + `44px` tap height, header wrapping, overview grids, and `<ResponsiveTable>` on `concern-context.tsx`.

### Slice 4 — Money, Late Fees & Reports Adaptive Views
- **Money queues & ledgers (`src/workflows/money.tsx`, `src/workflows/money-records.tsx`, `src/workflows/deposit-queue.tsx`, `src/workflows/late-fees.tsx`):** Polish mobile `DisclosureRow` cards (including `ExpectationLateFeesPanel` and `LeaseLevelWaiverPanel`) and wrap queue filters in `<FilterBarSheet>`.
- **Money detail & report tables (`src/workflows/money-reporting.tsx`, `src/workflows/money-outstanding-balances.tsx`, `src/workflows/expense-detail.tsx`, `src/workflows/rent-receipt-detail.tsx`, `src/workflows/rent-context.tsx`):** Apply `<ResponsiveTable>` with sticky first column, labeled scroll region, and column priorities.
- **Money forms (`src/workflows/command.tsx`, `src/workflows/late-fees.tsx`):** Wire `<StickyActionBar scope="page">` (respecting locked/`outcome_unknown`/conflict rules), `<ResponsiveTable>` on the settlement approval diff table (`command.tsx:2424`), and `16px` + `inputMode="decimal"` numeric fields.

### Slice 5 — Leasing, Inspections, Maintenance, Tasks & Shared Field Evidence Picker
- **Operational queues & detail tables (`src/workflows/leasing.tsx`, `src/workflows/inspections.tsx`, `src/workflows/inspection-summary.tsx`, `src/workflows/work.tsx`, `src/workflows/work-records.tsx`, `src/workflows/work-journal.tsx`, `src/workflows/quote-context.tsx`):** Polish mobile `DisclosureRow` cards, wrap filters in `<FilterBarSheet>`, and apply `<ResponsiveTable>` to `inspection-summary.tsx` and `quote-context.tsx`.
- **Shared `<EvidenceFilePicker>` (`src/shared/evidence-file-picker.tsx`):** Extract from `inspection-evidence.tsx` and wire across Inspections, Maintenance, Expenses, Receipts, Concerns, Leasing, and `intake.source.import` (`command.tsx:1977-2120`), adding the OPS-001 ephemeral camera-photo clear/replace draft action (while preserving byte-exact SHA-256 verification on `outcome_unknown` replay) and explicit non-previewable HEIC fallback card/link in `InspectionPhoto`.
- **Forms & dialogs:** Wire `<StickyActionBar scope="page">` on full-page Lease, Inspection, Maintenance, Task, and Communication forms; verify confirmation dialogs fit cleanly on `320px–390px`.

### Slice 6 — Automated Device-Matrix Acceptance, WCAG 2.2 AA Audit & Documentation
- Add Playwright responsive acceptance suite (`application/apps/web/tests/responsive-mobile-tablet.spec.ts`) covering the full matrix in Section 4.
- Verify existing `tests/shell.spec.ts`, `tests/acceptance.spec.ts`, and `tests-hosted/operator-smoke.spec.ts` remain green.
- Update [operator-experience.md](../ui/operator-experience.md), [frontend-architecture.md](../ui/frontend-architecture.md), and [manual/](../../manual/README.md) with the finalized mobile/tablet navigation, `useFormFactor()` contract, and field photo capture guidance.

---

## 4. Validation & Test Matrix

| Area | Viewports / Conditions | Assertions |
| --- | --- | --- |
| **Zero horizontal overflow** | `320×568`, `360×800`, `390×844`, `768×1024`, `1024×768`, `1440×900` | `document.documentElement.scrollWidth <= window.innerWidth` across Home, Properties, Property Detail, Owners, Tenants, Leasing, Money (all tabs + Reports), Maintenance, Providers, Tasks, Settings |
| **WCAG 2.2 AA + Focus Not Obscured (SC 2.4.11)** | `320×568`, `390×844`, `768×1024`, `1440×900`, Light & Dark themes, 200% font-size zoom | axe-core run with `["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]` returns 0 serious/critical violations; bounding-box check confirms Tab-focused controls and route-focused `#workspace-content` never intersect sticky top bar, fixed bottom tab bar, or `<StickyActionBar>` |
| **Touch target sizing (SC 2.5.8)** | `390×844` (coarse), `768×1024` (coarse) | Primary buttons, bottom tabs, top bar icons, `.page-tabs`, D35 disclosure bars, filter triggers, and checkbox/radio `<label>` hit areas have `>= 44×44px` (inline prose & table cell text links explicitly exempt) |
| **Navigation, preferences & back link** | `390×844`, `768×1024`, `1024×768`, `1440×900` | Default mobile bottom bar shows `Home, Properties, Money, Maintenance, More`; reordering in Settings immediately updates Slots 2–4; hidden destinations stay reachable in `More`; exactly one context-aware `← Back to …` link appears per detail/form page with working return state & unsaved-draft guard; `img.workspace-brand:visible` count = 1 across routes |
| **Hosted chrome & banners** | `390×844`, `768×1024` (hosted mode) | Outer `.hosted-session-banner` routine controls collapse on `< 768px`; Sign out this/all devices trigger `ManagedSecurity` confirmation dialog from `More` sheet; `HostedMaintenanceBanner`, `CapacityDraftReturn`, and `workspace-degraded-banner` stack cleanly without obscuring content; `Send feedback` & `Request invite` reachable |
| **Tablet rail persistence** | `768×1024` (overlay), `1024×768` (docked) | Rail defaults to `64px` collapsed, opens as `220px` overlay at `768×1024` and `220px` docked at `1024×768`, and persists across reload |
| **Filter sheets & single-form `FormData`** | `390×844` | Strip quick-search + sheet secondary filters submit together via one `<DynamicFilterForm>` without dropping sibling params; invalid UUID/date range blocks `Done` and focuses `role="alert"`; `Clear filters` resets strip, sheet, and URL; Escape/backdrop restores focus |
| **Form state across rotation & sticky degradation** | `768×1024` ↔ `1024×768`, `390×844` ↔ `844×390`, `320×568` | Unsaved input, dirty state, and open `DisclosureRow` panels persist intact across resize/rotation; `<StickyActionBar>` hides bottom tab bar on full-page forms (never on inline disclosure forms), degrades to static flow on `max-height: 520px` / locked / `outcome_unknown` / `conflicted` states |
| **Field photo capture, recovery & HEIC** | `390×844` | Shared `<EvidenceFilePicker>` renders `capture="environment"` alongside file picker across Inspections, Maintenance, Expenses, Receipts, Concerns, Leasing, Intake; draft resume allows clearing unrecoverable ephemeral photo while preserving other fields; `outcome_unknown` retains strict SHA-256 check; HEIC renders explicit fallback + download link |
| **Existing suite & build gates** | CI / local | `tests/shell.spec.ts`, `tests/acceptance.spec.ts`, `tests-hosted/operator-smoke.spec.ts`, `npm run lint`, `npm run format:check`, `npm run typecheck`, `npm run package:web` all pass |

---

## 5. Key Risks & Mitigations

1. **iOS Safari `100vh` & virtual keyboard overlap:** Use `100dvh` with `100vh` fallback, `position: sticky` (not `fixed`) for `<StickyActionBar>`, and `@media (max-height: 520px)` static fallback so the soft keyboard never covers submit controls or focused inputs.
2. **iOS Safari auto-zoom on inputs `< 16px`:** Enforce `font-size: max(1rem, var(--type-body))` on form inputs/selects/textareas at `< 768px` and `@media (pointer: coarse)`.
3. **Unmounting active forms on tablet rotation (`768px` ↔ `1024px`):** Keep `<Outlet />` in a single stable wrapper inside `shell.tsx`; only swap outer navigation chrome.
4. **Breakpoint drift under 200% zoom:** Unify all CSS media queries and `useFormFactor()` `matchMedia` queries onto `px` viewport units and set `scroll-padding-top` / `scroll-padding-bottom` so sticky chrome never obscures focused elements.
5. **Ephemeral mobile camera blobs & OPS-001 recovery:** Allow clearing saved file metadata on resumable `draft` records while strictly preserving byte-exact SHA-256 verification on `outcome_unknown` replay.
