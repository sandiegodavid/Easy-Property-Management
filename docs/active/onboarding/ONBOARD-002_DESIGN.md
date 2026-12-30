# ONBOARD-002 · Record existing tenancies and start rent tracking

**Accepted MVP design · planned.** [Journey and gates](README.md) · [Backlog](../../FEATURE_BACKLOG.md) · [Portfolio setup](ONBOARD-001_DESIGN.md) · [Tenants](../../modules/tenants.md) · [Leases](../../modules/leases.md) · [Finance](../../modules/finance.md) · [Financial cutover](ONBOARD-003_DESIGN.md)

A manager joining July 18 can record an agreement that began January 1 of the previous year and start monthly tracking August 1. Preserve the original term. Earlier periods remain outside coverage. No automatic arrears, paid-through assumption or deposit receipt follows from recording the lease.

## From occupied unit to recorded agreement

1. In **Portfolio setup → Active tenancies**, show occupied rentals with no linked agreement, existing leases, conflicts and units needing confirmation. Occupancy is an observation. It cannot establish contractual participants or debt. Allow a maintenance-only customer to defer this step. Link back from Leasing and the unit.
2. Offer prefill from explicitly selected, still-authorized rent-roll columns. Show source and coverage, including omitted information. If a source expired, request the missing information again. Reuse temporary preparation, expiry, revision and deletion rules. Avoid copying raw rows into persistent drafts. No AI, bulk lease execution or automatic Tenant creation.
3. Resolve people using Parties and Tenant services. Require name and proposed rental association, allow contacts and co-tenants to be supplied later in preparation. Confirm matches and roles individually. Link existing identities without overwriting. Require explicit confirmation before creating an official profile. Profile creation alone grants no tenancy, access or financial responsibility.
4. A restricted specialist can assemble a handoff proposal. Keep it in shared preparation until reviewed. Link to authorized existing records. If retaining a signed lease, separately confirm permanent evidence storage and use FILE. Display **Draft awaiting confirmation**, **Agreement recorded · document pending** or **Agreement recorded · document attached** based on facts. No ID collection through spreadsheets or assisted entry.
5. The Primary chooses **Record existing signed lease**. Review original agreement/signing date, term, property and unit, actual occupancy, participants, roles and effective periods. Show source document or require a recorded explanation of the basis for entry. Require explicit confirmation that the agreement was already signed. Resolve missing required contract terms through existing validation. Show missing identification as information. Never imply verification.
6. Preview differences between observed occupancy and the claimed move-in. Use existing confirmation for compatible manual occupancy. Route conflicting vacancy, overlaps and inaccurate dates to their owning records. Support fixed or continuing arrangements only where representable. An expired contract with someone still present needs explicit current terms or manual review. Never infer renewal, extension, vacancy or conversion to month-to-month.
7. Show the recorded agreement and a separate **Start rent tracking** action. Keep deposit and opening-position review independent. A failed schedule step leaves a valid agreement and an actionable gap.

## Command and data boundaries

The current Tenant API permits a profile without ID, the standard form requires one, and lease execution checks every participant. S9 introduces a narrow existing-agreement path. The Tenant entry surface for this path accepts missing ID. Preserve new signing and renewal prerequisites. Official-ID recording remains in its protected ordinary workflow. No caller-controlled validation bypass.

| Operation | Owner and contract |
|---|---|
| Prepare | Onboarding stores temporary candidate IDs, unit and source references, revision, preparer and unresolved choices. Show only the assigned project to the specialist. |
| Confirm parties and draft | Primary reviews selected identities. Reuse existing Party, Tenant and Lease commands with stable keys, current revisions and confirmation receipts. Deliberately saved profiles/drafts survive a later lease conflict. Surface them for reuse. |
| Record agreement | Dedicated Primary-only Lease command requires existing signed origin, actual agreement date, attestation, evidence reference or explanation, draft revision, participant and term references, occupancy decision, Space revision and request key. Persist immutable origin and attributable recording time separately from actual dates. |
| Commit | Recheck live custody and workspace fences, participant eligibility and all ordinary non-ID execution guards. Use the existing complete Portfolio timeline operation once. Commit lease, origin, occupancy, original result and correlated audits atomically. No financial write. |
| Reconcile | Query original receipts after unknown outcomes. Changed terms or occupancy require fresh review and key. Never relabel an existing lease to erase missing ID checks. Restore invalidates temporary approvals. |

Use server-owned authorization on the standard and onboarding routes. Keep the specialist execution prohibition effective everywhere. Extend the shared integrity registry to distinguish a valid historical recording from inconsistent origin, missing attestation or invalid participant evidence. Treat signing-time checks separately from later profile changes. Update domain contracts, schema dictionaries and audit CLI tests with S9.

## Forward rent tracking

Finance owns schedule preview and synchronization. Suggest the next complete period using each lease's local calendar, actual cadence, due rule and anchor. Offer a workspace suggestion, per-lease overrides and an explicit current-period choice after reviewing any payments already received. Confirm rent amount, frequency and anchor plus all required term rules. Resolve missing terms before enabling synchronization.

Show first included dates and expected amounts, existing or conflicting periods, the excluded date range and any known prior-position gaps. Bind confirmation to the selected term, ledger revision and preview. Reuse existing synchronization through the authorized operator. The specialist can guide but cannot post. A changed preview, void or gap requires review. Retry with the original command key after a lost response. Preserve the cutoff on extension. No automatic historic expectations, payments, notices or late fees.

> Rent tracking starts August 1. Earlier payments, unpaid rent and deposits are outside this coverage. Review any payment already made for August before treating it as outstanding.

Distinguish a scheduled charge from a verified outstanding amount. Flag affected periods with unresolved prepayments for review before collection prompts. Display coverage with tracked totals on Home, Money, lease detail and setup. Count tracked occupied units from current source reads, identify unknown occupancy separately and avoid a portfolio-wide percentage with missing coverage. Prior arrears require [ONBOARD-003](ONBOARD-003_DESIGN.md). Do not block unrelated property or maintenance work.

## Implementation and acceptance

| Slice | Deliverable | Sessions |
|---|---|---:|
| S9 Existing agreements | After 001, TEN-001, LEASE-001, Portfolio and FILE. Deliver unit navigation, reusable candidate preparation, contact/identity review, missing-ID policy, evidence disclosure, Primary command, occupancy reconciliation and end-to-end audit. | 7–13 |
| S10 Rent start | After S9 and FIN-001. Deliver per-lease cutoff preview, confirmation, sync, incomplete coverage, dashboard and queue behavior. Qualify forward-only rollout independently of opening balances. | 5–9 |

| Validation | Required cases |
|---|---|
| Happy paths | Two tenants without ID on an existing documented lease, explanation without upload, compatible manual occupancy, weekly and monthly cutoffs, current period with reviewed receipts. |
| Invalid and unauthorized | New signing without ID, specialist execution via ordinary route, invalid dates, missing explanation, archived participant, unsupported holdover, conflicting vacancy and changed owner coverage. |
| Idempotency and rollback | Lost response at each step, duplicate submission, stale term or ledger, failed timeline operation rolls back lease effects, failed synchronization leaves agreement intact. |
| Persistence and restore | Reject malformed origins and inconsistent source links in shared audits. Preserve recorded agreements, evidence and schedule boundary after restore. Clear temporary approval. |
| UI and query budget | Partial setup across devices, unknown denominators, gap visibility and no invented reminders. Batch-load participant and coverage facts per page. Measure 100 units without per-unit read loops. |
