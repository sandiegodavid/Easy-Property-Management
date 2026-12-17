# H07.2 · Reviewed admission and Pending detail

**Implemented and tested in development. Rollout disabled.** [Scope and acceptance](automated-provisioning.md#ordered-implementation-slices-and-acceptance) · [H07.1 foundation](h07-1-checkpoint.md)

Changes are in the current working tree with the uncommitted H07.1 foundation. No deployment, store reset, container restart, email, worker dispatch or business access change. Keep rollout disabled. The hosted and local startup paths supply a deployment, but neither supplies the new qualification inputs. Only isolated tests currently exercise qualified admission.

## Implementation

- Admin registry adds retained admission attempts and coalesced capacity refresh requests in the greenfield baseline. The new v4 gateway allowlist adds preview, resolve-or-close and refresh. Existing versions remain unchanged.
- The authenticated Admin routes and reviewed_admission.py validate server-pinned releases, Free policy, optional sample, eligibility, ownership and capacity. A 15-minute preview binds both UUIDs, principal, profile, deployment and decision hashes. Create rechecks the decision under the Admin writer and commits the assignment, component, commitment, operation, job, event, authorization and audit together. A retained result is resolved before checking expiry.
- ReviewedOperator.tsx provides editable draft, review, local confirmation, Pending handoff and tab recovery using opaque IDs only. The original tab retains the draft during MFA renewal. Local confirmation is enforced on the server. Review changes are reported by category.

- Capacity refresh records one coalesced request. Only a newer complete measurement collected after or at the request clears it. The request never extends freshness. The host observer remains a separate rollout dependency.
- Startup checks attempt and job scope. The [Admin dictionary](../../../database/admin-operations.md#admission_attempts) documents the retained attempt, per-input decision hashes and refresh request.

## Focused validation

| Checks | Outcome |
| --- | --- |
| Admin control, HTTP, H04 bootstrap and hosted schema | 171 passed. Includes last-slot contention, changed sample rejection, explicit confirmation, unauthorized requests, Free-only admission, stale capacity and MFA, adoption of a newer measurement, rollback and idempotent replay. |
| Host-agent manual provisioning | 4 passed separately to isolate fixture registration. |
| Admin Playwright components | 7 passed with mocked HTTP. Covered hosted review and MFA recovery, local test confirmation, missing bundle, lost create response, offline retry, 404 and lost closure response after reload. |
| Static checks | Ruff lint and formatting on 14 Python files, zero module complexity findings, frontend lint and formatting, TypeScript (269 files) and git diff checks passed. |

## Handoff

H07.3 owns the supervised worker, controller and retry timeline. Supply fresh trusted qualification evidence through server composition only when the adapters and rollout gates are verified. The v4 policy must be selected explicitly. No deployed gateway, live Google authentication, mail, backup or host measurements were exercised. Pilot 0 procedures and the existing user manual remain unchanged.
