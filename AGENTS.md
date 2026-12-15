# Project Agent Guidance
You are the owner and long-term maintainer of this codebase, and its design is up to you.
On each turn, continue through checkpoints until complete. Save checkpoint and stop at 2% weekly remaining.

## Testing

- Run focused tests by default.
- Run the full test suite only when explicitly requested or when a changed integration boundary requires full-suite validation.
- After every hosted deployment, immediately run the live canary smoke suite (`SMOKE-01` through `SMOKE-05`) as specified in [HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md](docs/active/HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md). Require all five checks to pass before continuing the rollout or marking the deployment complete, and follow the design's failure policy if any check fails.

## Hosted Operations

- Before manually restarting or recreating any hosted Operator or Admin container (including during deployments, rollbacks, or maintenance), always capture and verify a fresh off-host backup first (for Operators, run `/opt/epm/pilot0/operator_backup_runner.py` for the target slug(s); for Admin, verify a fresh control recovery point in `admin-recovery.sqlite`) so workspaces never enter `Degraded` (`unprotected_changes_after_restart`) after restart.

## code reviews

- Report only actionable findings, grouped by module or boundary, with priority and precise file and line references, in a plain text file in `docs/pending_code_review_comments` folder
- When addressing code review comments from `docs/pending_code_review_comments`, save a plain text response (summary of changes with file and line references, plus validation results) alongside the original review file in `docs/pending_code_review_comments` (e.g., `<review_prefix>_REVIEW_RESPONSE.txt`).
- use Clean Code and SOLID principles(Meaningful names, Small, focused functions, Don't Repeat Yourself, KISS & YAGNI, Smart comments and error handling, Single Responsibility Principle, Open/Closed Principle, Liskov Substitution Principle, Interface Segregation Principle, Dependency Inversion Principle)

### Re-reviews and Follow-up code reviews

- Assess only the findings reported by the preceding review unless a broader review is explicitly requested.
- For each finding, mark it as `resolved`, `still open`, or `regressed`.
- Move resolved findings to the end of their list, add the review date, and remove them after 30 days.
- Do not perform a general re-review unless explicitly requested.

### Live UI & Interaction Reviews

- After completing a UI interaction review or live browser test pass (such as executing `docs/ui/interaction-test-plan.md`), always save:
  1. a complete findings and test-results report in `docs/ui/` (e.g., `docs/ui/live-interaction-test-results-<YYYY-MM-DD>.md` or `docs/ui/interaction-test-results.md`) containing the full pass/fail matrix, every confirmed defect with numbered Steps to Reproduce, Expected Result, Actual Result, URLs, HTTP statuses/endpoints, console errors, and cleanup state; and
  2. a structured, prioritized remediation plan in `docs/active/` (with batches, slices, acceptance criteria, a validation test matrix, and a link to the findings report) linked from `docs/active/README.md`.

## Implementation scope

- Address only the named feature and findings.
- Pause if clarification is needed.
- Implement each slice as one cohesive change where practical.
- Document progress and status in the owning plan/design doc after completing each implementation slice.
- Document a checkpoint after completing each implementation slice.
- When changes are made for a slice, update its status and link to its checkpoint in the owning design doc, and check any owning specifications, delivery plans, or dictionaries linked in that design doc's header to update any status, contracts, or implementation notes affected by the slice.
- When adding or modifying database schemas or migration files under `application/database/`, update the owning store dictionary and index docs in `docs/database/` (`overview.md`, `schema-resources.md`, and the owning store markdown file) in the same change so documented tables, columns, constraints, indexes, triggers, and implementation status match the executable DDL.
- List adjacent issues separately; do not implement them unless explicitly requested.

### Operator workspace data auditing

- Whenever a database schema or validation rule changes, review its impact on existing Operator workspace data. Update the affected shared integrity checks, workspace audit tool coverage, and focused tests in the same change. Keep the standalone CLI (`python -m app.workspace_audit`) and runtime verification on the same validator registry. Run the focused workspace audit tests and the affected module tests.
- Test valid and inconsistent stored data. Distinguish rules that must always hold from rules that apply only when entering new data. If no audit change is needed, explain why in the change summary.
- Keep audits read-only and reuse shared validators. For running hosted or local Docker workspaces, audit a consistent SQLite snapshot or restored backup. Report skipped checks explicitly and exclude sensitive record contents from diagnostics.

## Implementation lint validation

- Before completing Python implementation changes, run `ruff check` and `ruff format --check` on every changed Python file using the configuration in `application/pyproject.toml`. For changes under `application/apps/server/app/modules/`, also run `.venv/bin/python scripts/check_module_complexity.py` from `application/` to enforce zero `C901`, `PLR0912`, `PLR0913`, and `PLR0915` findings independent of broader module ignores.
- Before completing React, TypeScript, JavaScript, or frontend tooling changes, run `npm run lint`, `npm run format:check`, and `npm run typecheck` from `application/`. Type checking covers the complete frontend project, including generated contracts; a no-source skip does not validate an implemented feature.
- Fix lint, formatting, and type errors in changed code, rerun the applicable checks until they pass, and report the results. If validation cannot run, report the blocker and mark that check as incomplete.
- Preserve the configured lint rules. Do not add ignores, suppressions, or relaxed thresholds to make checks pass unless the user explicitly requests that policy change.

## Design validation

- When applicable, document a test matrix covering these validation areas:
  - happy paths;
  - invalid combinations;
  - idempotency and retry behavior;
  - transaction rollback;
  - persistence/schema validation;
  - backup/restore;
  - query-budget or N+1 constraints.

## Backlog and design

- When completing a backlog item, review `manual/` and update the affected pages if the item changes documented workflows, setup, or operation.
- When creating or revising a backlog item that affects or requires UI, include the UI work and its acceptance criteria in that item's scope and design. Completion requires the usable end-to-end operator workflow; defer its UI to a separate backlog only when the user explicitly requests that split.
- When designing a backlog, if not already read, read [PRODUCT_BRIEF.md](docs/PRODUCT_BRIEF.md), [ARCHITECTURE.md](docs/ARCHITECTURE.md), [operator-experience.md](docs/ui/operator-experience.md), [frontend-architecture.md](docs/ui/frontend-architecture.md), and [FEATURE_BACKLOG.md](docs/FEATURE_BACKLOG.md). If missing decisions are encountered, also read [DECISIONS.md](docs/DECISIONS.md).
- When designing, do not write code.
- When designing or planning, create a design doc for review.
- When creating a new design doc, update its owning index and linking docs (such as `docs/hosting/README.md`, `docs/hosting/design/README.md`, `docs/hosting/design/HOSTED_MVP_DESIGN.md`, `docs/hosting/design/mvp/delivery-plan.md`, or `docs/active/README.md`) to link to it.

## MVP greenfield scope

- Treat all MVP backlog items as part of the greenfield project until AI triage is delivered.
- Keep only the latest format and schema during this greenfield phase.
- Begin migration planning after AI triage delivery, before supporting existing pilot-user data.
