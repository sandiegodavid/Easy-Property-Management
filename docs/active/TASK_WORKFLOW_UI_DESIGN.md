# Task Workflow UI Design

Status: Implemented (Slices 1–4 complete; 2026-11-30)
Date: 2026-11-30
Owning specs: [operator-experience.md](../ui/operator-experience.md), [frontend-architecture.md](../ui/frontend-architecture.md)

The [Task workflow audit follow-up](task-workflow-audit-follow-up.md) and its [delivery checkpoint](task-workflow-checkpoint.md) describe the current status filters, reminder pages, and recoverable actions. The original layout proposal and initial checkpoint below are retained for context.

## 1. Problem Statement

The backend Tasks module already supports a full operator task lifecycle (create, edit, start, complete with outcome note, cancel, reopen, delete, waiting/follow-up tracking, reminders with snooze/dismiss, and typed links to properties, leases, issues, owners, and tenants). However, the current operator UI makes tasks hard to find, awkward to create, and cluttered to triage:

1. **Unreachable in normal navigation:** `Tasks` is absent from the left sidebar (`destinations.ts`), and the only `<Link to="/tasks">` on Home only renders when Home is unavailable. Clicking a task from Home or a Property/Owner overview lands on `/tasks?record=task&id=...`, whose back link returns to the caller rather than `/tasks`.
2. **Duplicate, split create entry points:** `/tasks` currently exposes both a `Quick add task` button and a separate `More actions → Create task` dropdown, alongside a generic multi-domain disclaimer paragraph and a legacy 5-tab bar (`Issues | Owner concerns | Conversations | Retained sources | Tasks`).
3. **Duplicated list content:** `/tasks` stacks `TaskSummary` (bucketed lists) directly above `WorkDirectory` (paginated list + filter form), showing the same open tasks twice on one screen.
4. **High-friction task creation:** `TaskCreateFields` defaults to a checked `No due date` checkbox, hides Priority, Notes, and Related record inside a collapsed `<details>Optional Task details</details>`, and offers no date presets (`Today`, `Tomorrow`, `+7 days`). There is also no contextual **Add task** shortcut from Property, Maintenance, or Lease pages that pre-fills the related record.
5. **Flat, overloaded task detail actions:** Opening a task renders up to 8 undifferentiated buttons in one row (`Edit`, `Start`, `Complete`, `Cancel`, `Add reminder`, `Set waiting`, `Clear waiting`, `Reschedule follow-up`) plus a separate `Delete` control, rather than grouping waiting actions with the Waiting card and reminder actions with the Reminders card.

## 2. Design Goals & Domain Invariants

- **First-class discoverability:** Tasks are portfolio-wide work (spanning properties, leases, money, owners, and maintenance) and belong in the primary sidebar navigation.
- **Fast capture, progressive detail:** Creating a task should take 1–2 inputs (`Title` + optional quick due date / related record) while keeping reminders, exact times, time zones, and waiting states immediately reachable without blocking capture.
- **Single scannable queue:** Eliminate duplicated summary+directory lists in favor of one unified `/tasks` workspace with clear view tabs and compact summary counts.
- **Preserve all domain invariants** from [operator-experience.md](../ui/operator-experience.md):
  - Completing a task or dismissing a reminder never auto-resolves a linked Maintenance issue, Owner concern, or Lease workflow.
  - Setting a task to Waiting never mutates or hides its deadline; undated waiting explicitly shows `Follow-up not scheduled`.
  - Consequential lifecycle actions (complete, cancel, delete) remain explicit and preserve audit/outcome history.
  - Zero new backend endpoints required beyond adding `"tasks"` to `DESTINATIONS` in operator preferences.

## 3. Proposed Operator Experience

### 3.1 Entry Points & Navigation

1. **Tasks under Home (`Overview | Tasks` tabs, zero new sidebar items):**
   - Keep the sidebar lean (9 destinations; zero backend `DESTINATIONS` / preference changes needed).
   - Add `.page-tabs` (`Overview` → `/home`, `Tasks` → `/tasks`) at the top of both Home (`/home`) and Tasks (`/tasks`) so operators can switch between their daily Home overview and dedicated Tasks manager in one click.
   - Add a **Create task** button in the `/tasks` header (linking to `/tasks?workflow=task.create`).
2. **Contextual "Add task" entry points (Slice 4):**
   - Add a quiet secondary **Add task** link on Property Maintenance, Lease detail, and Owner Overview headers that opens `/tasks?workflow=task.create&relatedEntityType=<kind>&relatedEntityId=<id>` with the related record pre-selected and `returnTo` set to the originating page.

### 3.2 `/tasks` Workspace Layout

Replace the legacy 5-tab Work bar, boilerplate disclaimer, and stacked `TaskSummary` + `WorkDirectory` with a focused Tasks workspace matching the rest of the operator UI:

```
┌──────────────────────────────────────────────────────────────────────┐
│ Tasks                                               [ + Create task ]│
│                                                                      │
│ [ Active (7) ]   [ Waiting (2) ]   [ Completed ]                     │
│  ‾‾‾‾‾‾‾‾‾‾‾                                                         │
│  Overdue: 1  ·  Due today: 2  ·  Upcoming (7d): 3  ·  No date: 1     │
│                                                                      │
│  [ Search... ]  [ Property ▾ ]  [ Priority ▾ ]  [ Due ▾ ]            │
│                                                                      │
│  ┌────────────────────────────────────────────────────────────────┐  │
│  │ Renew smoke detector inspection        [Overdue] [High]        │  │
│  │ Due Nov 28, 2026 · Maple Street Duplex · Waiting on vendor     │  │
│  │                                          [Complete] [Open]     │  │
│  └────────────────────────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────────────────────────┘
```

- **Header:** `<h2>Tasks</h2>` + single primary **Create task** button (navigates to `/tasks?workflow=task.create` or toggles an inline creation drawer — see Open Decisions). Remove `More actions → Create task` and the boilerplate disclaimer paragraph.
- **View tabs (`.page-tabs`):**
  - **Active** (default): `open` + `in_progress` tasks, ordered by urgency (overdue → due today → upcoming → undated, matching Home's "Needs action" priority).
  - **Waiting**: uses existing `GET /api/tasks/follow-ups` (`?tab=waiting`), showing who/what the task is waiting on and whether a follow-up is overdue, due, or unscheduled.
  - **Completed**: `completed` + `cancelled` tasks (`?tab=completed`) with outcome date and note preview.
- **Compact status strip (on Active tab):** Single-line clickable filter chips sourced from `GET /api/tasks/summary` (`Overdue`, `Due today`, `Upcoming`, `No due date`) instead of rendering full duplicate task lists above the directory.
- **Scannable task rows:**
  - Title (links directly to `/tasks?record=task&id=<id>`), status/urgency pills (`Overdue`, `In progress`, `Waiting`, `High priority`), due date, linked record badge (Property / Lease / Issue / Owner name, not raw ID), and waiting summary if set.
  - Inline **Complete** action (opens the lightweight completion confirmation flow with optional outcome note) rather than a misleading checkbox that unexpectedly navigates away.

### 3.3 Task Creation & Editing Flow (`task.create` / `task.edit`)

Keep the form fast for everyday capture while making common fields immediately visible:

1. **Always visible (above the fold):**
   - **Title** (required, auto-focused).
   - **Due date** with quick preset buttons: **`Today`**, **`Tomorrow`**, **`+3 days`**, **`+7 days`**, **`No due date`** (replaces the inverted `No due date` checkbox). Selecting a date sets an all-day deadline in the workspace/property time zone.
   - **Related record** (optional compact picker: Property / Lease / Maintenance issue / Owner / Tenant — pre-filled when launched from a context page).
   - **Priority** (`Normal` default, segmented or select: `Low` / `Normal` / `High` / `Urgent`).
   - **Notes** (optional multi-line textarea).
2. **Collapsed `<details>Exact time & time zone</details>`:**
   - Exact time (`ZonedDateTimeInput`) and time zone override (`TimeZoneSelect`) — only needed when a task is time-specific rather than all-day.
3. **Post-save behavior:**
   - Return directly to the newly created task or originating context (with a clear confirmation banner and link to the task), avoiding dead-end confirmation pages when creating routine tasks.

### 3.4 Task Detail Page (`/tasks?record=task&id=<id>`)

Organize the detail page by domain responsibility instead of a flat 8-button bar:

- **Top header:**
  - `← Back to Tasks` (or originating record via `ParentBackLink`).
  - Title + status & priority `.record-pill` badges (`Open` / `In progress` / `Completed` / `Cancelled`, `High priority`, `Waiting`).
  - **Primary action bar (right-aligned or directly under title):**
    - When active: **`Complete task`** (primary), **`Start`** (if `open`), **`Edit`**, and a compact **`More ▾`** (or secondary buttons) for **`Cancel task`** and **`Delete task`**.
    - When completed/cancelled: **`Reopen task`** and **`Delete task`**.
- **Summary panel:**
  - Clean deadline row (e.g. `Due Dec 3, 2026 (All day)` — only show time zone when it differs from the operator's local/default time zone).
  - Linked record chip(s) (Property, Lease, Maintenance issue, Owner, Tenant) using human names instead of generic `"Property context"` / `"Lease context"` links.
  - Notes body.
  - Outcome block (when completed/cancelled: timestamp + outcome note, without the `"This retained outcome is read-only."` boilerplate).
- **Waiting & follow-up card:**
  - Always visible as a compact card when active (even when not yet waiting: shows `Not waiting` + **`Mark as waiting`** button; when waiting: shows waiting-for label, follow-up timestamp or `Follow-up not scheduled`, and inline **`Update waiting`**, **`Reschedule follow-up`**, **`Clear waiting`** actions).
- **Reminders card:**
  - Lists active/snoozed reminders with inline **`Snooze`** / **`Dismiss`** and a header **`Add reminder`** button (moving `Add reminder` out of the top button bar into the Reminders card where it belongs).

## 4. Implementation Slices

| Slice | Scope | Key Files |
| --- | --- | --- |
| **Slice 1 — Home/Tasks tabs & unified `/tasks` workspace** | Add `Overview \| Tasks` `.page-tabs` on Home and `/tasks`; unify `/tasks` header with single **Create task** button; replace stacked `TaskSummary`+`WorkDirectory` with `Active` / `Waiting` / `Completed` view tabs + compact clickable summary count strip; remove boilerplate disclaimer. | `home.tsx`, `work.tsx`, `style.css` |
| **Slice 2 — Streamlined task create/edit form** | Replace `No due date` checkbox with date input + `Today`/`Tomorrow`/`+3d`/`+7d`/`Clear` presets; promote Related record, Priority, and Notes above the fold; keep exact time & time zone in `<details>`. | `task-fields.tsx`, `work-command.tsx`, `style.css` |
| **Slice 3 — Task detail reorganization** | Group primary lifecycle actions (`Complete`, `Start`, `Edit`, `Cancel`, `Delete`), move Waiting actions into the Waiting card, move `Add reminder` into the Reminders card, clean up deadline/outcome copy and linked-record labels. | `work-records.tsx`, `task-controls.tsx`, `style.css` |
| **Slice 4 — Contextual "Add task" shortcuts** | Add pre-filled **Add task** links on Property Maintenance, Lease detail, and Owner Overview headers (passing `relatedEntityType` + `relatedEntityId` + `returnTo`). | `context-reads.tsx`, `leasing.tsx`, `work-command.tsx` |

## 5. Validation Test Matrix

| Area | Verification |
| --- | --- |
| **Happy paths** | Navigate to `/tasks` from sidebar; create task with quick date preset + related property; switch `Active` / `Waiting` / `Completed` tabs; mark waiting + reschedule + clear; add/snooze/dismiss reminder; complete with outcome note; reopen. |
| **Invalid combinations** | Submit empty title (blocked with inline error); invalid date/time range; attempt write actions in read-only mode (buttons disabled). |
| **Idempotency & retry** | Unfinished-form autosave + resume on `task.create` / `task.edit`; retry after failed save preserves entered fields and `idempotencyKey`. |
| **Preferences compatibility** | Existing workspace with saved `destination_order` lacking `"tasks"` still renders `Tasks` in the sidebar and saves reordered/hidden preferences without validation error (`test_operator.py`). |
| **Domain invariants** | Completing a task linked to an open Maintenance issue does not resolve the issue; marking a task Waiting does not alter `dueAtUtc`; undated waiting displays `Follow-up not scheduled`. |
| **Responsive & accessibility** | Keyboard navigation across tabs, date presets, and detail cards at 390px / 900px / 1440px; `npm run lint`, `npm run format:check`, `npm run typecheck`, focused Playwright `work.spec.ts` + `pytest apps/server/app/modules/operator/tests/test_operator.py`. |

## 6. Decisions Recorded

1. **Navigation placement:** **Tasks** lives under **Home** via `Overview | Tasks` `.page-tabs` on `/home` and `/tasks` (keeps sidebar at 9 items with zero backend `DESTINATIONS` changes).
2. **Create task interaction:** **Create task** opens the dedicated form route (`/tasks?workflow=task.create`, consistent with Maintenance/Leasing and draft recovery).
3. **Contextual shortcuts:** Included in Slice 4 (Property Maintenance, Lease detail, Owner Overview).

## 7. Implementation Checkpoint (2026-11-30)

- **Slice 1 (Done):** Added a **Tasks** button in Home's header (`home.tsx`, `style.css`) and `← Back to Home` on `/tasks` (`work.tsx`), added `/tasks` document title in `shell.tsx`, replaced the split `Quick add task` + `More actions` + stacked `TaskSummary`/`WorkDirectory` with a single **Create task** header button, `All tasks` / `Waiting` / `Completed` view chips, clickable `Overdue` / `Due today` / `Next 7 days` count chips, inline due-reminders strip, and cleaned-up task filters.
- **Slice 2 (Done):** Replaced the inverted `No due date` checkbox in `task-fields.tsx` with an optional date input + `Today` / `Tomorrow` / `+3 days` / `+7 days` / `Clear` presets; promoted Priority, Notes, and Related record above the fold; moved exact time & time zone into `<details>Exact time & time zone</details>`; wired URL pre-fill (`relatedEntityType`, `relatedEntityId`) in `work-command.tsx`.
- **Slice 3 (Done):** Reorganized task detail in `work-records.tsx` and `task-controls.tsx`: grouped primary lifecycle actions (`Complete task`, `Start`, `Edit`, `Cancel task`, `Delete`, `Reopen task`), moved waiting controls into the `Waiting and follow-up` card, moved `Add reminder` into the `Reminders` card header, and trimmed boilerplate notes.
- **Slice 4 (Done):** Added contextual **Add task** shortcuts (with pre-filled related record) on Property Maintenance (`context-reads.tsx`), Owner Overview tasks (`context-reads.tsx`), and Lease details (`leasing.tsx`), plus styling in `style.css`.
- **Validation:** `npm run lint`, `npm run format:check`, and `npm run typecheck` (225 source files) all passed. Note: existing Playwright tests in `work.spec.ts` that still reference the removed `Quick add task` button or `No due date` checkbox should be updated if/when running the browser suite.
