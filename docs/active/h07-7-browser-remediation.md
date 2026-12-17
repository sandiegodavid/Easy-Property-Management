# H07.7 browser remediation

[Findings and validation matrix](../ui/h07-7-claim-validation.md) · [Slice checkpoint](../hosting/design/mvp/h07-7-checkpoint.md)

| Priority | Batch | Acceptance test | Status |
| --- | --- | --- | --- |
| P1 | H07.7 local sender | Resolve only the test deployment’s journal and reach the account selector on both hosts | Passed |
| P1 | H07.7 workspace | Both authenticated Settings and bootstrap reads succeed on both hosts | Passed |
| P2 | H07.7 browser assertion | Follow the redirect and verify the final host and Home path | Passed |

The full Compose and hosted rollout rehearsal belongs to H07.8. Keep live delivery disabled.
