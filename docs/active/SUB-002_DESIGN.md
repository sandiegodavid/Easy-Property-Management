# SUB-002 — Unit reporting and account surfaces

In progress · [Slice 1 complete](#slice-1-checkpoint) · depends on SUB-001 and PORT-003. [Subscription contract and acceptance matrix](../hosting/design/mvp/workspace-subscriptions.md) · [Backlog](../FEATURE_BACKLOG.md#workspace-subscriptions) · [Hosted implementation contracts](../hosting/design/mvp/implementation-contracts.md)

## 1. Define the read model

Portfolio provides a connection-scoped aggregate of active Spaces joined to active parents. Compare with the unfiltered Properties summary. Never infer it from visible rows. Verify the query plan with representative mixed holdings. Avoid persisted authoritative counters. Keep subscription measurements separate from StorageUsage in hosted Settings. Return actual plan, lifecycle, measurement state, unit count, limit, availability, overage and measurement time. Separate operational storage and integrity health. Update generated web contracts and mocks together.

## 2. Publish observations

Extend the trusted usage report and Admin operator_source_observations. Accept only correctly bound, ordered reports. Preserve the last good timestamp during failure. Label stale measurements and distinguish unavailable from zero. Coalesce post-commit refresh requests and recover missed deliveries on the scheduled cadence. Recompute after restore and adoption. Read directory pages and aggregates from Admin snapshots only. No cross-workspace fan-out.

## 3. Deliver the UI

Implement the plan, storage and protection sections from the parent design. Show remaining capacity at 80% or one slot. Give unlimited and local editions distinct copy without a meter. Link the count to an unfiltered expandable Properties breakdown. Show technical telemetry only to Admin. Display effective subscription and usage separately in Admin list and detail. Keep upgrade controls hidden until SUB-005 is enabled.

Verify single homes, whole offices, four suites with one archived, inactive parent exclusion, both ownership types, vacancy, filters, empty data, out-of-order reports, offline Admin, authoritative recount after restore and bounded queries. Check small screens, both themes and keyboard interaction. Shadow comparison uses snapshots with no changes to business operations.

## Slice 1 checkpoint

**Complete.** Portfolio counts active Spaces joined to active properties in one statement on the caller’s connection. There is no persisted counter. The count ignores ownership, occupancy, search, filters and pagination.

Authenticated `GET /api/hosted/settings` reads the applied Access policy and counts the current business workspace. The new `subscription` object includes plan, lifecycle, policy version and revision, max_units, active_units, available_units, overage, measurement_state and measured_at (Unix milliseconds). No policy yields a null subscription. A failed count preserves known policy terms with unavailable measurement and null count, time, availability and overage. A successful empty count is zero. Unlimited Pilot has null limit and availability, with zero overage when measured. Finite availability and overage never go below zero.

Storage remains in `usage` with separate freshness. Protection and evidence integrity remain independent. The Settings header reads the actual plan and shows “Plan unavailable” when unknown. The generated `@epm/contracts/hosted-usage` types cover the hosted read models separately from local OpenAPI. Production and Docker entry points use the same reader.

| Focused check | Result |
| --- | --- |
| Mixed inventory and query budget | 105 units matched the unfiltered summary. A home, whole office, three of four suites and 100 additional rentals counted. An inactive parent and archived suite were excluded. One SELECT, indexed lookup, no temporary B-tree. Archiving the suite parent in the same transaction reduced the count to 102. |
| Ownership and vacancy | Self-owned, managed and jointly owned properties counted once each. Vacancy did not release capacity. |
| Settings and capacity | Authenticated empty workspace, unavailable count, unlimited Pilot, finite limits below, at and above capacity, and independent storage failure passed. |
| Local validation | 108 backend and 15 Playwright tests passed. Ruff checks, formatting, module complexity, frontend lint, formatting, type checking and contract reproducibility passed. |

This read adds no stored fields or business validation rules, so the workspace audit registry is unchanged. No hosted deployment or live smoke run. Slice 2 owns trusted observations, freshness, delivery and recount after restore. Slice 3 owns the full account UI and Properties breakdown. Enforcement remains in SUB-003.

[Slice 1 review follow-up](../pending_code_review_comments/SUB-002_603f84dc_REVIEW_RESPONSE.txt) resolved all four findings. Recovery reads policy terms from Access without opening the business database. Normal Settings uses an injected Portfolio counter. Expected measurement failures preserve known terms, and protection failures affect only protection. All 37 focused backend tests passed.
