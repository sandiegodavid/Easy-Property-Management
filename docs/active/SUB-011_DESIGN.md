# SUB-011 · Independent read-only recovery

**Accepted future scope, not shipped.** [Subscriptions](../hosting/design/mvp/workspace-subscriptions.md) · [Backlog](../FEATURE_BACKLOG.md#workspace-subscriptions) · [Decision Q241](ai/decisions.md)

The hosted service is the only commercial edition. A customer should eventually be able to inspect their exported business records if Stedana is unavailable. Local development, test and synthetic demo runtimes are not the customer solution.

## Operator workflow

1. In hosted Settings → Data & Backup request a self-contained protected export after recent authentication and workspace authorization. Show snapshot time, record coverage, evidence counts, omissions, size and progress. Resume the same operation on retry.
2. Capture a consistent database snapshot and pin its exact evidence references. Read and verify each authorized original through Files. Include independently decryptable evidence bytes and an authenticated manifest of version, associations, hashes, sizes and completeness. Reprotect under customer-controlled recovery material delivered separately. Never package hosted keys, credentials, active grants, mail staging or executable jobs. A hosted backup containing R2 references cannot serve as this package.
3. Verify before publishing. On missing bytes, changed scope, failed verification or interrupted capture, withhold success, release holds safely and explain recovery. Allow ordinary exports independently. Explicitly explain key custody and loss. Qualify package encryption, version support and offline distribution before promising recovery.
4. Open a verified copy offline without hosted sign-in, subscription, network, KMS or R2. Browse properties, leases, financial records, related evidence and decision history. Export records or reports. Show integrity errors and unsupported versions explicitly. No editing, AI, synchronization, external operations, payment tools or local hosting support.

## Spreadsheet reuse

[DATA-004](DATA-004_DESIGN.md) can supply the read-only projection rules and [CSV contract](DATA-004_CSV_CONTRACT.md) for a future offline export from an already verified package. Offline reading must remain independent of hosted sessions and jobs. A CSV ZIP cannot open as a recovery package or demonstrate complete evidence custody.

## Acceptance

Test disconnected clean machine and unavailable host, wrong key, corrupt or missing blob, mixed workspace, revoked authorization during generation, replay and rollback, concurrent changes, no hosted secrets, read-only source integrity, bounded streamed export and indexed navigation. Verify actual evidence offline, not only manifest references. Rehearse supported version changes before customer reliance. This complements operational restore and never substitutes for it.

Estimate 4–8 sessions for export, 4–8 for reader, 3–5 for packaging and recovery checks. No implementation approval.
