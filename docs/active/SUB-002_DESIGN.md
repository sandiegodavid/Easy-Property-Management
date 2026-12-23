# SUB-002 — Unit reporting and account surfaces

Planned · depends on SUB-001 and PORT-003. [Subscription contract and acceptance matrix](../hosting/design/mvp/workspace-subscriptions.md) · [Backlog](../FEATURE_BACKLOG.md#workspace-subscriptions) · [Hosted implementation contracts](../hosting/design/mvp/implementation-contracts.md)

## 1. Define the read model

Portfolio provides a connection-scoped aggregate of active Spaces joined to active parents. Compare with the unfiltered Properties summary. Never infer it from visible rows. Verify the query plan with representative mixed holdings. Avoid persisted authoritative counters. Generalize FreeUsage in platform/hosted_contracts/ui_states.py and operator_settings.py. Return actual plan, lifecycle, measurement state, unit count, limit, availability, overage and measurement time. Separate operational storage and integrity health. Update generated web contracts and mocks together.

## 2. Publish observations

Extend the trusted usage report and Admin operator_source_observations. Accept only correctly bound, ordered reports. Preserve the last good timestamp during failure. Label stale measurements and distinguish unavailable from zero. Coalesce post-commit refresh requests and recover missed deliveries on the scheduled cadence. Recompute after restore and adoption. Read directory pages and aggregates from Admin snapshots only. No cross-workspace fan-out.

## 3. Deliver the UI

Implement the plan, storage and protection sections from the parent design. Show remaining capacity at 80% or one slot. Give unlimited and local editions distinct copy without a meter. Link the count to an unfiltered expandable Properties breakdown. Show technical telemetry only to Admin. Display effective subscription and usage separately in Admin list and detail. Keep upgrade controls hidden until SUB-005 is enabled.

Verify single homes, whole offices, four suites with one archived, inactive parent exclusion, both ownership types, vacancy, filters, empty data, out-of-order reports, offline Admin, authoritative recount after restore and bounded queries. Check small screens, both themes and keyboard interaction. Shadow comparison uses snapshots with no changes to business operations.
