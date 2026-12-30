# Leases, renewals and termination

**Planned [ONBOARD-002](../active/onboarding/ONBOARD-002_DESIGN.md).** A separate Primary command will record an already signed agreement with immutable origin, evidence or explanation and occupancy review. Ordinary execution checks stay in place.

## Responsibility and records

Leases owns a contract for one rentable Space, effective term snapshots, Tenant participants and roles, renewal options, and negotiated termination cases/proposals. Files owns documents. Inspections owns condition evidence. Portfolio owns physical occupancy; Finance owns money expectations and actual receipts.

Contract start/end and actual occupancy/move-out are separate. Term and occupancy end boundaries are exclusive; conversion to an inclusive last financial responsibility date belongs to Finance. A signed contract ending does not automatically declare the Space vacant.

## Lifecycle and coordination

Drafts can be edited and their initial terms/participants maintained. Execution checks active property/rentable Space, required terms and participant roles, active Tenant profiles with at least one recorded masked official ID each, and a valid nonoverlapping occupancy timeline. Official-ID eligibility is read through the Tenant-owned transaction-aware port, not Tenant persistence imports. Missing inspections generate attention without blocking truthful execution or move-out.

A draft patch can carry a bounded set of participant date changes alongside new contract and occupancy dates. The service checks membership and resulting ranges before writing, records each changed participant under the same Lease command, and retains existing participant and term IDs. An invalid change leaves the draft and its children intact.

Execute/end/terminate/void and renewal transitions coordinate through the Portfolio-owned complete source-timeline operation. The Lease revision protects contractual state and the independent Space revision protects occupancy. Domain effects, timeline, immutable command result and correlated audits commit or roll back together. A missing or incompatible owned timeline conflicts; it is never guessed or incrementally patched into a false success.

Renewal options record proposed dates, decision/deadline context and operator decisions. Renewal does not silently overwrite prior terms or prior financial expectations. A termination case records the request, versioned proposals, acceptance and explicit completion. Accepted fee/rent-responsibility terms are context for separate Finance workflows, not automatic payment or receivable creation. A normal lease end or eligible void withdraws any unresolved termination request and open proposal, preserving their history. An accepted agreement requires rescission before a lease can be voided. Only accepted agreements on executed leases and completed agreements on terminated leases supply Finance with termination rent-responsibility terms.

The immutable draft creation receipt records the predecessor lease and exercised renewal option when supplied. The write transaction enforces one non-void successor and keeps voided attempts in history. A signed renewal with a matching fixed-term boundary and the same primary participant hands off Portfolio occupancy at that boundary, including when signing is recorded later. If there was a recorded vacancy, signing follows the new-tenancy path. Prior finance records and decision history remain available.

The signing command uses the rental’s local date to select the occupancy review. A past move-in can use an unrecorded span or compatible manual occupancy after explicit confirmation. A sole current manual occupied period can confirm the same tenancy after an unrecorded span. Correct an erroneous vacancy at its source before signing. The signing transaction keeps superseded records in History and commits the lease, occupancy, and recovery receipt together. Past contract end dates are accepted. Actual move-out and Money setup are recorded separately.

Replacement termination proposals keep the prior agreement effective until confirmation. Withdrawing a pending replacement leaves that agreement in effect. A rescission restores the ordinary contractual rent rules while retaining the agreement's history. A recorded move-out can be corrected after the occupancy and dependency checks pass, with an immutable receipt and correlated audits. Finance owns the bounded lease exit summary and the read-only preview of rent and checks under a proposed agreement. If an accepted agreement omits its rent-responsibility date, Finance uses the agreed end subject to the original term boundary.

**Record early move-out** records the actual first vacant day in Portfolio and in the retained Lease command. The signed contract and rent terms stay in effect. An operator can correct or remove an erroneous early vacancy before lease closure if later occupancy, inspection, and Finance dependencies allow it. Later lease closure uses the recorded date without adding a second vacancy. Finance uses applicable agreement dates or the contract boundary rather than capping rent when the early vacancy is first recorded.

## Documents, reads and recovery

`/api/leases` provides draft and lifecycle commands, participant and renewal children, termination cases, detail and a bounded `/directory`. Action readiness reads the current Lease and Space revisions, signing prerequisites, correction and void blockers, and linked predecessor or successor. Literal directory and operation routes precede dynamic record routes. Mutation responses expose the original operation identity. Key and ID lookup return committed original results after later lifecycle changes.

Action readiness identifies the source areas for correction and void blockers. The property lease summary reads a bounded latest-first draft preview and a total per rental, independently of the visible lease page. Operating-note correction reads the original note by lease and note ID, while the command retains supersession history.

Lease documents use registered File link policies and retain evidence history. Child commands verify membership and share Lease revision. Inspection revision remains independent, and an Inspection failure cannot erase an already committed Lease.

## Developer workflow

Start with Lease use cases and the Portfolio source-timeline port. Read [Inspections](inspections.md) for walkthrough attention, [Finance](finance.md) for explicit rent synchronization, and [Files](files.md) for document publication. Preserve independent authority and avoid implicit finance or inspection writes during contract changes.

DASH-001's [lease attention reader](../../application/apps/server/app/modules/leases/infrastructure/attention_reader.py) supplies bounded review facts on the caller's read transaction using Portfolio-owned calendar/occupancy relations. An exercised renewal is not a confirmed successor; recorded move-out closes review. See the [Slice 6 validation matrix](../archive/validation/DASH-001_CONTRACT_EXAMPLES_COMPLETED_2026-10-14.md#slice-6-lease-review-attention) for eligibility, continuation and query bounds.

## Browser workflow boundary

Lease browser workflows cover residential/commercial drafts, participants, USD rent/deposit terms, execution, renewal, termination negotiation/completion and move-out with independent Lease/Space revision checks. Milestones distinguish contractual dates from physical occupancy. Current Space status is a separate bounded read with its own unavailable state; its failure does not hide Lease facts. Inspection attention remains in the existing related-inspections section. Rent setup remains an explicit Finance step. Bounded directory continuations retain filters on changed-view restart.

Lease and termination-case document panels open the shared, context-bound FILE-001 upload form. Unfinished forms require the original bytes to be reselected; interrupted responses reconcile the original operation instead of uploading again. Upload completion returns to Lease detail without changing its revision or lifecycle. Active unavailable documents remain visible without a download action; metadata/history is fetched only when selected and retains archived associations. Termination detail displays request explanations, proposal versions, fees, conditions, access arrangements and decision dates without inferring an agreement or move-out. See the [workflow guide](../ui/workflows.md) and [browser validation](../ui/validation.md).

## Implementation map

- [Domain values and invariants](../../application/apps/server/app/modules/leases/domain).
- [Use cases and application ports](../../application/apps/server/app/modules/leases/application).
- [HTTP contracts](../../application/apps/server/app/modules/leases/api).
- [Persistence and source adapters](../../application/apps/server/app/modules/leases/infrastructure).

Persistence identities below are read from the current models. Column definitions, checks and indexes live in the linked models and the [current baseline](../../application/database/sqlite-migrations/versions/0001_initial_schema.py); update them together.

| Tables | Model definitions |
| --- | --- |
| `leases`, `lease_command_operations`, `lease_term_versions`, `lease_term_recurring_charges`, `lease_participants`, `lease_renewal_options`, `lease_termination_cases`, `lease_termination_proposals`, `lease_operating_notes` | [sqlalchemy_models.py](../../application/apps/server/app/modules/leases/infrastructure/sqlalchemy_models.py) |

## Validation

LEASE-001 acceptance was completed on October 12, 2026. The [completed acceptance record](../archive/designs/LEASE-001_DESIGN_COMPLETED_2026-10-12.md) contains the focused validation matrix and command results. Executable specifications:

- [test_command_readiness.py](../../application/apps/server/app/modules/leases/tests/test_command_readiness.py).
- [test_leases.py](../../application/apps/server/app/modules/leases/tests/test_leases.py).
- [leasing-inspections.spec.ts](../../application/apps/web/tests/leasing-inspections.spec.ts).

Use the [shared validation matrix](../platform/persistence.md#validation-matrix) when changing this boundary. Browser acceptance is recorded in [browser validation](../ui/validation.md). Separate Inspection and Finance backlog acceptance remains in [active work](../active/README.md).

## Planned portal publication

[PORTAL-001/002](../active/PORTALS_IMPLEMENTATION_PLAN.md) add operator-reviewed publication of authorized lease terms/documents to tenants and owners. A published read does not grant contractual editing or expose private participant evidence. Lease remains contractual authority; [Finance owns late-fee calculation and assessment](late-fees.md) against confirmed terms and PAY-001/002 own payment execution. These follow HOSTED-001 and are not part of Pilot 0.

## Signed clauses and operating notes

The initial term records the optional proration method (`actual_days`, monthly-only `thirty_day_month`, or `none`), notice and fixed-term ending clauses, deposit return window, interest rate and reference, and structured recurring add-on charges (`lease_term_recurring_charges` — pet rent, parking, storage, utility, other) that Finance snapshots into created rent periods. Lease-level signed clauses cover utilities, occupancy limits, use policies and applicable insurance. Notice and fixed-term clauses describe the contract; existing actions still govern renewal, vacancy and rent responsibility. Renewal drafts offer applicable signed values for review.

The signed clauses are read-only after execution. An open signed lease can add a separate internal operating note. Corrections append a replacement to its history. Record and read notes through the lease-scoped `/operating-notes` paths. The command shares the Lease revision and original-result recovery. History reads are bounded and do not mutate Finance.
