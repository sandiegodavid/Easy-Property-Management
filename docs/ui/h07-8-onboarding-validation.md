# H07.8 · Local onboarding browser rehearsal

2026-12-16 · Docker Desktop, Playwright Chromium, synthetic inboxes only. [Run instructions](../../application/deploy/hosted-mvp/local-test/README.md#isolated-onboarding-rehearsal) · [Follow-up](../active/h07-8-qualification.md)

| Scenario | Expected and observed | Result |
| --- | --- | --- |
| Fixture on random localhost port | GET /api/operator/bootstrap returned 200 before and after the child restart exercise | Pass |
| Admin on separate random localhost port | Add operator, review assignment and Create and invite produced one local inbox handoff for each of oak and ash | Pass |
| Open invitation and continue as invited test user | http://oak.localhost:18803/home and http://ash.localhost:18803/home opened for their respective assignments | Pass |
| Save distinct task drafts | /tasks?workflow=task.create issued successful PUT /api/operator/recovery/{id} responses. Each resume showed its own title | Pass |
| Present oak cookies at ash | GET /api/operator/bootstrap denied with 401 or 403 | Pass |
| Stop oak during dispatch pause | Oak bootstrap unavailable, ash returned 200. Private GET /internal/observation failed for oak alone. Mismatched epochs returned no reading | Pass |
| Two full local restarts | Admin, fixture, gateway, worker, controller, sender and both children restarted twice. Registry assignments, access epochs, commitments, release bindings and invitation states matched the original snapshot after each restart. | Pass |
| Restart both children and sender | Both authenticated bootstrap requests returned 200. Existing fixture remained accessible | Pass |
| Narrow viewport and keyboard | At 390 × 844 both review and progress fit without page overflow. Enter activated Create and invite, View progress, Open invitation and the test identity action | Pass |
| Close Admin tab after authorization | Reopening Admin and selecting View progress resumed the same assignment without submitting again | Pass |
| Interrupted route publication | Reconstructed controllers reused both children. Unknown host returned 404 and a different workspace origin returned 403. Wrong test identity required account switching before Settings returned 200 | Pass |

## Defects corrected

1. Claim an assignment, save a draft, restart the assigned container and resume the draft. Expected the authenticated business listener to reopen. Previously only the held listener started. Restart now verifies the active binding and restores service.
2. Refresh Admin observations for the fixture and both children, then stop one child and refresh again. Expected independent source readings and an unavailable stopped child. The local inspector previously returned a constant 420,000 bytes. The private read path now reports actual scoped values and fails closed.

The first cross-cookie test used a Node request client that bypassed Chromium's port mapping and returned ECONNREFUSED. Repeating through a browser page tested the actual gateway. Browser console output was not collected. The harness retained no invitation URLs or credentials in this report. Disposable project teardown and ownership-checked child cleanup completed. The local image remains cached. No hosted test ran.

## Fresh local Docker stack

| Step | Result |
| --- | --- |
| Admin at http://localhost:18801 | Passed. One authorization for oak, closed and reopened Admin, resumed via View progress and used the test inbox. |
| Demo at http://localhost:18802 and http://oak.localhost:18803/home | Passed. GET /api/operator/bootstrap returned 200 for both. GET /api/operator/properties?status=active&limit=50 returned 14 and 0 records respectively. No uncaught page errors observed. |
| Remove qualification override | Passed. Both operators and commitments stayed active. The local sender had no network. Both workspaces were retained intentionally. |

An initial stdin launcher read the wrong argument as the demo port and stopped before submission. Correcting the launcher verified the intended ports without a duplicate assignment. No product defect was observed.

## Pre-canary local smoke rehearsal · December 16

Disposable Docker Operator at http://127.0.0.1:61895 with temporary in-memory data, local automatic authentication and no hosted session file. The five checks passed in 21.3 seconds.

| Case | Verified workflow | Result |
| --- | --- | --- |
| SMOKE-01 | Authenticated /home, GET /api/hosted/settings 200, session and SPA fallback | Pass |
| SMOKE-02 | Home, search and source overview consistency | Pass |
| SMOKE-03 | Tenant edits, recovery, lease draft and cleanup | Pass |
| SMOKE-04 | Expense, reporting and usage accounting | Pass |
| SMOKE-05 | Issue, appointment, calendar and completion | Pass |

No unexpected console, page or server errors were reported by the suite. No product defect to reproduce. The disposable container stopped and was removed with its temporary storage. No live canary or hosted business writes ran.
