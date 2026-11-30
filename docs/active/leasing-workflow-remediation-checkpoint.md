# Leasing workflow remediation checkpoint

[Remediation plan](leasing-workflow-remediation.md) · [Operator manual](../../manual/leases-and-inspections.md)

| Slice | Delivered |
| --- | --- |
| Find and create a lease | Leasing filters by named property, rental, tenant, and status. The rental filter participates in the existing directory cursor scope. Drafts start with the property and rental and use tenant name lookup. Choosing a property with exactly one active rental selects it automatically. Properties with multiple active rentals require an explicit choice. Selecting a rental defaults the editable lease type to Residential for homes and Commercial for offices and suites. Resumed, renewal, and replacement drafts retain an existing type. New drafts default the first participant to Primary tenant or Business signatory based on the lease type. Manual and existing roles are retained. New occupancy and first-participant start dates follow the lease start until edited. The first participant’s end date follows the last covered day until edited, using an exclusive end in storage. Existing dates are retained. Monthly rent defaults to an editable due day of 1. Weekly rent hides and omits the day of the month. Optional dates and notes can be cleared directly in the draft fields. The Participants heading includes Add participant. Individual rows use singular headings with the lower-emphasis Remove participant action. Each row starts with tenant lookup and role, followed by two date fields that share a line when there is room. Draft rent and deposit accept exact USD amounts and keep integer cents in the request. New lease drafts set USD automatically and ask for new amounts when a copied or resumed draft used another currency. Fixed terms use the final covered day in the form and the existing exclusive boundary in storage. Selected IDs and valid amounts use the existing unfinished-form recovery. |
| Show the next action | Draft signing highlights the data gaps visible from the lease and rental records. Edits sit with the dates, terms, participants, and documents they change. Signed leases retain server-side eligibility checks when corrections or voiding are submitted. |
| Connect rent and reporting | Signed leases offer schedule setup, a retry after a failed schedule read, or a direct link to existing rent. Lease transactions remain available for ended and terminated leases. The reporting handoff links to the property with the selected date range. |
| Guide renewal and exit | Exercised options open a separate reviewable draft prefilled from the option and prior lease. Negotiated termination offers acceptance only with an open proposal and one completion action after acceptance. The move-out handoff opens lease-filtered Deposits. |
| Simplify inspections | The lease offers Start or Resume for the relevant inspection type, and offers condition comparison once both prerequisite reports are finalized. The report and deposit operations retain their separate save and confirmation paths. |

## Validation

- 37 focused Playwright tests passed across Leasing, inspections, the Home return path, Money, and the saved lease draft. The focused draft regression also covers a single active rental, multiple active suites, and a sole active suite alongside an archived suite.
- Three focused server tests passed for directory filtering, bounded reads, and continuation scope.
- Frontend lint, formatting, type checking, wheel packaging, and generated contract checks passed. Ruff lint and formatting passed for the changed Python files.

The backend continues to enforce participant identity, occupancy, and financial activity restrictions at submission. The reviewed scope is local and uses disposable test records.
