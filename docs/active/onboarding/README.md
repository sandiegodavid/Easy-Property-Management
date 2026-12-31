# Hosted portfolio onboarding

**Accepted design · no onboarding slices delivered.** [Backlog](../../FEATURE_BACKLOG.md) · [Product](../../PRODUCT_BRIEF.md) · [Architecture](../../ARCHITECTURE.md) · [Operator experience](../../ui/operator-experience.md) · [Team access](../SEC-002_DESIGN.md) · [Subscriptions](../../hosting/design/mvp/workspace-subscriptions.md)

Start with a customer who has 15 street addresses and ten minutes. They paste them, supply a shared city and state, confirm that they own all 15 homes and review the proposed addresses, classifications and time zones. They can then register the portfolio and start managing maintenance. No lease, contact, bank information or historical transaction is required. A manager with a mixed portfolio can delegate preparation, review exceptions and approve the proposed records in the same interface.

## What we promise

Offer ten pilot customers complimentary personal setup, optionally including a 20–30 minute walkthrough arranged manually. Ask for the smallest useful list. Help with the first rent cycle using recorded activity. Offer a finalized first owner statement only after [owner accounting](../owner-accounting/README.md) and S12D coverage gates pass. Self-service is available across hosted tiers when released. Assistance depends on staffing, consent and a regular seat. Revisit commercial pricing after measuring actual staff effort. Local environments support development, tests and synthetic demos only.

| Milestone | Customer can now | What still needs confirmation |
|---|---|---|
| [ONBOARD-001 · Portfolio](ONBOARD-001_DESIGN.md) | Organize properties and rental units, record ownership and begin maintenance | Occupancy, availability and unresolved exceptions |
| [ONBOARD-002 · Active tenancies](ONBOARD-002_DESIGN.md) | Record existing agreements and track rent prospectively | Earlier balances and financial coverage |
| [ONBOARD-003 · Financial cutover](ONBOARD-003_DESIGN.md) | Reconcile opening positions and qualify reporting by owner and period | Historical migration stays outside onboarding |

Each item includes browser delivery and server enforcement. The Primary owns the workspace. A client owner is a business relationship. A specialist is an invited person working in that workspace. “My properties” always refers to the operator business.

## Customer journey

```mermaid
flowchart TD
  Start[Choose goals] --> Solo[Self-service]
  Start --> Request[Request personal assistance]
  Request --> Invite[Schedule and invite temporary Editor]
  Invite --> Setup[Shared workspace preparation]
  Solo --> Setup
  Setup --> Manual[Manual entry with immediate effects]
  Setup --> Preview[Paste or upload and review]
  Preview --> Approve[Primary confirms exact operations]
  Approve --> Job[Resumable execution]
  Manual --> Domains[Owning modules and audit]
  Job --> Domains
  Domains --> Home[Home readiness and remaining work]
  Home --> Lease[Existing agreements and rent tracking]
  Lease --> Money[Opening positions and first-cycle review]
  Home --> End[End assistance and revoke access]
```

Assistance can end at any stage. Import completion, access expiration and readiness for daily operations are independent. Keep the ordinary app usable throughout.

1. In Welcome, promote **Get personal setup assistance** for Pilot 0. Also offer **Paste addresses**, **Upload spreadsheet**, **Add a property manually** and **Skip for now** as available. Ask what the customer has first. Offer simple instructions for a list, rent roll, individual records or nothing organized yet.
2. Select goals for organizing properties, maintenance, rent tracking and owner reporting. A temporary Home card and permanent **Settings → Portfolio setup** resume the same project. Properties links there for additions. Avoid a new permanent navigation destination.
3. Derive readiness from bounded source-owned reads. Persist objectives, deferrals, acknowledgments and project references. Show known counts only. No estimated lease denominator from occupied spaces. Keep optional gaps on the checklist. Group requests for input into one Needs action entry. Failed imports, uncovered expected rent and real operational deadlines need visible attention through their owning sources. Deduplicate by project or source identity.
4. Show immediate manual changes separately from batch results, with preparer, approver, counts, links, skipped or unresolved work and financial coverage. **Continue later** keeps the project. **Finish onboarding** completes satisfied goals. **Finish with incomplete setup** requires explicit acknowledgment of remaining work. Both finish actions end assistance, cancel outstanding invitations and hide the setup card. Module warnings remain. Reopen for additions without regranting access.

## Delivery and release gates

Use the slice numbers within each design in order. No release through a partially protected path. A self-service release may skip the assisted branch while its hosted gate is closed. Require the Primary session and ownership checks for self-service even then. Hide unavailable actions and enforce the same switches on the server.

| Order | Deliverable and exit gate | Focused sessions |
|---|---|---:|
| 1–2 | 001 S1–S2. Hosted access qualification and guided **manual pilot**. Observe live customer friction before expanding tooling. | 6–10 + 4–7 |
| 3–5 | 001 S3–S5. Paste, owners, duplicate review and safe execution. First bulk release after lost-response and restore proofs. | 6–10 + 5–9 + 7–12 |
| 6–8 | 001 S6–S8. CSV/XLSX, corrections and handoff, readiness and qualification. | 7–12 + 6–10 + 5–8 |
| 9–10 | 002 S9–S10. Existing lease recording and forward rent coverage. | 12–22 |
| 11–12 | 003 S11A–S11B, then S12C–S12D. Tenant openings and deposits precede owner accounting integration. | 20–36 |

Plan for **46–78 sessions** for 001, **78–136 overall** at roughly three productive hours each (234–408 hours). Manual pilot target is 10–17 sessions. Estimates include focused verification and exclude external qualification delays, outstanding owner accounting features and staff time serving customers. Re-estimate after manual pilot and ledger design validation.

Each slice must demonstrate its enabled UI with real temporary workspaces, generated contracts, keyboard and focus recovery, light/dark layouts, narrow screens, stale revisions, clear retry paths and server authorization. Include domain, integration and bounded-query tests. For schema or rule changes, update current greenfield dictionaries and shared read-only workspace/runtime audit validation, including valid and inconsistent snapshots. Record checkpoints, delivery status and relevant manual updates at implementation. Follow hosted backup and canary policy for any future deployment.

## Pilot evidence and scope changes

Measure elapsed portfolio setup, customer preparation and review minutes, specialist minutes per 25 units, accepted units, corrections, restructuring, first useful operation, objective completion and requests for assistance. Use minimal aggregate counters and voluntary timing feedback. Keep business content out of telemetry. Test the hypotheses of ≤15 minutes to supply data, ≤10 minutes to review, established portfolio within one business day, ≤60 specialist minutes per 25 units and ≥80% completion of selected goals. Aim for daily operations in one session and financial readiness within a rent cycle where supported. Any unauthorized write, silent duplicate or incorrect ownership assignment stops the affected release pending investigation.

After ten customers, polish paste if sufficient, improve deterministic mapping for common rent rolls, favor self-service if assistance is rarely used, or accelerate 002/003 if those bottlenecks dominate. Revisit [Universal Reader](../../research/universal-reader/README.md) only for material evidence such as >25% of workbooks needing restructuring, median effort >60 minutes per 25 units, recurring formats or persistent manual errors. Try reusable mapping recipes first. Inexpensive manual work is a reason to stop automating.

[DATA-002](../../archive/superseded-designs/DATA-002_DESIGN.md) and [DATA-003](../../archive/superseded-designs/DATA-003_DESIGN.md) are superseded. DATA-001 retains later provider/category intake, historical migration and advanced updates. Direct Sheets acquisition, rich collaboration, scheduling automation, dedicated staffing dashboards and arbitrary layout interpretation are deferred. APT-001 owns native multifamily support. DATA-004/005 remain independent exports.
