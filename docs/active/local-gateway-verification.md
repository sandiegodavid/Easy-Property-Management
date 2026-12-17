# Local gateway remediation

The [December 16 verification](../ui/local-gateway-2026-12-16.md) passed. No further remediation is open.

| Priority and slice | Acceptance test | Status |
| --- | --- | --- |
| P2 · Gateway replacement | Restore both verified routes without recreating children or duplicating invitations. Reject unknown hosts and foreign origins | Passed |
| P2 · Settings | Return each reviewed support address before and after gateway and child restarts | Passed |

## December 16 restart follow-up

[Restart isolation results](../ui/local-gateway-2026-12-16.md#restart-isolation) cover the following completed work.

| Priority and slice | Acceptance | Result |
| --- | --- | --- |
| P1 · Route isolation | Serve oak during an ash outage and recover ash independently | Passed |
| P2 · Protection | Restore an initialized child before protection without another assignment or invitation | Passed |
| P2 · Restart guide | Start the controller before checking HTTP denial and keep dispatch paused until checks pass | Guide updated, HTTP checks passed in the harness |

## P2 · Sender exit recovery

Completed December 16. The [sender crash recovery matrix](../ui/local-gateway-2026-12-16.md#sender-crash-recovery) passed automatic restart, outage denial, private socket readiness, and recovery of both existing sessions without new invitations. No further remediation is open.
