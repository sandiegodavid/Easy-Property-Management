# Hosted Operator sign-in

[Hosted MVP design](../HOSTED_MVP_DESIGN.md) · [Access architecture](architecture-and-access.md) · [Pilot operations](../../operations/identity-and-admin-recovery.md)

## Operator workflow

- **First visit.** Open the assigned workspace URL and select **Sign in**. Continue with the Google account used for the invitation. An invitation link opens the Google sign-in page directly. Once access is verified, the workspace opens automatically.
- **Returning visit.** A valid session opens the workspace directly. A fresh sign-in happens in the same tab if there is no open editor to preserve. Select **Keep me signed in on this browser** before Google sign-in or when confirming a valid email link. Fresh authentication can still be required before a remembered session ends.
- **Renewal while working.** Keep the workspace and its editor mounted while opening a separate sign-in window. After the original tab verifies the new session, **Continue to workspace** restores focus and lets the operator review their unfinished work. A blocked window offers same-tab sign-in with an input-preservation message.
- **Waiting or blocked.** Show setup pending, temporary unavailability, or a request to restart sign-in as appropriate. At the device limit, keep the explicit choice to sign out another device.
- **Email link when enabled.** Request the link, then open it and confirm the invited email address on that device. The browser handles the remaining transfers. The original tab gives instructions to check email and can request another link. Pilot 0 only offers Google on the sign-in page.

## Implementation and acceptance

| Change | Acceptance |
| --- | --- |
| Open an unauthenticated workspace in the same tab | One **Sign in** link returns to the current workspace pathname after authentication. Valid sessions render immediately. Renewal with an open editor keeps its separate-window fallback and explicit resume. |
| Submit verified transfers automatically | Keep existing exact-origin native POSTs, challenge and session cookies, readiness checks and body-only handoff capabilities. Permit the server-generated script with a per-response CSP nonce and keep a regular submit button if the script cannot run. Verify one Google action reaches the workspace without intermediate clicks. Exercise the opt-in email path and cross-device pairing. |
| Reflect methods available in the deployment | Protected shared identity configuration defaults email links off. The sign-in screen and application routes use the same setting. Enabling email links also requires a qualified public gateway route and provider setup. |
| Keep deliberate recovery actions | Invalid or replayed proof never creates another session. An unready or disabled source does not open business access. Device replacement remains an explicit confirmation. Admin MFA and recovery step-up keep their existing flows. |

## Implementation checkpoint

**November 29, 2026 · Implemented locally. Hosted rollout and live Google verification pending.**

- The browser checks covered fresh sign-in, verified Google continuation, the setup-pending state, email-link send and continuation, renewal with unfinished input, and device/session behavior. All 15 focused Playwright component tests passed.
- A local Chromium check used the server-generated transfer pages on two synthetic HTTPS origins. Both POSTs carried the expected origin, origin-only referrer and body fields. The workspace cookie stayed on its own host. The native submit fallback worked with JavaScript disabled on the transfer page.
- The hosted-access suite returned 574 passed, one skipped and one adjacent failure. The [Admin recovery summary test](../../../../application/apps/server/app/modules/hosted_access/tests/test_h05_source_lifecycle_fences.py#L365) uses a fixture missing `component_deployment_id`. Separately, the [Admin SDK cleanup browser test](../../../../application/apps/web/component-tests/admin-identity.spec.ts#L174) matches two status elements when its Admin API fixture is unavailable.
- Ruff lint and formatting, frontend lint, formatting and type checking, and the production Central sign-in bundle build passed.
- At rollout, verify a fresh login from the synthetic workspace and an invitation, automatic transfer after Google, and renewal with unfinished input. Run the [five live Operator smoke checks](../../../active/HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md) for the hosted release.

### Pilot 0 rollout checkpoint

**November 29, 2026 · Paused at the operator's request before changing Pilot 0.**

- The live canary's business migration SHA-256 is `0ef4d6457016f07ab661eff9dbf3c66fdb602705a157109839ab6861b6037ae9`. The current branch has a newer business schema. The staged release applies the application changes from `b9623c40` to the schema-compatible `2b0f44c4` source. This rollout requires no workspace reset or reseed.
- The AMD64 Operator and shared Admin/Central build contexts are staged locally at `/private/tmp/epm-login-rollout.uZxilJ/contexts.tgz`, SHA-256 `313e88b835b71a6d83bfa8b02594390687b186f5ba30a890dd309b91823eb12e`. They use the dependencies pinned on the Pilot 0 VM. All five smoke checks passed on the isolated local synthetic workspace in 19.6 seconds.
- The VM and public authentication endpoints were inspected. The live Operator containers still use `pilot0-20261126-canary` and the shared identity service still uses its existing image. The candidate contexts were neither uploaded nor activated.
- Resume by checking the live rollback pins and the maintenance window, building the staged OCI images on the VM, and comparing their installed schemas with the deployed stores before activation. Verify live Google sign-in and renewal on Demo A with the invited operator present, then run SMOKE-01 through SMOKE-05 there. Hold the other Operator containers on their current release until the canary passes.

### Pilot 0 resumption checkpoint

**November 29, 2026 · Images staged on the VM. Rollout blocked before activation.**

| Candidate `pilot0-20261129-login` | Image digest |
| --- | --- |
| Operator | `sha256:289528ee208c619eb5f864cf392b430d54dfdd0215cb5fcf7d6dbbf5e830868b` |
| Shared Admin/Central identity | `sha256:568fd9dd7b9e384d1fa3b8257c863ef83b3d36cc39628b8e986c0d09a9d2045f` |

Both offline builds passed artifact verification. The installed database migration files match the live images byte for byte. The previously deployed Operator and Admin image pins remain available for rollback, and all three live Operator containers were healthy at the end of the check.

The shared identity service has recovery configured, but the mounted Admin recovery store contains zero rows in `admin_recovery_meta`, `control_backup_state`, and `control_recovery_points`. The running service logs repeated nightly control-backup failures. There is no verified Admin recovery point for the shared identity restart, which the [maintenance runbook](../../operations/backup-restore-and-maintenance.md#phase-2--enter-maintenance-drain--capture-pre-update-points) requires. No shared maintenance notice was active.

The remaining deployment starts with qualifying the active Admin control recovery source and verifying a fresh off-host point. Record the announced maintenance window and confirm the rollback pins before activation. With the operator present, verify fresh Google sign-in and renewal on Demo A, then run the live SMOKE-01 through SMOKE-05 gate before rolling the other Operator containers. No services were restarted and no live sign-in or smoke checks were run for this release.
