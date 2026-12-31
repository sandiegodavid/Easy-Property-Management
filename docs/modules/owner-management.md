# Owner operational concerns

## Responsibility

An owner concern is a distinct client-owner rental, Lease, Tenant or vacancy concern for a Property. It owns reporter context, raised-time evidence, status, handling and resolution. It does not own money, communications, Tasks or Lease/occupancy truth.

## Context and lifecycle

Select an effective client-owner Party for the raised context; retained historical selection follows explicit confirmation rules. Never fabricate a local-operator owner Party. Typed Space/Lease/Tenant context must belong to the selected Property and remain meaningful at the relevant date.

Statuses are `open`, `in_progress`, `resolved` and `dismissed`, with explicit reopening and reasons. Source-linked interactions are projected from Communications. Optional linked follow-up is a Task-owned action. Task completion never resolves the concern; resolving a concern never changes occupancy or Finance.

## Commands and reads

Create/patch/lifecycle/follow-up commands share concern revision, key and immutable original receipt. Validate cross-module context inside the writer transaction. Follow-up creation retains its Task effect with the concern command, not an independently guessed retry key. Lists/detail and batched source facts are bounded and retain historical context.

`/api/owner-concerns` supplies source workflows; ID/key operation endpoints provide recovery. General activity uses redacted policy and contextual history explains full decisions. [Operator](operator.md) composes owner views while this module retains source authority.

The [DASH-001 attention reader](../../application/apps/server/app/modules/owner_management/infrastructure/attention_reader.py) classifies unresolved concerns from explicit owning follow-up operations, with bounded Task/reminder previews and retained owner context. Generic related Tasks do not establish waiting; terminal concerns do not terminalize their Tasks. See the [Slice 7 validation matrix](../archive/validation/DASH-001_CONTRACT_EXAMPLES_COMPLETED_2026-10-14.md#slice-7-owner-report-and-concern-attention).

## Browser workflow boundary

Concern browser records provide context/history, lifecycle and linked follow-up through source commands and Operator recovery. Task completion never resolves a concern and resolution never changes Lease or Finance state. See the [workflow guide](../ui/workflows.md) and [browser validation](../ui/validation.md) for implementation and evidence entry points.

Discovery starts from the Owners directory's **Owner concerns** link or the existing concerns section in an Owner overview. That section provides owner-filtered browsing and **Record concern** with the owner preselected; source relationship validation remains authoritative. Maintenance keeps its sidebar label and exposes **Issues | Owner concerns** page tabs as a secondary entry point.

The directory defaults to active concerns. Its Needs action and Waiting views reuse the Home attention reader and its explicit follow-up relations. The endpoint supports subject search, status and source filters, with bounded pagination and batched task and conversation summaries. Lease choices are restricted to the property and suite in the lease directory query. When an owner is selected, the relationship is checked against that property before choices load. Current and historic lease concerns can use executed, ended, or terminated lease records. Tenant concerns still require an effective participant.

Ordinary intake uses the server-assigned recorded time and effective relationships on the property’s local date. The browser offers current client owners, active rentals, lease periods and named participants. Corrections use the replacement path for a dismissed concern with no successor. The original concern, its tasks and its conversation history remain available. A replaced concern cannot be reopened. The domain retains its separate rules for explicitly historical submissions.

Duplicate conflicts show up to 20 candidate summaries and full-record links. Separate review keeps the same draft and requires a reason. The rejected attempt is closed before the form prepares a new submission. Detail distinguishes reported facts from current source facts and provides linked conversations and active-first follow-up summaries. Reconciliation presents the immutable original receipt. Current detail and directory reads can include richer task presentation fields.

A saved concern accepts supporting documents through the Files upload and recovery workflow. The Owner Concern file-link policy validates the target and purpose and allows up to 20 active attachments. Listing, opening and downloading attachments use the Files authorization boundary.

Link existing conversation searches the subject of current recorded conversations connected to the concern’s property. The association is an idempotent write keyed by the concern and conversation IDs. It appears on both records and in the concern’s audit history. Message content, recorded time, original source and lifecycle revisions are preserved. An operator can unlink an association added after recording using its link identity and an audit reason. Repeating removal of a prior link cannot remove a new association.

## Implementation map

- [Domain values and invariants](../../application/apps/server/app/modules/owner_management/domain).
- [Use cases and application ports](../../application/apps/server/app/modules/owner_management/application).
- [HTTP contracts](../../application/apps/server/app/modules/owner_management/api).
- [Persistence and source adapters](../../application/apps/server/app/modules/owner_management/infrastructure).

Persistence identities below are read from the current models. Column definitions, checks and indexes live in the linked models and the [current baseline](../../application/database/sqlite-migrations/versions/0001_initial_schema.py); update them together.

| Tables | Model definitions |
| --- | --- |
| `owner_concerns`, `owner_concern_follow_up_operations`, `owner_concern_command_operations` | [sqlalchemy_models.py](../../application/apps/server/app/modules/owner_management/infrastructure/sqlalchemy_models.py) |

## Validation

Source workflow acceptance completed October 13, 2026; see the [completed matrix](../archive/designs/OWNER-004_DESIGN_COMPLETED_2026-10-13.md). Review feedback is in [concern-context.tsx](../../application/apps/web/src/workflows/concern-context.tsx) and real-workspace browser proofs in [work.spec.ts](../../application/apps/web/tests/work.spec.ts).

- [test_command_readiness.py](../../application/apps/server/app/modules/owner_management/tests/test_command_readiness.py).
- [test_owner_concerns.py](../../application/apps/server/app/modules/owner_management/tests/test_owner_concerns.py).

Use the [shared validation matrix](../platform/persistence.md#validation-matrix) when changing this boundary. Core browser acceptance is recorded in [browser validation](../ui/validation.md); later capability acceptance remains in [active work](../active/README.md).

## Planned owner submission

[PORTAL-002](../active/PORTALS_IMPLEMENTATION_PLAN.md#portal-002--owner-slices) adds owner-granted concern submission, tracking and published responses with matching operator handling. Reuse this module's source lifecycle and reporter validation; portal access does not permit editing lease/money facts or reading internal notes. Owner rent, payment and reports compose their owning sources, rather than becoming concern records. This is planned follow-up after hosting, not Pilot 0 functionality.

## Planned statement concerns

[OWNER-001](../active/owner-accounting/OWNER-001_DESIGN.md) can supply a recipient-authorized reference to an exact statement version, property, item or shared document. Use OWNER-004 and later PORTAL-002 to track the question and response. A concern never edits an amount, grants disclosure or reopens a completed payout.
