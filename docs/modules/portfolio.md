# Portfolio, ownership and occupancy

## Responsibility

Portfolio owns physical Properties and child Spaces, operational ownership relationships, occupancy timelines and availability intentions. Parties owns reusable person/organization identity; Leases owns contractual dates and participants. A property is a reporting boundary, while a Space is the independently rentable or operational unit.

## Properties and ownership

Properties use US addresses and locally resolved canonical US IANA zones. Supported classifications include homes, condos, townhomes and offices; multi-space inventory represents office suites without introducing apartment operations. An active property's ownership is `self_owned`, `managed_for_owner` or `mixed`, derived from effective relationships.

`local_operator` ownership has no Party ID. `client_owner` references a shared Party. Each relationship can record an optional property-specific ownership percentage; unknown shares remain null, never inferred from owner count. `sharePercent` accepts greater than 0 through 100 with up to two decimal places; persistence uses nullable integer `share_basis_points` (1–10,000). Fully known sets must total exactly 100%; partially known sets must leave a positive portion for unknown owners. Shares describe recorded ownership, not legal certification, distributable entitlement or automatic payment allocation.

Effective intervals include the start and exclude the end, evaluated on each property's local day. Changing only percentages is an effective ownership change: it advances the Property revision once, records the existing immutable command receipt and correlated audits, and ends/replaces relationships without overwriting prior shares. Identical sets remain no-ops. Retained validation checks shares at every timeline boundary, in addition to receipt/audit reconstruction. The current baseline and exact schema include the nullable share column/check; future schema changes follow the current greenfield scope in the [project lifecycle guide](../PROJECT_LIFECYCLE.md). Property directories and Property/Owner Relationships project shares through existing bounded source-owned reads, without new per-owner queries. Recovery forms retain optional percentages.

Property/Space inventory and lifecycle commands share the owning Property revision and immutable inventory receipts. Space occupancy/availability commands use the separate Space status revision. Keep these authorities distinct in forms and coordinated writes. Property archival retains history and records which child archival effects it caused; restoration follows those recorded effects and lifecycle guards.

## Occupancy and availability

Occupancy is an effective-dated timeline; availability is the operator's current intention. Occupied does not imply unavailable, and vacant does not imply listed. Return their separate current states, source identity, upcoming transitions and revision. Unknown or conflicting data must remain visible.

Manual commands support changes, current-period correction and scheduled cancellation/reschedule/replacement. Source-owned periods cannot be silently rewritten by a manual action. Validate the complete resulting timeline for overlap and source authority before persistence. Keep cancelled/superseded periods as history.

Capture one UTC instant and derive effective dates through each Property's IANA time zone. Space status distinguishes recorded availability from effective availability; a recorded available-on date becomes effectively available now on that local date. Status responses expose the instant, local date, source ownership and typed attention. Healthy Lease-owned status is source metadata rather than a conflict. Manual availability edits can retain the originally recorded opening date after it becomes effective, for example when correcting only the note. A newly entered date must be today or later. Changes retain before and after facts in the availability audit history.

## Lease integration

The Portfolio-owned `PortfolioSourceTimelineService` receives one complete `SourceTimelineChangeSet`: replacements, inserts, source identity, expected Space revision, UUID key, correlation and semantic request context. It validates and applies the timeline on the caller's transaction, advances the Space revision once and retains one operation result. Lease execution, close, void and renewal use this boundary rather than coordinating raw period writes independently.

The outer Lease operation also validates its own Lease revision. A contract end does not establish physical vacancy; the recorded actual move-out supplies that boundary. Replays recover the original source-timeline/Lease result without reapplying changes.

## Read and API contracts

`/api/properties` and child `/spaces` operations own inventory. `/api/spaces/{id}/status`, occupancy and availability routes own operational status. Inventory and status operations have separate read-only ID/key lookup routes. Property lists and status summaries return bounded source facts; the [Operator module](operator.md) composes contextual directories and owner views.

`GET /api/portfolio/unit-capacity` (`Cache-Control: no-store`, `hosted_access/api/unit_capacity.py`) provides an advisory capacity preview against the workspace's active-unit count (`SUB-002`/`SUB-003`). Unit-increasing portfolio mutations (property/space create and restore) enforce hosted unit entitlements pre-commit under the shared workspace guard (`409 unit_limit_exceeded`, `403 subscription_restricted`, `503 hosted_entitlement_unavailable`), while standalone local mode uses `StandaloneUnlimitedPolicy`.

Property filters combine ownership, lifecycle, occupancy, availability and attention with AND semantics; a multi-space Property matches occupancy and availability when the same active Space meets both selected conditions. Filtered recognition previews and rental counts use those same Space predicates. Matching totals use the same predicates before the cursor, and page selection/hydration share one snapshot. `/api/portfolio/status-summary` returns active-inventory counts from one aggregate query under the owning read transaction without loading full inventory or status histories. A property scope checks that the property exists and restricts the aggregate to it. The availability breakdown includes Not available and Not set.

## Code path for timeline work

Read [source_timeline.py](../../application/apps/server/app/modules/portfolio/application/source_timeline.py), then the Lease service call sites and the Portfolio unit of work. Preserve source ownership, the independent revisions, complete pre-write validation and one transaction across both modules.

## Browser workflow boundary

The browser uses **Occupancy & availability** for the Property tab and names each home, office, or suite in its rental card. Use **rental units** as the collective term in directory counts and previews. Individual suite names remain visible. Edit, classify, archive and restore actions use the applicable rental wording. The internal `/units` and `/spaces` routes, model names, revisions and persisted identifiers are unchanged. Operator instructions belong in the [Portfolio manual](../../manual/portfolio-and-people.md).

Portfolio browser forms cover Property/Space inventory, lifecycle, ownership and manual status with source revision review and original receipts. Property/Owner directories and workspaces use Operator compositions; progressive setup never infers vacancy or fabricates local-operator owner identity. See the [workflow guide](../ui/workflows.md) and [browser validation](../ui/validation.md) for implementation and evidence entry points.

PORT-003 is complete. Portfolio counts link to matching Property filters and disclose their captured instant and Space scope. Property Overview shows compact status, information review, Relationships and contextual Tasks; dedicated tabs hold Home/Office/Suites, Lease, Money, Maintenance and Conversation detail without duplicate Overview sections; bounded directory previews display plain-language occupancy and availability with explicit status-review links. Space cards distinguish recorded intention from effective availability, show scheduled changes and prior occupancy records, and link Lease-owned occupancy to Leasing. Manual schedule edits and cancellations apply to the latest eligible record. The current manual record can be corrected with its original date and reason. Both initial classification and later changes validate leasing dates in the property time zone. Archived Spaces retain history without manual status controls. Invalid available-later input stays editable through a typed OPS validation response.

The Property form includes a duplicate-review token on create. The write transaction normalizes address components including the unit, finds active and archived matches, and returns a review challenge. The token binds to the matched records and their revisions. A retry with the original committed idempotency key returns its receipt before rechecking candidates. API callers that omit the token retain the direct-create behavior used by fixture and import paths. No database shape changes are required.

Archive and restore forms request the optional archive-readiness projection from the Property source. It reports blockers and identifies rentals restored with the property. Mutations still apply transactional lifecycle checks. Property Money passes the selected period and Property scope to Money reporting.

## Implementation map

- [Domain values and invariants](../../application/apps/server/app/modules/portfolio/domain).
- [Use cases and application ports](../../application/apps/server/app/modules/portfolio/application).
- [HTTP contracts](../../application/apps/server/app/modules/portfolio/api).
- [Persistence and source adapters](../../application/apps/server/app/modules/portfolio/infrastructure).

Persistence identities below are read from the current models. Column definitions, checks and indexes live in the linked models and the [current baseline](../../application/database/sqlite-migrations/versions/0001_initial_schema.py); update them together.

| Tables | Model definitions |
| --- | --- |
| `properties`, `portfolio_inventory_operations`, `property_ownerships`, `spaces`, `space_occupancy_periods`, `space_availability`, `space_status_operations` | [sqlalchemy_models.py](../../application/apps/server/app/modules/portfolio/infrastructure/sqlalchemy_models.py) |

## Validation

Completion validation on October 12, 2026 passed 109 Portfolio/directory tests, nine Portfolio recovery tests and 13 focused browser tests. The [completed acceptance record](../archive/designs/PORT-003_DESIGN_COMPLETED_2026-10-12.md) records the validation matrix and repository check limitations. These executable specifications remain the starting point for regression validation.

- [test_command_readiness.py](../../application/apps/server/app/modules/portfolio/tests/test_command_readiness.py).
- [test_inventory_readiness.py](../../application/apps/server/app/modules/portfolio/tests/test_inventory_readiness.py).
- [test_portfolio.py](../../application/apps/server/app/modules/portfolio/tests/test_portfolio.py).
- [Portfolio browser acceptance](../../application/apps/web/tests/portfolio-status.spec.ts).

Use the [shared validation matrix](../platform/persistence.md#validation-matrix) when changing this boundary. Core browser acceptance is recorded in [browser validation](../ui/validation.md); later capability acceptance remains in [active work](../active/README.md).


## Owner transfers and period reads

The ownership editor requests the opt-in `includeOwnershipTimeline` Property read and builds its proposal against the entered property-local effective date. Scheduled reschedule and cancel use the existing revisioned ownership command with an explicit original date, action and confirmation. They preserve other scheduled changes and record superseded versions in audit. Former membership counts only periods that covered an effective day.

## Planned owner financial use

[OWNER-007](../active/owner-accounting/OWNER-007_DESIGN.md) reads dated owner relationships as context. Current Portfolio shares may suggest an allocation. Only a confirmed financial agreement establishes it. Preserve former obligations and explicit activity intervals through archive or ownership change.
