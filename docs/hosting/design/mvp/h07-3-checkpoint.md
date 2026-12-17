# H07.3 · Provisioning worker and recovery controls

**Implemented for development. Automatic admission and rollout remain disabled.** [Acceptance criteria](automated-provisioning.md#ordered-implementation-slices-and-acceptance) · [Reviewed admission](h07-2-checkpoint.md)

## Delivered

- The worker opens an existing schema-validated Admin registry and checks deployment and domain. It runs independently of HTTP. One live claim per host, 90-second leases, 30-second renewal and a rising fence protect publication. A running maintenance release blocks new work. Assignment, capacity, authorization, release, access epoch and disable checks apply before dispatch and publication.
- Intent is durable before dispatch. On takeover the worker inspects the same effect ID and fingerprint. A matching receipt advances the stage. Proven transient failures back off for 30 seconds, two minutes and ten minutes plus jitter. Uncertain results require inspection. Mismatches retain the reservation for review.
- The [local Docker profile](../../../../application/deploy/hosted-mvp/local-test/README.md#provisioning-profile) supervises the worker and a separate serialized controller. Only the controller has Docker authority. A bounded Unix socket checks peer UIDs. The controller checks the live registry claim, pins inventory ownership and fence, and verifies named local volumes and labels. It accepts no caller paths or arbitrary Docker commands.
- The Admin directory prioritizes exceptions and supports In progress, Awaiting claim and Needs attention. View progress opens completed steps, elapsed time, next attempt and recent events. Polling pauses when hidden and backs off from three to thirty seconds. Failed reads keep prior data visible and disable actions.
- The v4 gateway adds POST retry and reconcile under the existing operation URL. Both require the original Admin, sensitive authorization, a reason, revision and action key. Check again only inspects. Retry step requires proven absence or exhausted safe retries. The audit retains a request digest without free text. No schema changes.

## Focused validation

| Check | Result |
| --- | --- |
| Admin control, Admin-lite HTTP and provisioning worker pytest files | 27 passed. Includes real child process kills before dispatch and after a file-backed effect, single adoption, expired claims, disable, mismatched receipts, directory filters, retry exhaustion, request replay, private peer rejection and inventory fencing. |
| Admin-lite Playwright component spec | 7 passed. Local and hosted mocked admission, reconciliation and retry, completed evidence, existing directory and recovery flows. |
| Docker | Compose profile validated. Disposable Linux container started the controller twice and denied malformed commands. Separately verified one new labelled Docker volume reused under a higher fence, then removed and verified absent. |
| Static checks | Ruff lint and format checks passed for the 13 changed Python files. Module complexity reported zero findings. npm lint, format check and typecheck passed. |

## Next boundary

The crash tests use an isolated effect adapter. Docker checks were independent of the full Compose stack. No existing containers or stores were changed. No live deployment, mail or business access. Pilot 0 and the user manual remain unchanged.

H07.4 must supply full storage and installed-image evidence, host-agent integration with runtime and backup owners, dynamic container and route qualification, initialization and seed verification. A Docker volume result alone leaves Prepare storage unconfirmed. It cannot produce a successful stage receipt. Protection and Ready remain gated on H07.5. Keep automatic admission off until the qualification and rollout gates pass.
