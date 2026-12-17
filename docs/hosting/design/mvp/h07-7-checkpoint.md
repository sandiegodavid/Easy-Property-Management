# H07.7 · First sign-in and automatic activation

Implemented for development on 2026-12-16. [Design](automated-provisioning.md#claim-reservation-and-recovery) · [Local profile](../../../../application/deploy/hosted-mvp/local-test/README.md#provisioning-profile) · [Browser results](../../../ui/h07-7-claim-validation.md)

**Live delivery and automatic hosted admissions remain disabled.** No hosted deployment, provider submission, real Google login, production store change or hosted restart occurred. The synthetic identity pages are confined to the local Docker profile. The existing manual Pilot 0 procedure remains in effect.

## Delivered

- Central sign-in checks the managed Google session, verified invited email, issuer, browser, assigned origin and current generation. The local inbox exchanges its encrypted invitation for short-lived, single-use tickets tied to the assigned host, callback, epoch and browser nonce. An incorrect account offers **Switch account**.
- The [Admin outbox](../../../database/admin-operations.md#invitation_outbox) reserves a single claim before dispatch. The initial source command binds the subject with access disabled. Only a matching receipt permits the central transaction to consume the invitation, publish the subject and retain activation intent. Enable uses a distinct stable command. The [source](../../../database/operator-access.md#access_meta--h03h04) retains the assignment revision. The shared listener tracks protected registrations and resolves the current binding per request.
- Startup and **Check again** reconcile interrupted operations. A lost reply prompts original-command lookup. An unavailable lookup cannot authorize redispatch. When the original is absent the source checks again under the same writer fence as the revision, binding and receipt mutation. Reauthentication can resume a retained claim for the same verified subject. A fresh assignment still requires the invitation.
- Admin shows Activating, Active, Needs attention or Access disabled. Pre-dispatch expiry or refusal invalidates the generation. Reissue requires current eligibility. Conflicting evidence or possible partial effects stay closed for investigation. No progress action grants a browser session.

## Verification boundaries

| Area | Evidence |
| --- | --- |
| Backend | 85 passed. Focused central login, HTTP, handoff, startup, claim, mail, assignment host, directory and workspace audit tests. Includes two simultaneous subjects, wrong proof, reissue exclusion, interrupted activation, rollback after binding, missing receipts, expiry, refusal, disable during bind and enable, and refresh without restart. |
| Persistence | Five focused hosted schema tests passed. Fresh Admin and Operator access stores only. Neither store is part of property-management.sqlite. The business audit registry and CLI require no changes. |
| Browser | Six Playwright component tests passed with stubbed Google and Admin endpoints. Includes same-attempt retry, expired-session restart and native handoff. |
| Docker | One isolated Chromium test covers empty and seeded assignments, denied access before claim, account mismatch and retry, Home, Settings, bootstrap and two Active records. The sender uses a copy of the test registry and journal. The harness pins a disposable image and removes child containers and volumes. |
| Recovery and scale | The hosted fixture exercises recovery verification with simulated provider and private relay calls. Directory summaries use the existing joined page read. Full restore, rollout, timing and multi-operator endurance qualification remain in H07.8. |
| Static checks | Ruff check and format check on 28 Python files, zero module complexity findings, frontend lint, typecheck and format check passed. |

## H07.8 handoff

Rehearse the full Compose stack with the original fixture, two added assignments and independent restarts. Verify protected registration publication, private relay identities, hosted ingress and session continuity end to end. Rehearse stale-control restore and rollback. Retain the [mail qualification gates](h07-6-checkpoint.md#qualification-before-live-delivery) and repeat-use gate before enabling a hosted canary. Review the operator manual at rollout. The local instructions were updated for this development slice.
