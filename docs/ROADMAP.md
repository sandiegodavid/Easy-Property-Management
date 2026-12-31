# Product Roadmap

## Now — Hosted foundation and Pilot 0

HOSTED-001 [Pilot 0 (`H01–H06`)](hosting/design/mvp/delivery-plan.md#implementation-slices) is **LIVE / GO** under the [backlog](FEATURE_BACKLOG.md), and **`H07` automated Add Operator** is deployed on Pilot 0 (`stedana.com`; live `SMOKE-01`–`SMOKE-05` verification and live transactional email remain open gates). **`STORAGE-001`** (Cloudflare R2 evidence storage retiring the legacy 50 MB logical storage quota in favor of `unmetered_fair_use` + flat `r2-sqlite-v1` host-disk safety limits) and **`H08` (`SUB-001`–`SUB-003`)** (unit-based subscription policy, usage reporting, and capacity enforcement) are implemented and locally verified, pending live GCP/Cloudflare rollout and hosted qualification.

Use observed repeat use, support time, and before-credit spend to gate remaining commercial slices: `SUB-004`–`SUB-008` (commercial plan management/trials), `H09` (Stripe billing), `H10` (independent updates), `H11` (Trial idle-wake), and `H12` (paid/growth qualification). Launch/growth budgets are \$250/\$300 monthly before credits, subject to measured workloads; no 100-operator guarantee follows from a small pilot.

## Next — Tenant and owner portals

PORTAL-001 and PORTAL-002 follow HOSTED-001 in priority. [Their plan](active/PORTALS_IMPLEMENTATION_PLAN.md) includes rent, late-fee calculations/explanations, published lease terms and payments across operator/tenant/owner workflows, tenant issue reporting, and owner concerns/reports. Reuse [GA Finance late-fee assessment](modules/late-fees.md) and qualify PAY-001/002 payment execution before portal acceptance. Portals are hosted paid features after qualification, not Pilot 0 work. Owner-tier inclusion remains provisional until commercial confirmation.

[Owner accounting](active/owner-accounting/README.md) supplies the owner portal prerequisites. Deliver accounts, management fees, manual settlements and statements independently first. Qualify financial onboarding separately for existing positions. Owner-facing payments and portal publication follow their own release checks.

## Core product scope and other functional work

Stedana is **hosted-first**: production customers run in isolated hosted workspaces. Local use is limited to development, tests and synthetic demos. [Independent read-only recovery](active/SUB-011_DESIGN.md) is planned separately. Current module/UI guides describe delivered operator workflows. The following product areas retain the status and phase recorded in the backlog; this list is not a claim that they are all implemented or immediate prerequisites to hosting.

Deliver complete, understandable workflows for:

- One verified operator per isolated hosted workspace with managed sign-in, off-host encrypted recovery, and portable encrypted export (with local external-workspace mode retained for development, testing, and demos).
- [DATA-004 workspace CSV export](active/DATA-004_DESIGN.md) gives the Primary a current spreadsheet snapshot. Core records, Money, operational records and document metadata are implemented. See the [qualification checkpoint](active/DATA-004_CHECKPOINT.md) before rollout.
- Portfolio setup for self-owned and client-managed properties.
- [Hosted onboarding](active/onboarding/README.md) starts with hosted team qualification and a manual assistance pilot. Follow with address paste, approved CSV/XLSX portfolio intake, existing lease recording and forward rent tracking. Qualify opening positions and owner statements separately.
- The confirmed [operator experience](ui/operator-experience.md): configurable navigation, property/owner directories, Providers, system-default appearance with Light/Dark override in Settings, full-summary-bar inline expansion, drafts, information reviews, and visible waiting/follow-up work.
- Manual eviction/legal-matter tracking with attorney links and sourced milestone/deadline records, plus property-linked HOA violation notices with explicit response and closure.
- Single-family homes, condos, townhomes, and offices.
- Tenants, leases, pre-move-in/post-move-out condition reports, rent tracking, security-deposit settlement, recorded payment methods, prepaid-check deposit reminders, expenses, and a manual owner/tenant communication ledger with task follow-up.
- Jurisdiction-sourced notice-deadline alerts and effective-dated rent adjustments with operator confirmation.
- Owner-reported rent verification and client-owner concerns, followed by [owner financial accounts, management fees, manual disbursements and statements](active/owner-accounting/README.md).
- Operator-recorded owner/tenant reports with clear attribution for rental and property issues.
- Manual message review first. Qualify one scoped Gmail connection or a forwarding alternative. Other channels are deferred.
- [Managed AI program](active/ai/delivery-plan.md) — synthetic evaluation, contextual drafting, manual triage, one qualified mail transport, lifecycle assistance and cited lease intelligence. Owner narratives, photos and external MCP depend on measured demand and safety.
- Voice notes and transcription are separately gated later extensions.
- Listing, lead, showing, offer, application, applicant-financial, and human lease-approval tracking.
- Compare reviewed lease terms and evidence. Generic AI document drafting is outside this program.
- Repair intake, quotes, configurable provider categories, vendor history, and work journals.
- Action dashboard and drill-down reporting.

Success means a small operator can complete monthly rent, vacancy-to-lease, and repair-to-completion workflows, review legal/HOA next actions, and establish properties and owners without maintaining a parallel tracking spreadsheet. Legal outcomes, actual move-out, repairs, and financial actions remain separately confirmed facts.

## Other planned functional extensions

- Broader HOA profiles, standing rules management, architectural approvals, assessments, and board administration; MVP includes violation notices and narrow coordination of HOA-covered common-element repairs.

- Online payments, autopay, bank feeds, and recurring expenses.
- Connected-account email/SMS reminders and two-way communication, plus calendar connections. The manual COM-001 ledger remains MVP scope.
- Listing syndication, third-party tenant-screening integrations, and e-signatures.
- AI-assisted showing coordination and negotiation drafting with user approval.
- AI recommendations for rent adjustments, renewals, vacancy risk, and delinquency risk.
- Vendor quote requests and manually managed external reputation links.
- Basic commercial rent-adjustment planning and office operating-expense support.

## Later — Scale and optimize

- Multi-unit apartment-building support, including common areas, turnovers, and bulk actions.
- Trust accounting, automated owner fund transfers, advanced commercial leases, CAM/NNN reconciliation, and accounting integrations.
- Live reputation integrations and vendor monitoring.
- Custom reports, scheduled exports, detailed financial CSVs (DATA-005), advanced permissions, public API, and advanced lease/balance/history migration or update imports. Initial property/owner/provider create/link/skip intake is MVP scope.

## Later hosted extensions — Collaboration and interoperability

- Advanced staff roles beyond [SEC-002](active/SEC-002_DESIGN.md). Hosted team qualification moves earlier for assisted onboarding. Bulk provider intake stays in DATA-001.
- Remote hosted MCP gateway (Streamable HTTP + per-workspace OAuth) for external-agent interoperability if requested by operators.
- Portable workspace export and import safeguards preserving stable IDs, history, attachments, and financial totals without lock-in.
- Secure direct intake from owners and tenants.
- General messaging, unrestricted document libraries and advanced portal dashboards beyond the initial scoped portals.
- Advanced approval workflows, public API access, and event webhooks.
