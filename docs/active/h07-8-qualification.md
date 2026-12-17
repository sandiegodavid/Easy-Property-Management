# H07.8 remaining qualification

[Local browser findings](../ui/h07-8-onboarding-validation.md) · [Checkpoint](../hosting/design/mvp/h07-8-checkpoint.md) · [Full acceptance matrix](../hosting/design/mvp/automated-provisioning.md#validation-matrix)

[Candidate quota review](../hosting/design/mvp/h07-8-checkpoint.md#retained-capacity-and-isolated-canary--december-16-2026) complete. Candidate Google provider and R2 credentials configured. Synthetic host backup and restore passed. Both Google checks passed. Temporary routes closed and key retired. Candidate application Admin MFA verification is in progress. Application authentication remains open for verification. Keep email disabled.

| Priority and slice | Validation | Exit |
| --- | --- | --- |
| P0 · Resolve read-only preflight holds | Confirm OAuth publishing audience and exact invitee eligibility privately. Obtain signed disposition of pending commitment, missing observed release, incomplete provision, runtime limits and missing inventory bindings. The [H07 candidate measurement](../hosting/design/mvp/h07-8-checkpoint.md#capacity-result) passed after an initial abort. [Three six-actor recovery rounds](../hosting/design/mvp/h07-8-checkpoint.md#six-operator-reliability-trial) passed. The [sustained synthetic trial](../hosting/design/mvp/h07-8-checkpoint.md#sustained-six-operator-trial--december-16-2026) passed with a 759 MiB reserve margin and confirmed balloon activity. Review the earlier 296 MiB margin, retained quotas and actual serving footprint before separate admission publication. | Current evidence passes the [host checks](../hosting/operations/pilot0-release-rollout.md#h07-read-only-qualification-and-canary), independent review and applicable business gates |
| P0 · Preserve and isolate | Local reset and [isolated GCP infrastructure checks](../hosting/design/mvp/h07-8-checkpoint.md#isolated-gcp-replacement) passed. The [candidate rehearsal](../hosting/design/mvp/h07-8-checkpoint.md#candidate-isolated-rehearsal) passed synthetic off-host database restore and sibling isolation. Full provider-backed files and key recovery remain open. Keep Pilot 0 serving until explicit cutover approval. Verify coordinated copies and signed inventory before any hosted switch. Repeat independent restores and controller interruption on isolated hosted infrastructure | No reseeding, stale enable, duplicated ownership or sibling loss. Record control and operator restore evidence separately |
| P0 · Qualify hosted dependencies | Review repeat use, signed inventory, capacity, identity, protected routing, transactional mail limits, suppression, journal recovery and alert recovery | All prerequisites signed off. Keep live delivery disabled while unqualified |
| P1 · Hosted rehearsal | Exercise empty and sample onboarding, keyboard and narrow screens, closed browser and return, mismatched identity, failure recovery and reviewed rollback. Compare hosted directory timings with the recorded local 1, 10 and 100 row baseline | One authorization through first business access. No duplicate mail or cross-operator effects. Bounded queries and usable recovery |
| P1 · Approved canary | Verify fresh off-host points, deploy only with separate approval and run all five smoke checks immediately | Stop on any failure. Require recorded approval before expansion |


## Candidate authentication follow-up

[Browser results and reproduction steps](../ui/h07-8-google-bootstrap.md)

| Priority | Step | Acceptance checks |
| --- | --- | --- |
| P0 | Provider sign-in | Both approved accounts complete Google authentication. Verify fresh login, Google provider and verified email independently. Reject business and mail routes. |
| P0 | Replace temporary routes | Restore deny baseline, remove temporary configuration and key. Use protected candidate registration, exact helper bytes, validated gateway permissions and restart verification. Require closed fallback on failure. |
| P0 | Application verification | Verify distinct Admin and Operator authorization, TOTP and handoff. Require all five authenticated smoke checks on the first Operator deployment. |
| P2 | Analytics | Avoid injected analytics on authentication pages without widening script policy. Verify both consoles. |

### Application verification matrix

[Candidate browser evidence](../ui/h07-8-google-bootstrap.md). The isolated Google-only profile requires zero budgets, matching sealed configuration, no provider email requests, and a verified MFA session for Admin. Existing profiles retain positive bounded budgets. No Operator store change.

| Priority | Remaining work | Acceptance |
| --- | --- | --- |
| P0 | Admin enrollment and session verified | Candidate Google/TOTP completed with matching application and managed MFA records. Dashboard rendering remains a separate UI check. |
| P0 | Isolate synthetic Operator enrollment | Verify the actual candidate domain, installed release, Free policy, capacity, protected source and recovery receipts. No production fallback, generated readiness or external delivery. |
| P0 | Verify Operator handoff and smoke | One authenticated source session with the expected binding. Run the five hosted checks immediately, stop on failure, verify cleanup and close rehearsal routes. |

### P0 · Returning Operator sign-in

[Reproduction and results](../ui/h07-8-google-bootstrap.md#encoded-home-return-path-denied). Before rollout, separate raw path traversal checks from return query validation. Test both Home encodings through the gateway, reject external or malformed returns, retain encoded path and forbidden prefix denial, then repeat fresh browser sign-in and all five smoke checks. A manually entered return address does not pass the default navigation gate.

P0 · Keep the private rehearsal egress port distinct from registered identity. Verify the exact Admin peer can connect, direct access is denied, both Firebase helpers return 200 after startup and email stays disabled before handing the browser to a tester.

P0 · Retry Google using normal Chrome without debugging or automation. Verify a single handoff, run all five authenticated checks, verify cleanup and confirm the public canary closes.
