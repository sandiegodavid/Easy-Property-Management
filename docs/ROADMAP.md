# Product Roadmap

## Now — Hosted foundation and Pilot 0

HOSTED-001 [Pilot 0 (`H01–H06`)](hosting/design/mvp/delivery-plan.md#implementation-slices) is **LIVE / GO** (2026-11-24) under the [backlog](FEATURE_BACKLOG.md): private container/storage, managed identity, Admin-lite onboarding, Free 50 MB usage safeguards, nightly verified off-host recovery, GCP observability, and `$250/mo` budget alerts are live for invited Free operators within qualified capacity (no Stripe, idle-wake automation, or per-operator update scheduling).

Use observed repeat use, support time and before-credit spend to decide further investment. H07–H12 add automated provisioning, paid tiers/recovery, subscriptions, independent updates, idle-wake and paid/growth qualification. Launch/growth budgets are $250/$300 monthly before credits, subject to measured workloads; no 100-operator guarantee follows from a small pilot.

## Next — Tenant and owner portals

PORTAL-001 and PORTAL-002 follow HOSTED-001 in priority. [Their plan](active/PORTALS_IMPLEMENTATION_PLAN.md) includes rent, late-fee calculations/explanations, published lease terms and payments across operator/tenant/owner workflows, tenant issue reporting, and owner concerns/reports. Reuse [GA Finance late-fee assessment](modules/late-fees.md) and qualify PAY-001/002 payment execution before portal acceptance. Portals are hosted paid features after qualification, not Pilot 0 work. Owner-tier inclusion remains provisional until commercial confirmation.

## Core product scope and other functional work

Stedana is **hosted-first** (December 11, 2026): production customers run in isolated hosted workspaces, while local single-operator mode remains a development, test, and synthetic-demo mode. Current module/UI guides describe delivered operator workflows. The following product areas retain the status and phase recorded in the backlog; this list is not a claim that they are all implemented or immediate prerequisites to hosting.

Deliver complete, understandable workflows for:

- One verified operator per isolated hosted workspace with managed sign-in, off-host encrypted recovery, and portable encrypted export (with local external-workspace mode retained for development, testing, and demos).
- Portfolio setup for self-owned and client-managed properties.
- Reviewed Excel and read-only Google Sheets snapshot imports for properties, owners, and providers, with explicit create/link/skip and duplicate-safe retries.
- The confirmed [operator experience](ui/operator-experience.md): configurable navigation, property/owner directories, Providers, Light/Dark Settings, full-summary-bar inline expansion, drafts, information reviews, and visible waiting/follow-up work.
- Manual eviction/legal-matter tracking with attorney links and sourced milestone/deadline records, plus property-linked HOA violation notices with explicit response and closure.
- Single-family homes, condos, townhomes, and offices.
- Tenants, leases, pre-move-in/post-move-out condition reports, rent tracking, security-deposit settlement, recorded payment methods, prepaid-check deposit reminders, expenses, and a manual owner/tenant communication ledger with task follow-up.
- Jurisdiction-sourced notice-deadline alerts and effective-dated rent adjustments with operator confirmation.
- Owner-reported rent receipts, client-owner concern tracking, owner balances, and manual owner-disbursement tracking.
- Operator-recorded owner/tenant reports with clear attribution for rental and property issues.
- Hosted ingestion of issue messages and attachments from connected Gmail, Outlook.com/Hotmail, and SMS sources, plus voice notes, into the operator review queue.
- AI-assisted issue detection, structured field extraction, property/reporter matching, urgency suggestions, duplicate detection, advisory diagnosis, maintenance triage, and provider recommendations informed by internal history, outcomes, response times, costs, and recorded reputation data.
- Voice-note recording/import with AI transcription, concise issue summaries, editable results, and review history.
- Listing, lead, showing, offer, application, applicant-financial, and human lease-approval tracking.
- Approved document templates plus AI-assisted document drafting, summarization, comparison, and rental-listing drafts with operator approval.
- Repair intake, quotes, configurable provider categories, vendor history, and work journals.
- Action dashboard and drill-down reporting.

Success means a small operator can complete monthly rent, vacancy-to-lease, and repair-to-completion workflows, review legal/HOA next actions, and migrate initial property/owner/provider records without maintaining a parallel tracking spreadsheet. Legal outcomes, actual move-out, repairs, and financial actions remain separately confirmed facts.

## Other planned functional extensions

- Broader HOA profiles, standing rules management, architectural approvals, assessments, and board administration; MVP includes violation notices and narrow coordination of HOA-covered common-element repairs.

- Online payments, autopay, bank feeds, and recurring expenses.
- Connected-account email/SMS reminders and two-way communication, plus calendar connections. The manual COM-001 ledger remains MVP scope.
- Owner statements and management fees.
- Listing syndication, third-party tenant-screening integrations, and e-signatures.
- AI-assisted showing coordination and negotiation drafting with user approval.
- AI recommendations for rent adjustments, renewals, vacancy risk, and delinquency risk.
- Vendor quote requests and manually managed external reputation links.
- Basic commercial rent-adjustment planning and office operating-expense support.

## Later — Scale and optimize

- Multi-unit apartment-building support, including common areas, turnovers, and bulk actions.
- Trust accounting, automated owner fund transfers, advanced commercial leases, CAM/NNN reconciliation, and accounting integrations.
- Live reputation integrations and vendor monitoring.
- Custom reports, scheduled exports, advanced permissions, public API, and advanced lease/balance/history migration or update imports. Initial property/owner/provider create/link/skip intake is MVP scope.

## Later hosted extensions — Collaboration and interoperability

- Advanced staff roles and collaboration beyond the single-operator hosted foundation.
- Remote hosted MCP gateway (Streamable HTTP + per-workspace OAuth) for external-agent interoperability if requested by operators.
- Portable workspace export and import safeguards preserving stable IDs, history, attachments, and financial totals without lock-in.
- Secure direct intake from owners and tenants.
- General messaging, unrestricted document libraries and advanced portal dashboards beyond the initial scoped portals.
- Advanced approval workflows, public API access, and event webhooks.
