# H07.7 first sign-in validation · 2026-12-16

[Resolution plan](../active/h07-7-browser-remediation.md) · [Development checkpoint](../hosting/design/mvp/h07-7-checkpoint.md)

The focused Chromium run used synthetic Google responses and a separate disposable Docker pair. No production browser or real account was used. The public test URLs use port 18803, mapped by Chromium to a random loopback port.

| Scenario | Expected and observed | Result |
| --- | --- | --- |
| Admin reviewed submissions, local and hosted modes | Each review opens Pending once | Pass |
| Central Google setup at /central/index.html | Workspace pending displays setup guidance | Pass |
| Verified Google handoff | Native POST /auth/complete carries the public attempt ID | Pass |
| Checking an uncertain claim | Check again submits the existing attempt and continues on verification | Pass |
| Expired central session | Simulated 401, then Sign in again opens the registered /auth/start | Pass |
| Empty oak and seeded ash before claim | Business probe denied with HTTP 403 on both | Pass |
| Wrong synthetic identity on both | http://login.localhost:18803/callback offers Switch account without granting a session | Pass |
| Correct identity | Both assigned hosts reach /home, GET /api/operator/bootstrap and /api/hosted/settings return 200, two Active assignments | Pass |
| Host and Origin | Unknown slug returns 404 and a sibling Origin returns 403 | Pass |

## Resolved during verification

1. Open an inbox handoff at http://oak.localhost:18803/auth/start with the test journal mounted. Expected the test account chooser. POST /auth/start returned 403 and Playwright timed out on the chooser. The test sender was looking up a different deployment. Pass the actual fixture deployment to the sender. Keep the journal check intact.
2. Select the invited identity after Switch account at http://ash.localhost:18803/auth/complete. Expected Home. The test waited for the transient root URL while the page had already reached /home. Assert the final origin and pathname.
3. Load Settings in the activated browser. Expected HTTP 200. GET /api/hosted/settings returned 500 because the protection reader returned a method. Supply the bound reader and check Settings on both hosts.

The harness captured HTTP failures and Playwright errors. It did not collect a separate browser console trace. The successful run removed the temporary gateway and assigned containers and volumes. The isolated test image is retained. No mail was sent.
