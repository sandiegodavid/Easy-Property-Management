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
