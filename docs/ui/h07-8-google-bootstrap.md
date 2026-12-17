# H07.8 candidate Google authentication check

December 17, 2026 UTC. [Qualification plan](../active/h07-8-qualification.md). Temporary provider verification only. No application privileges or browser session issued by Stedana.

| Probe | Expected | Observed |
| --- | --- | --- |
| https://admin.epmdemo.xyz/ | Admin check, Google popup | HTTP 200, Chromium reached accounts.google.com |
| https://login.epmdemo.xyz/ | Operator check, Google popup | HTTP 200, Chromium reached accounts.google.com |
| https://login.epmdemo.xyz/__/auth/handler | Firebase helper | HTTP 200 |
| https://canary.epmdemo.xyz/ | Closed | HTTP 403 |
| GET /api/properties and /auth/email-link on all three hosts | Denied | All six HTTP 403 |
| Interactive provider sign-in | Two verified Google identities | Admin verified at 06:48:03 UTC. Operator verified at 06:50:13 UTC. Distinct Google identities confirmed |
| Admin TOTP, Operator handoff and business sessions | Outside temporary check | Not run |

## Findings

1. Initial Admin GET returned 403. To reproduce, publish only the volatile tunnel JSON, restart the candidate tunnel and open the Admin URL. Expected a 200 and a sign-in check. The startup refresh reinstated the closed projection and Playwright timed out waiting for the button. The candidate-only runtime step now verifies the closed baseline after refresh and publishes only the two exact hosts. Both popup checks passed on retry. Replace this temporary step with registered endpoints before application deployment.
2. The gateway initially changed the bytes of the Firebase iframe script. To reproduce, serve the helper through static response interpolation and compare the local gateway GET /__/auth/iframe.js with the upstream bytes. Expected identical bytes. The comparison failed before public activation. A first file-based retry returned 403 for /__/auth/experiments.js because the private directory excluded the gateway group. Read-only gateway group access and file serving passed the byte checks.
3. On each check page Chromium reported a blocked Cloudflare Insights beacon from static.cloudflareinsights.com. Open the respective root with the console visible to reproduce. The page requires no analytics. The security policy correctly blocked the injected script. Keep that restriction.

## Cleanup

Automated contexts closed before credentials. The temporary bundle uses in-memory Firebase persistence and signs out after verification. Removed the temporary routes and files and retired the browser key. Admin, login, callback and canary returned HTTP 403 after cleanup. No application records were written. Retain only sanitized results here.

## Application rehearsal after temporary bootstrap removal

| Candidate check | Result |
| --- | --- |
| https://admin.epmdemo.xyz/ and GET /auth/start | Both HTTP 200. Chromium reached accounts.google.com without submitting credentials. |
| https://login.epmdemo.xyz/__/auth/handler | HTTP 200 |
| GET and POST https://login.epmdemo.xyz/auth/email-link | Both denied, HTTP 403 |
| https://canary.epmdemo.xyz/ | HTTP 403, no Operator registration |
| Admin TOTP and authenticated application session | Passed on candidate. One enrolled factor, one completed Google/TOTP attempt and one active application session with matching managed MFA proof. Dashboard rendering was not independently observed. |
| Hosted SMOKE-01 through SMOKE-05 | Not run. Local Docker at http://localhost:18802 passed all five in 20.2 seconds including cleanup. |

Browser closed before provider credentials. Console errors were not collected for the application popup probe. Candidate Admin authentication remains available. No Pilot 0 change.

## Isolated returning Operator rehearsal · December 17

| Check | Result |
| --- | --- |
| TLS through two gateway-only sockets | Shared root 404, Operator root 307, anonymous GET /api/properties 401 |
| Public https://canary.epmdemo.xyz/ | 307 to /home, then 200 |
| Public GET https://login.epmdemo.xyz/auth/email-link | 403 |
| Default sign-in navigation | Failed before Google. See below. |
| Explicit GET /auth/start?returnTo=/home | 303 to https://login.epmdemo.xyz/auth/start. Browser reached the login page. |

### Encoded Home return path denied

1. Open https://canary.epmdemo.xyz/ in a fresh profile.
2. Follow the application sign-in navigation to /auth/start?returnTo=%2Fhome.
3. Compare with /auth/start?returnTo=/home in the same profile.

Expected both forms to start authentication for Home. Actual HTTP 403 and “Request denied.” for the encoded form, HTTP 303 for the plain form. The workspace traversal matcher evaluates the full URI including the query. No browser console capture during manual authentication. The plain path is a rehearsal workaround only.

### Firebase helper HTTP 503

1. Start the isolated rehearsal using the same proxy port as registered shared identity.
2. Open https://canary.epmdemo.xyz/auth/start?returnTo=/home and choose Google.
3. Check GET /__/auth/handler and /__/auth/iframe on https://login.epmdemo.xyz.

Expected HTTP 200. Both returned HTTP 503. The host reserved TCP 18081 for registered shared identity. The rehearsal Admin connection timed out. Moved the dedicated private proxy to 18082 after a verified temporary Admin backup. During cold startup the gateway returned 502. No Pilot 0 or baseline firewall change.

Retest passed for both helpers with HTTP 200. The temporary Admin reached its dedicated listener and a separate user could not connect.

### Manual Google sign-in blocked

1. Open the candidate plain Home return in the separate Chrome profile launched with a debugging port.
2. Select Google and attempt manual sign-in.

Expected a handoff to the synthetic workspace. Google reported “This browser or app may not be secure”. Cause and Google HTTP status unknown. No console capture. Last observed handoff count zero. All five hosted smoke checks unrun. Timed rollback pending verification.

## Regular Chrome sign-in and hosted smoke · December 17

| Check | Result |
| --- | --- |
| Timed rollback (`h078-close.timer`, 13:40:37–13:40:47 UTC) | Passed. Restored `90-h078.conf` to `original.conf`; `canary.epmdemo.xyz/` and `/home` returned `403`; `login.epmdemo.xyz/auth/email-link` returned `403`; protected baseline units remained active. |
| Regular Chrome Google sign-in at `https://canary.epmdemo.xyz/auth/start?returnTo=/home` | Initial attempt returned HTTP `503` (`"Sign-in is temporarily unavailable"`) due to `h078-test-admin` `0.25 CPU` throttling `firebase_http_worker` (6.30–8.60s > 5s timeout). After live `docker update --cpus 1.0` (1.59–1.69s), retry succeeded and loaded `https://canary.epmdemo.xyz/home` (`managed_identity_sessions: 1`, `login_handoffs: 1`, `access_sessions: 1`, `email_continuations: 0`, `invitation_outbox: 0`). |
| `SMOKE-01`: Hosted boundary, session, settings and SPA fallback | Passed (21.3s) |
| `SMOKE-02`: Home dashboard, search and multi-source overview read parity | Passed (40.6s) |
| `SMOKE-03`: Tenant draft recovery lease, CRUD, draft lease create/void and cleanup | Passed (13.7s) |
| `SMOKE-04`: Financial ledger, reporting parity and logical storage accounting | Passed (42.4s) |
| `SMOKE-05`: Maintenance issue, appointment scheduling, Home calendar and finish flow | Failed on initial run (`31.5s`, `/home` hit `"Home summary unavailable: Home read timed out"` under `0.25 CPU` parallel widget burst); **passed on focused rerun (19.4s)**. |
| Post-run closure (`close.sh`) | Passed. `canary.epmdemo.xyz/` and `/home` returned `403`; `login.epmdemo.xyz/auth/email-link` returned `403`; `admin.epmdemo.xyz/` returned `200`; `~/canary-state.json` deleted; Pilot 0 untouched and live email disabled. |

### Additional defects observed during rehearsal

1. **Admin/shared-identity `0.25 CPU` timeout:** `firebase_http_worker` exceeded `TIMEOUT_SECONDS = 5` under `0.25 CPU` (`6.30s–8.60s`), returning HTTP 503 after Google verification. Raising CPU to `1.0` dropped latency to `1.59s–1.69s`.
2. **Operator `/business` physical headroom check (`operator_entry.py:400`):** `_read_physical_headroom` inspected `/business` (`1 MiB` tmpfs parent) instead of `active_workspace` (`/business/workspace`), causing `507 hosted_storage_quota_exceeded` on every write (`< 4 MiB` `MIN_PHYSICAL_WRITE_BYTES`). Recreating `h078-test-operator` with `64 MiB` `/business` tmpfs after verifying the unchanged off-host backup unblocked writes; fix `operator_entry.py` to inspect `active_workspace`.
3. **Operator `0.25 CPU` Home-burst latency:** Full 5-test smoke runtime was `2.5m` (vs `<= 90s` budget) and `SMOKE-05` hit a transient Home read timeout on `/home`'s parallel widget burst before passing in `19.4s` on retry.

## Remediated default-navigation and 5/5 hosted smoke · December 17

Re-verified on `epm-h07-candidate` with remediated Operator image `sha256:6b509cb61a61321c84b087608a36b7c9d5fc86a14d32a3e7ea61bedcca0cf4f8` (`0.5 CPU`, `1 MiB` `/business` tmpfs) and remediated host-agent projection (`/opt/epm/host-agent-remediated`):

| Check | Result |
| --- | --- |
| `GET /auth/start?returnTo=%2Fhome` and `?returnTo=/home` | Both `303` → `https://login.epmdemo.xyz/auth/start` |
| `returnTo=https://evil.example/home` and `//evil.example/home` | Both rejected (`401`) |
| Path traversal (`/%2e%2e/admin`, `/api/%2f../secret`, `/api/..%2fsecret`) | Denied (`400`, `403`, `403`) |
| Default root navigation (`https://canary.epmdemo.xyz/`) in regular Chrome | Completed Google sign-in and handoff to `/home` without manual URL workaround (`managed_identity_sessions: 2`, `login_handoffs: 2`, `access_sessions: 2`) |
| Full `SMOKE-01`..`SMOKE-05` at `0.5 CPU` + `1 MiB` `/business` tmpfs | **5 passed (1.5m)**: `SMOKE-01` `10.2s`, `SMOKE-02` `18.5s`, `SMOKE-03` `15.6s`, `SMOKE-04` `29.3s`, `SMOKE-05` `16.1s` (zero Home timeouts, writes succeeded with `1 MiB` `/business` parent tmpfs) |
| Post-run closure (`close.sh`) | Passed. `canary.epmdemo.xyz/` and `/home` `403`; `login-email` `403`; `admin` `200`; `~/canary-state.json` deleted; Pilot 0 untouched and live email disabled. |
