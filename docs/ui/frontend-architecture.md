# Current frontend architecture

## Layout and implemented surfaces

[apps/web](../../application/apps/web) is the React/Vite/TypeScript application; [packages/ui](../../application/packages/ui) supplies shared components/tokens; [packages/contracts](../../application/packages/contracts) supplies generated OpenAPI types/client transport. One npm workspace/lockfile governs them.

The browser delivers Portfolio/identity/Provider, Lease/Inspection, Money/reporting, Maintenance, manual communications, Tasks/waiting, owner concerns, search and information review, AI-governance controls and manual Intake. [Workflow guide](workflows.md) maps their source authority and code. Home uses independent full-summary/live-attention queries, capture-bound source pages, visible transition/minute refresh and source-owned commands; completed acceptance is recorded in [DASH-001](../archive/designs/DASH-001_DESIGN_COMPLETED_2026-10-14.md). Production AI capabilities require owning registrations; [functional intake/review backlogs](../active/DATA-002_DESIGN.md) retains its deferred workflows.

Implementation uses `src/app` for routing/bootstrap, `src/shared` for contextual reads, search, information review and recovery, `src/workflows` for source forms/records, and `src/admin` + `src/central` for the hosted Admin and Central login portals (`npm run build:admin`, `npm run build:central`). React Router, TanStack Query and React Hook Form separate navigation, remote facts and editable input. Generated contract files (including `@epm/contracts/hosted-usage`) are replaced reproducibly, never hand-edited.

## Bootstrap, routes and context

[workspace-gate.tsx](../../application/apps/web/src/app/workspace-gate.tsx) gates children on typed bootstrap. [workspace-scope.ts](../../application/apps/web/src/app/workspace-scope.ts) separates workspace/runtime query identities. Busy/missing/invalid/unsupported workspace and connection errors are distinct. No failed load becomes an empty directory.

[destinations.ts](../../application/apps/web/src/app/destinations.ts) defines permanent destinations, allowed Property/Owner child sections, `orderedNavigationDestinations()` for capability-filtered ordering, and `selectMobileNavigationDestinations()` for deterministic mobile bottom-bar slot selection (`Home`, Slots 2–4, `More`) shared by both the live shell and the Settings preview. Home and Settings stay fixed; hidden available destinations remain under More/context. Typed IDs/sections map to canonical paths; source targets are not arbitrary URLs. Navigation order/visibility persists through revision-safe Operator preferences (`Save preferences`), while Appearance (`epm.appearance.override`), Automatic refresh, and tablet rail expansion (`epm.tablet.rail.expanded`) save immediately in `localStorage`. [hosted-session-actions.tsx](../../application/apps/web/src/app/hosted-session-actions.tsx) bridges `ManagedSecurity`/`SessionGate` sign-out and security actions into the mobile `More` sheet while keeping confirmation dialogs and revocation authority owned by the security wrapper.

## State ownership

Server/query state carries current records, revisions, availability, counts/cursors and source freshness. React Hook Form owns editable input. Shared recoverable-form hooks coordinate acknowledged autosave and attempts; route/expansion state does not become domain state. Never recompute authoritative money, status or information-review facts in browser code.

[mutations.ts](../../application/apps/web/src/shared/mutations.ts), [recovery.ts](../../application/apps/web/src/shared/recovery.ts) and [use-recoverable-form.tsx](../../application/apps/web/src/shared/use-recoverable-form.tsx) preserve the canonical request/key, prepare through OPS and dispatch to the owning domain. They normalize typed errors, serialize saves and prevent duplicate/automatic consequential retries. Conflict keeps edits for explicit source review; unknown outcome reconciles the original key.

Saved recovery is incomplete input, not an official draft. Byte evidence retains normalized metadata/hash and requires matching file reselection. Source-owned drafts use their domain APIs. Navigation guards account for dirty/unknown state and context identity.

## Interaction system

The visual system uses a warm neutral canvas, Light/Dark surfaces, restrained teal accents, compact icon navigation, rounded panels and inset expanded details. Shared colors live in `packages/ui/src/tokens.css`, component surfaces in `packages/ui/src/components.css`, and application layout/forms in `apps/web/src/style.css`. Navigation icons are decorative; menu labels, ordering, capability gates and source content remain authoritative. Muted text retains AA contrast on the selected-row surface.

The entire non-editable summary bar is one accessible disclosure control (`<button type="button">`). Click/keyboard activation toggles details below; inputs/buttons belong inside the expanded sibling region. Mount panels lazily on first expansion, retain them while open or dirty (removing hidden panels from focus and the accessibility tree), assign unique DOM IDs even when the same record appears in multiple lists, restore focus to the summary button on programmatic collapse, pause hidden work where the feature owns fetching/polling and paginate rather than virtualizing rows with active unsaved forms. Visible guidance explains toggling.

Shared async regions distinguish loading, successful empty, unavailable, partial and retained stale results with original timestamps. Directories use server totals/cursors; section errors preserve other sections. Labeled fields, error summaries, confirmations, semantic tables, focus and announcements are shared primitives rather than domain policy.

## Query lifecycle, dates and money formatting

- **Query retries, debounce and polling:** Retry an interrupted idempotent read at most once; never automatically retry mutations or structured validation, conflict, not-found or workspace-readiness failures. Cancel obsolete search requests and debounce typing by 250 ms. Refresh active attention/model-status regions every 60 seconds while visible and on window focus; pause polling when hidden or workspace-gated. Display server `asOf` timestamps and refresh on property-local date boundaries.
- **Dates and timezones:** Use ISO 8601 instants with an offset on the wire, rendering operational dates in the property's timezone when context exists and labeling the zone where ambiguity matters. Keep calendar dates (`YYYY-MM-DD`) distinct from instants—never round-trip an all-day due date through browser-local midnight. Task display uses its stored due timezone.
- **Money precision:** Store and calculate money on the server in its declared decimal/minor-unit representation. The browser formats returned amounts with `Intl.NumberFormat`, keeps entered monetary values as decimal strings without lossy JavaScript `Number` conversion, never computes authoritative floating-point totals and validates precision/currency through the domain API.

## Build and delivery

Browser API calls use relative `/api`. In hosted production, each container serves the packaged React assets behind the Cloudflare Tunnel + Caddy gateway with registered origins and managed sessions; in local development, Vite's explicit loopback dev origin proxies to local FastAPI. `npm run package:web` stages trusted compiled assets into the Python wheel. Entry HTML is not cached; fingerprint assets are immutable. Restricted SPA serving and CSP keep API/errors/assets distinct. See [transport and security](../platform/security-and-audit.md).

The Operator loads the common shell and Home code with the entry page. Identity, Providers, Leasing, Inspections, Money, Work, and AI governance load when their routes render. These chunks use the same fingerprinted asset URLs as the entry bundle and ship in the same wheel.

## Validation entry points

- [Packaged browser tests](../../application/apps/web/tests).
- [Shared component/recovery fixtures](../../application/apps/web/component-tests).
- [Frontend quality policy](../CODE_QUALITY.md).
- [Generated contracts](../../application/packages/contracts).

Run lint, format and type checking for frontend changes; add focused browser proof for enabled source read/write/recovery paths. Fixtures help presentation but do not prove persistence. Recorded UI-001 acceptance covers themes, narrow layouts, accessibility, process restart and encrypted restore; see [validation](validation.md). These historical results are not a fresh test run.

## Routing and read contracts

The route registry and [main.tsx](../../application/apps/web/src/main.tsx) are the source of exact implemented routes; typed context targets explicitly allow Property/Owner child sections. Main navigation clears contextual scope, while source links carry visible filters. URL state holds search, period, scope, archived visibility and collection continuation; changing filters resets cursors. 409 restart preserves criteria. Money and Late fees group the current server page by property and request a new page only when the operator advances. Reporting keeps the server's cursor order. Server exact totals and independent section availability must not be rebuilt from browser page rows.

Bootstrap is a bounded typed read even when domain routes are gated, with nullable preferences and explicit recovery/setup guidance. A busy single-writer workspace is a gate, not an implicit read-only session. Runtime identity cancels obsolete requests/caches and isolates saved forms to their workspace. Transport failure is distinct from reported workspace unavailability.

Source forms obtain current owning records and independent child/Space/ledger revisions where required. Read-only ID/key receipt lookup recovers the exact original outcome even after later edits or child deletion. Only the current explicit OPS registry can prepare recoverable attempts; a UUID field alone is insufficient. Internal File reuse/storage validation and system Intake transitions retain consumer/source authority rather than becoming standalone operator forms. Never hardcode historical registry counts into feature eligibility.

## Errors, command lifecycle, privacy and shared presentation

Shared mutation normalization (`normalizeApiError`) maps both structured and legacy FastAPI `HTTPException.detail` payloads into a common `ApiProblem` shape (`code`, `message`, `fieldErrors?`, `retryable`, `correlationId?`, `currentRevision?`); components do not parse raw response bodies separately.

- **`400` / `422`:** Keep input, render field errors beside controls, focus the error summary and retain non-field messages.
- **`413`:** Keep input, explain the size limit, identify oversized content when safe and allow retry with smaller content.
- **`404`:** Explain that the record is unavailable or removed and offer return to preserved directory/search context.
- **`409` / `412`:** Use the problem code to distinguish stale revision, invalid transition, duplicate and idempotency-key conflict (never label every conflict as a changed source). Retain input and offer **Review latest** for stale revisions.
- **`503`:** Enter the workspace gate only for workspace problems or failed bootstrap rechecks; provider/runtime unavailability stays local to its feature so manual work remains usable.
- **Lost connection / transient read failure:** Retain last successful data labeled **Out of date** with a retry action; never convert failure into zero, none, complete or healthy.

Consequential commands follow `editing → submitting → committed | rejected | outcome_unknown`. Persist the idempotency key and request fingerprint with the workspace recovery record before dispatch, disable submit while in flight (without relying on the disabled control for duplicate protection), never auto-retry mutations and reconcile `outcome_unknown` through the owning operation receipt or a byte-equivalent replay with the same key before starting a new attempt. Source mutation results update/invalidate only affected query families (avoiding full-cache invalidation); background refresh never overwrites dirty form values.

Shared components under [packages/ui/src](../../application/packages/ui/src) provide semantic tables/directories, disclosure, forms/dialogs, availability, attention/calendar presentation, and reusable responsive primitives designed for both Operator and future Tenant/Owner portals: `useFormFactor` / `useMediaQuery` (`form-factor.ts`, canonical `px` breakpoints `< 768px`, `768–1199px`, `>= 1200px`), `BottomSheet` (`bottom-sheet.tsx`, focus-trapping modal sheet with `overscroll-behavior: contain` and shared guarded `useSheetDragDismiss` header drag-dismiss), `ScrollStrip` (`scroll-strip.tsx`, direct-element `<nav>`/`<div>` horizontal scroll strip with pinned `box-shadow: inset` edge cues and horizontal-only active-item reveal), `StickyActionBar` & `MobileFormChromeProvider` (`sticky-action-bar.tsx`, ref-counted page-form bottom-bar hiding, short-viewport/zoom/disabled static fallback, and live `--active-sticky-bar-height` sync for SC 2.4.11 `scroll-padding-bottom`), `FilterBarSheet` & `FilterChip` (`filter-bar-sheet.tsx`, single-`<form>` mounted-children mobile filter sheet with `useLayoutEffect` inert coordination and error-blocking `Done`), and `ResponsiveTable` (`responsive-table.tsx`, labeled scroll region with conditional `tabIndex={0}`, `<= 42vw` capped sticky first column, overflow shadows/hints, print-safe `@media screen` mobile card stacking, and automatic `syncStackedTableRoles` ARIA table-role preservation). In `apps/web/src/shared/`, `EvidenceFilePicker` (`evidence-file-picker.tsx`) provides unified file selection and rear-camera capture (`capture="environment"`) across all evidence upload flows while preserving OPS-001 draft-clear vs `outcome_unknown` SHA-256 verification semantics. `<Outlet />`, domain forms, and disclosure panels stay mounted at one stable React tree position across breakpoint and orientation changes. Styles use semantic tokens from `tokens.css` and `components.css` (canvas, surface, raised surface, text, muted text, border, accent, focus, info, success, warning, danger, overlay, plus spacing, radius, shadow, type, motion, safe-area, touch-target `--tap-min: 2.75rem`, z-index, and scroll-padding scales); apply `data-theme="light|dark"` before React paints using the non-sensitive cached preference or system preference and reconcile with workspace preferences without remounting editable workflows. Route and contextual record components own domain interpretation. Supported reflow/keyboard/contrast/device-matrix behavior has executable proof in `apps/web/tests/responsive-mobile-tablet.spec.ts`, `apps/web/component-tests/responsive-primitives.spec.ts`, and the validation guide.

Local Host/Origin policy also guards multipart uploads (rejecting `Origin: null` and unrelated origins); the browser uses relative API calls and never sends the CLI intent marker (`X-EPM-Local-Client: 1`). Workspace files are read through Files APIs (`POST /api/files` with optional `entity_type`, `entity_id`, `purpose`), text is rendered safely (rich previews require an explicit sanitizer and restrictive CSP), and secrets/file bytes/raw evidence are excluded from OPS recovery and browser storage. Error telemetry retains safe correlation identifiers rather than payloads, stack traces or private workspace paths.

Preloaded record pickers must respect backend query page-size caps (exceeding them returns HTTP 422): `/api/operator/tenants` and `/api/operator/search` cap `limit` at **50** (`ge=1, le=50`), while `/api/operator/properties`, `/api/operator/owners`, `/api/properties`, and `/api/providers` cap `limit`/`pageSize` at **100**. When a preloaded list returns `nextCursor`, pickers fall back to `/api/operator/search`.

Search opens with focus in its labeled query field. Ctrl+K and ⌘+K refocus that field when Search is already open, preserving the query and filters.
