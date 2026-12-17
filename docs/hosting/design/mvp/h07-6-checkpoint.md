# H07.6 — Invitation delivery and reissue

Implemented for development on 2026-12-15. [Design](automated-provisioning.md#delivery-and-first-sign-in) · [Admin outbox](../../../database/admin-operations.md#invitation_outbox) · [Local Docker](../../../../application/deploy/hosted-mvp/local-test/README.md#provisioning-profile)

**Live mail and automatic admissions stay disabled.** No hosted configuration, credentials, DNS or live stores changed. Pilot 0 still uses manual onboarding. No change to the operator manual.

## Delivery

1. Ready queues an encrypted generation. One sender per deployment restores the Admin checkpoint and verifies the watermark, authorization, assignment, epoch, recipient and sealed generation. It checks projection and recovery readiness before reservation and again before submission.
2. Reserve once per generation against the rolling 24-hour budget. Verify dispatch intent in a separate recovery store before sending. Keep provider calls outside registry transactions. Record outcomes without message bodies or tokens. Missing or conflicting evidence on startup blocks dispatch for review.
3. Resend is the hosted candidate. A lost acknowledgement uses the original request and [idempotency key](https://resend.com/docs/dashboard/emails/idempotency-keys) within 24 hours less one minute. After that, hold the unresolved outcome. Never create a new generation automatically. The candidate verifies [signed notifications](https://resend.com/docs/dashboard/webhooks/verify-webhooks-requests) and matches the dispatch tag and provider receipt. Provider acceptance and delivery confirmation are separate states.
4. In Admin, use **View progress**. Review bounces with support. Reissuing requires recent MFA, an eligible unbound assignment and no unresolved claim. Confirm the same address. The transaction revokes the prior link, advances the assignment revision and queues a new protected generation without repeating setup. Duplicate requests reuse the result. Limit successful reissues to one per minute per assignment.
5. The local sender has no network transport. After delivery, **Open test inbox** shows the recipient, generation and expiry. **Open invitation** exchanges a one-use, host-bound code within 60 seconds. Verification leaves the invitation unclaimed and business access closed. H07.7 owns authenticated claim and activation.

## Focused validation

| Area | Result |
| --- | --- |
| Mail delivery and private socket | 7 passed. Includes lost acknowledgement, cutoff, quota, forged and duplicate callbacks, bounce, checkpoint and projection refusal, journal mismatch, stale MFA, rollback, replay, wrong host, superseded and expired handoffs. |
| Provision worker, Admin HTTP, control and assignment recovery | 37 passed |
| Automation schema | 5 passed |
| Hosted recovery integration | 1 passed. Real backup and isolated restore with filesystem storage, simulated host projections and fake Resend transport. |
| Isolated Docker | 1 passed. Empty and synthetic workspaces, encrypted inbox delivery for both, business denial and cleanup. The test drove the sender outside the containers through the private gateway probe. |
| Admin Playwright component tests | 3 passed. Local and hosted progress, inbox visibility, controlled reissue and existing manual flow with mocked HTTP. |
| Static checks | Ruff and format checks on 17 Python files, zero module complexity findings, frontend lint, formatting and typecheck passed. Both Compose profiles validated. |

## Qualification before live delivery

Keep the hosted transport and webhook ingress disconnected. Qualify sender-domain ownership and authentication, protected credentials, isolated sender supervision, reviewed email content, actual budget, authorized egress and authenticated callback routing. Verify live same-key replay, delivery, bounce, suppression, projection acknowledgements, off-host journal availability and restore fencing with approved test recipients. The isolated tests do not certify a live provider or a full browser-to-claim deployment. Complete H07.7 and the rollout gates before enabling automatic onboarding.
