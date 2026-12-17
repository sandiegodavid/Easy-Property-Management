# Local Docker gateway and Settings verification

On December 16, 2026 the isolated Chromium run passed in 64.13 seconds. The harness used a cached development image with current server, database and local runtime files. It called the controller reconciliation function directly and restarted its test mail helper inside the replacement gateway. The Compose polling loop was outside this test.

| Step | Expected and observed | Result |
| --- | --- | --- |
| 1. Activate oak and ash using local test invitations | Each reached its own /home after switching accounts | Pass |
| 2. Read Settings and bootstrap | Both endpoints returned HTTP 200 for each signed-in child. Contacts matched oak@example.invalid and ash@example.invalid respectively | Pass |
| 3. Recreate the gateway and reconcile | Both child IDs stayed unchanged. Both authenticated reads passed again | Pass |
| 4. Restart each child | Both contacts and HTTP 200 responses persisted. Two succeeded jobs and two invitation rows remained | Pass |
| 5. Request an unknown host and a foreign origin | Bootstrap returned 404 and 403 respectively | Pass |

The browser used http://oak.localhost:18803 and http://ash.localhost:18803 mapped to a disposable loopback port. Reads used GET /api/hosted/settings and GET /api/operator/bootstrap. No defect was observed. Browser console errors were not collected independently. The harness removed the gateway, children, private networks and child volumes. The test image remains local. No hosted services were changed.

## Restart isolation

The December 16 follow-up passed in 71.23 seconds using the two origins and endpoints above. It used the same direct controller harness and disposable Docker resources.

| Step | Expected and observed | Result |
| --- | --- | --- |
| 1. Replace the gateway after verify and before protect | The listener answered 404 for the unknown host. The restored private attachment existed and the held bootstrap returned 403 | Pass |
| 2. Finish protection and activate both assignments | Original child IDs persisted. Two jobs succeeded with two invitation rows. Both signed-in workspaces returned 200 for Settings and bootstrap | Pass |
| 3. Stop ash and replace the gateway | Oak returned 200 for both reads while ash bootstrap returned 403 | Pass |
| 4. Start ash and repeat reconciliation | Both workspaces returned 200 for both reads without another gateway replacement | Pass |

No confirmed defects. The harness removed its containers, child networks and child volumes. Console errors were not independently collected. The full Compose stop/start sequence remains outside the automated test.

## Sender crash recovery

The December 16 two-child Docker and Chromium regression passed in 76.06 seconds. This run used a separate sender container with the Compose restart policy and health command, a one-second test health interval and a controlled startup delay. The harness launched the containers directly.

| Step | Expected and observed | Result |
| --- | --- | --- |
| 1. Activate oak and ash and retain browser sessions | Settings and bootstrap returned 200 on both origins listed above | Pass |
| 2. Exit the sender process with code 42 and hold its next startup before socket binding | Docker reported one restart and an unhealthy socket. Direct GET /api/operator/bootstrap probes without cookies returned 503 on both hosts | Pass |
| 3. Release the delay without a manual restart | Private GET /health/ready returned 204. Both saved browser sessions reached Settings and bootstrap with 200 and the correct contacts | Pass |
| 4. Complete gateway and child recovery checks | Original children remained in place with two successful jobs and two invitation rows | Pass |

No confirmed defects. Browser console errors were not collected independently. The harness removed the sender, gateway, children, private networks and child volumes. The local test image remains available.
