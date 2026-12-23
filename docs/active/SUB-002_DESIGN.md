# SUB-002 — Unit reporting and account surfaces

[Slice 1 complete](#slice-1-checkpoint) · [Slice 2 complete](#slice-2-checkpoint) · [Slice 3 complete](#slice-3-checkpoint) · depends on SUB-001 and PORT-003. [Subscription contract and acceptance matrix](../hosting/design/mvp/workspace-subscriptions.md) · [Backlog](../FEATURE_BACKLOG.md#workspace-subscriptions) · [Hosted implementation contracts](../hosting/design/mvp/implementation-contracts.md)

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

## Slice 2 checkpoint

**Complete in code and focused local validation.** Hosted inspection carries a fresh Portfolio count, measurement time, resource generation and applied policy evidence. Admin checks the registered deployment, workspace, epoch, binding and generation, confirmed revision and receipt before accepting a measurement. The same projection writer serves manual and scheduled refreshes. Delayed, duplicated and conflicting reports cannot replace newer measurements.

Hosted startup scans eligible workspaces in batches of eight. A new sweep starts 60 seconds after the previous scan finishes. Successful business writes set a local flag. The Operator sends coalesced refresh requests through the authenticated relay, and Admin deduplicates requests by Operator before inspecting the source. Requests contain no count. The scheduled scan repairs missed requests and remeasures after restart, restore or adoption once the binding is current. Local Docker uses its private status sockets and a five-second poll. These intervals are implementation defaults.

The Admin list and detail responses include `units`. The filtered list also returns `unit_totals` across every matching page. Only known observations contribute to `active_units`, which is null when none are known. Coverage counts distinguish known, stale and unavailable workspaces. A failed refresh keeps the last successful count and measurement time as stale within the same generation. Measurements age out after three minutes. No directory request contacts an Operator.

The [Admin dictionary](../database/admin-operations.md#operator_source_observations--h04) records the schema change. Use fresh Admin stores during this greenfield phase. Operator data, validation rules and audit registry are unchanged. The workspace audit validates hosted schema compatibility without treating disposable usage telemetry as a business invariant.

Slice 3 owns the visible Settings and Admin surfaces. No hosted deployment, live Docker reset or live restore was performed.

### Focused validation

| Scope | Result |
| --- | --- |
| Admin schema, observation ordering, rollback, freshness, filtered totals, query budget, provisioning, restored and adopted Portfolio snapshots, storage separation and workspace audit | 109 passed |
| Private handoff, identity relay, hosted business runtime and Admin entry | 49 passed |
| Ruff lint and format checks on 22 changed Python files, module complexity and Git whitespace checks | Passed with zero module complexity findings |

[Slice 2 review follow-up](../pending_code_review_comments/SUB-002_b77e0363_REVIEW_RESPONSE.txt) resolved all five findings. All 76 focused tests passed, including simulated idle restore, overlapping refreshes and conflicting retries.

## Slice 3 checkpoint

**Complete in code and focused local validation.** Settings shows applied plan and lifecycle, active units and measurement time. Finite plans highlight remaining capacity at 80% utilization or one slot remaining and show excess above capacity. Pilot shows notice terms. Local explains self-management. Neither unlimited edition has a meter. No authoritative price or published fair-use URL is supplied, so Settings explains upload limits inline and links to the workspace support contact. Protection, restored file actions and recovery remain separate.

**View unit breakdown** opens `/properties?units=all`. The read-only `GET /api/portfolio/unit-breakdown` returns unfiltered workspace totals and up to 25 complete properties per page, with individual rental exclusions. Each page reads a fresh snapshot. Admin list and detail separate effective terms from observed usage. Directory coverage excludes stale counts from the known total. Technical storage telemetry stays in Admin.

| Focused validation | Outcome |
| --- | --- |
| Portfolio, Admin and hosted Settings | 53 passed. Includes empty inventory, home, whole office, three active suites of four, archived parent, ownership, vacancy, unavailable storage, offline and out-of-order observations, restored snapshot and adoption. |
| Read budget | 105 active and two excluded rentals across 104 properties. Four SELECTs per populated page, including the workspace count. No per-property lookup. |
| Settings and Admin Chromium components | 21 passed. Finite thresholds, unknown counts, Pilot, zero, stale data, fair use, protection and responsive views. |
| Packaged Chromium workflow | One passed. Local Settings to Properties, keyboard expansion and return at 390px in light and dark. |
| Build and checks | OpenAPI and TypeScript regenerated, contracts checked, Vite built and wheel verified. Ruff, module complexity, frontend lint, format and type checks passed. |

No business writes, workspace schema or stored-data validation rules changed. The workspace audit registry is unchanged. No hosted deployment or live data comparison was performed. SUB-003 owns enforcement and form previews. Upgrade controls remain hidden pending SUB-005.

[Slice 3 review follow-up](../pending_code_review_comments/SUB-002_8b070d1e_REVIEW_RESPONSE.txt) resolved findings 1–4 and regression 2a. Admin refreshes coverage at expiry and on resume. Inventory changes restart the breakdown with a notice. All 113 focused backend tests and 14 Playwright tests passed.
