# Hosted Operator sign-in

[Hosted MVP design](../HOSTED_MVP_DESIGN.md) · [Access architecture](architecture-and-access.md) · [Pilot operations](../../operations/identity-and-admin-recovery.md)

## Operator workflow

- **First visit.** Open the assigned workspace URL and select **Sign in**. Continue with the Google account used for the invitation. An invitation link opens the Google sign-in page directly. Once access is verified, the workspace opens automatically.
- **Returning visit.** A valid session opens the workspace directly. A fresh sign-in happens in the same tab if there is no open editor to preserve. Select **Keep me signed in on this browser** before Google sign-in or when confirming a valid email link. Fresh authentication can still be required before a remembered session ends.
- **Renewal while working.** Keep the workspace and its editor mounted while opening a separate sign-in window. After the original tab verifies the new session, **Continue to workspace** restores focus and lets the operator review their unfinished work. A blocked window offers same-tab sign-in with an input-preservation message.
- **Background verification.** When the cached access observation expires during an otherwise valid session, the tab verifies the session in the background and leaves ongoing reads mounted. The API still authorizes each read. Writes wait for fresh verification. Session expiry or failed verification still pauses access and preserves the editor for recovery.
- **Waiting or blocked.** Show setup pending, temporary unavailability, or a request to restart sign-in as appropriate. At the device limit, keep the explicit choice to sign out another device.
- **Email link when enabled.** Request the link, then open it and confirm the invited email address on that device. The browser handles the remaining transfers. The original tab gives instructions to check email and can request another link. Pilot 0 only offers Google on the sign-in page.

## Implementation and acceptance

| Change | Acceptance |
| --- | --- |
| Open an unauthenticated workspace in the same tab | One **Sign in** link returns to the current workspace pathname after authentication. Valid sessions render immediately. Renewal with an open editor keeps its separate-window fallback and explicit resume. |
| Submit verified transfers automatically | Keep existing exact-origin native POSTs, challenge and session cookies, readiness checks and body-only handoff capabilities. Permit the server-generated script with a per-response CSP nonce and keep a regular submit button if the script cannot run. Verify one Google action reaches the workspace without intermediate clicks. Exercise the opt-in email path and cross-device pairing. |
| Reflect methods available in the deployment | Protected shared identity configuration defaults email links off. The sign-in screen and application routes use the same setting. Enabling email links also requires a qualified public gateway route and provider setup. |
| Keep deliberate recovery actions | Invalid or replayed proof never creates another session. An unready or disabled source does not open business access. Device replacement remains an explicit confirmation. Admin MFA and recovery step-up keep their existing flows. |

## Recovery verification

**Preview restore** uses a separate fresh sign-in to verify the operator. Complete
verification in that window and return to the original tab to review and confirm
the preview for the chosen recovery point. The verification is specific to the
pending action and workspace. If it is cancelled or expires, start a fresh preview.
See the [Operator restore runbook](../../operations/backup-restore-and-maintenance.md#2-day-2-operator-workspace-restore--minimal-recovery-mode).

For a deployment that changes sign-in, test the invitation and direct workspace
entry, and renew with unfinished input in Demo A before the
[live smoke gate](../../operations/pilot0-release-rollout.md#3-canary-and-cohort-rollout).
