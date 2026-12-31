# Property Management Product Brief

## Product purpose

Create an easy-to-use web application for independent landlords and property managers to run small portfolios without technical skills. The product should respect and leverage users' existing accounting and property-management knowledge rather than hiding useful professional concepts.

The product should make three questions easy to answer:

1. What needs my attention now?
2. How is the money doing?
3. What should happen next for each property, tenant, lead, or repair?

## Target customer

US third-party managers responsible for 10–100 rentable units across owners and independent landlords with 5–50 units. Initial AI discovery focuses on managers with 20–100 units. These ranges describe customers, not subscription limits.

They do not need technical skills, but they are expected to have practical accounting and/or property-management experience in the initial release.

They may manage:

- Properties they own themselves.
- Properties owned by clients.
- A mix of both.
- Single-family homes, condos, townhomes, and offices in the initial release.

## MVP promise

From one dashboard, a user can see what money is due, what is vacant, what needs attention, and drill into the underlying property, tenant, transaction, lead, or repair.

**Stedana is hosted-only for commercial use.** Managed identity, provisioning and encrypted recovery serve US managers (10–100 units) and landlords (5–50). Local operation supports development, tests and synthetic demos. [SUB-011](active/SUB-011_DESIGN.md) separately proposes independent offline access to exported records and evidence.

The [hosted MVP design](hosting/design/HOSTED_MVP_DESIGN.md) and [Hosted Live Architecture](hosting/ARCHITECTURE.md) define the hosted platform on Google Cloud and Cloudflare: Admin portal, operator onboarding, subscriptions, off-host backups, and independently scheduled releases. Pilot 0 (`H01–H06`) is LIVE / GO, `H07` automated Add Operator is deployed (live smoke & transactional email pending), `STORAGE-001` (R2 evidence storage) and `SUB-001`–`SUB-003` (unit-based subscriptions) are implemented and locally verified, and remaining `H08–H12` slices plus tenant `PORTAL-001` and owner `PORTAL-002` follow. Planned services remain gated on their qualification milestones rather than being claimed as deployed.

All four portals (Admin, Operator, Tenant, Owner) are **hosted-only in production** and support local development and testing. Development fixtures do not enable customer access to unfinished features.

## First hosted release — Pilot 0

Pilot 0 (`H01–H06` LIVE / GO, with `H07` automated Add Operator deployed and live smoke/email gates pending) serves capacity-qualified invited operators on unlimited-unit Pilot workspaces with nightly verified off-host backups, rehearsed self-service restore, continuously running containers, and one announced maintenance window. No Stripe, paid plan enrollment, per-operator update scheduling, or idle-wake automation. Manual handling is acceptable where ownership, safe retry, and operational time/cost are recorded. Isolation, identity, and recovery checks precede real records. Later hosted slices deliver the full commercial catalog and automation below.

## Hosted offering and future tenant payments

One verified operator identity owns one hosted workspace and one subscription. The same operator can work from multiple devices with full business permissions, subject to account, maintenance, storage and record-revision checks. [SEC-002](active/SEC-002_DESIGN.md) team roles are locally verified. Pilot 0 currently has one seat. Assisted onboarding requires hosted team qualification and a two-seat policy. Admin provisions operators within measured capacity; the target grows from a few toward 100 operators, without a fixed operator count or property/space allowance.

The [workspace subscriptions](hosting/design/mvp/workspace-subscriptions.md) design prices a workspace by active Spaces including vacant suites. Pilot 0 remains unlimited. A 30-day trial starts at claim with 100 units. Commercial tiers cover 10, 25, 50, 100 or a negotiated number. All include core tools, fair-use evidence storage and common recovery. Email and basic portals are included when qualified. SMS, managed AI and agent services are separate future options.

Admin invites an operator into a dedicated container with private persistent SQLite/files and a per-operator subdomain. Default to an empty workspace; a synthetic portfolio is optional. Business access remains disabled during setup. Managed Google sign-in or email-link login verifies the invited identity; successful claim activates access automatically after readiness and off-host recovery checks. Admin access is separate and requires MFA. Central login hands off to an exact registered operator origin with host-only sessions; knowing a subdomain does not grant access.

Settings shows units, guardrails and protection. Admin reviews requests before applying manual terms. Provider billing follows later. Expiry preserves time-limited reads and export without a permanent hosted Free fallback.

[Workspace CSV export](active/DATA-004_DESIGN.md) is implemented for the verified Primary across hosted plans. It gives operators a current spreadsheet snapshot of selected records, including retained archived work. Clearly identify any missing files. Keep the encrypted recovery option separately available.

[PAY-001](active/PAY-001_DESIGN.md) defines future hosted-only tenant rent payments, available to operators on any eligible hosted plan once separately qualified and delivered. Tenants have individual lease-scoped identities and no subscription charge. The intended feature covers rent balance, one-time bank payments, capped fixed-amount autopay, history/receipts and payment help. One verified owner/operator receives each lease's funds directly through the processor; recipient-paid processor fees are disclosed separately, with no initial EPM transaction markup. Choosing Stripe for operator subscriptions does not select or qualify a rent-payment processor. PORTAL-001 adds published lease terms, shared [Finance assessed late-fee explanations](modules/late-fees.md) and tenant issue reporting. PORTAL-002 adds owner-scoped rent/fees/terms/payments, concern reporting and reports. General messaging and unrestricted document libraries remain later extensions. Both portals include matching operator workflows and use source-owned records.

Tenant payments and the tenant/owner portals follow the hosting task in the immediate backlog order, rather than gating Pilot 0. PAY-001 must consume the hosted identity and effective subscription capabilities rather than create a separate manual pilot-entitlement system. Tenant grants, payment authorization, reconciliation and recovery safeguards still require payment-specific implementation and acceptance. No design here authorizes real funds or claims deployed payment capability.

## Workspace storage layout (hosted and local dev/demo)

Application code is Git-maintained separately from workspace data. In **hosted production**, each operator receives a platform-assigned private persistent mount outside the container image for SQLite and control stores, with protected platform secret/key custody and unattended encrypted off-host recovery to Cloudflare R2 + GCP Cloud KMS; under [STORAGE-001](hosting/design/mvp/r2-evidence-storage.md) (implemented locally, pending live rollout), hosted managed evidence blobs move to encrypted Cloudflare R2 (`epm-evidence`) with reference-only backups. Operators do not choose server paths or supply a passphrase for scheduled hosted backups.

In **local development, testing, and demo mode**, a workspace is an external folder outside the application checkout containing the SQLite database, attachments, exports, and portable backups. A small Git-ignored machine-local locator records the selected path without storing operating records.

Each workspace shares a small non-secret manifest and portable layout:

```text
chosen-workspace/
├── workspace.json              # workspace ID, display name, format version
├── database/property-management.sqlite
├── files/                      # documents and attachments
├── exports/
└── backups/
```

Database references to attachments use workspace-relative paths so the whole workspace can be exported, backed up, or restored cleanly without rewriting machine-specific absolute paths. In hosted deployments, provider credentials and encryption keys remain in protected platform custody outside portable data; in local dev/demo mode, optional credentials remain in the OS credential store. While the database is live, backups use SQLite's consistent-backup mechanism rather than copying only the main database file.

## Design principles

- Prefer plain language: “Money received,” “Still due,” “Needs attention,” and “Service providers.”
- Keep familiar accounting and property-management concepts available when they help experienced users make decisions.
- Make the dashboard an actionable inbox, not a wall of charts.
- Preserve context while drilling down: portfolio → property → space → lease → source record.
- Keep one primary action per screen and use guided, forgiving workflows.
- Pair every status color with clear text and an icon where useful.
- Every aggregate report must open the records behind the number.
- AI may draft and summarize, but users must approve anything sent, signed, or committed.
- AI proposes, a human decides and Stedana remembers. State-changing proposals go to Needs action with original evidence, immutable acknowledgements and audit. Preserve manual paths. Redact all PII before external inference or agent disclosure. Customer activation requires qualification and pricing requires measured costs.
- The post-MVP voice-note extension treats audio as an input to transcription rather than a required permanent record; it retains the editable transcript, AI summary, and operator review history.
- Residential lease decisions use consistent, documented criteria and must not use familial status or another protected characteristic. Household information is limited to lawful occupancy and lease-administration needs.
- Applicant credit and financial evidence is collected for a stated purpose with consent, redacted where practical, and assigned a retention or deletion date.
- Jurisdiction-based notice alerts show the rule source, effective date, and last verification and require operator confirmation; they are planning aids, not legal advice.
- AI issue diagnosis and provider suggestions are advisory, surface possible safety or emergency escalation, and never contact or assign a provider without operator approval.

## Confirmed operator experience

The [UI-001 operator design](ui/operator-experience.md), confirmed September 23, 2026, defines the interaction contract: configurable Home, Properties, Owners, Leasing, Money, Maintenance, and Providers destinations; searchable property/owner directories; contextual workspaces; system-default appearance on first run with explicit Light/Dark override; and inline disclosure through the entire non-editable summary bar. Inputs and commit actions appear only inside expanded content or dedicated workflow pages. Show the hint: “Click anywhere on an item’s summary bar to expand or collapse its details.”

Home separates actionable, waiting, and upcoming work, with visible appointments and information gaps. Waiting retains follow-up context without changing original deadlines or concealing urgent unresolved work. Information review distinguishes recorded information, missing required information, review needs, and justified non-applicability. Resumable drafts, source drill-down, and precise partial-success feedback support operator trust.

Planned post-MVP workflows include manual eviction/legal-matter preparation and process tracking with attorney/provider links, evidence, dated milestones, confirmed deadline sources, and explicit closure outcomes. It does not infer legal eligibility or automatically change leases, occupancy, or money. Property-linked HOA work covers violation notices and narrow coordination of an HOA-covered common-element repair: one Maintenance-owned case can appear across affected managed condo units while retaining every association contact and follow-up until physical verification. Standing rules management, architectural approvals, assessments, and broader HOA administration remain post-MVP.

[Planned onboarding](active/onboarding/README.md) starts with an address list. Offer guided manual entry, paste, CSV and Excel across hosted tiers. The Primary can invite a temporary restricted Editor for personal assistance. Manual changes take effect immediately. The Primary reviews and approves bulk creation. Establish maintenance first, then record existing leases and track rent prospectively. Qualify opening positions and owner statements separately. Direct Sheets access, provider bulk intake and historical migration are outside the pilot.

## Future accessibility for complete beginners

Later phases may support users with little or no accounting or property-management experience through guided setup, plain-language explanations, contextual checklists, safe defaults, and step-by-step workflows. This should add a beginner-friendly layer without removing the professional detail that experienced operators rely on.

## Business modules and functional direction

This catalog describes business areas, not a claim that every workflow is delivered or an immediate hosting prerequisite. Use the backlog for current phase/status; HOSTED-001 and the tenant/owner follow-up define immediate delivery priority.

1. **Home** — overdue rent, urgent repairs, upcoming showings, expiring leases, money summary, and a simple value snapshot showing tracked income, estimated cost avoided and time saved, retention, and issue-resolution speed. Metrics show their source records and clearly label estimates and operator-configured baselines.
2. **Properties** — owned versus managed relationship, property type, spaces, occupancy, and history.
3. **Tenants, leases, and condition reports** — contacts, terms, agreed deposits, dates, document storage, effective-dated changes, and evidence-backed pre-move-in/post-move-out walkthroughs.
4. **Payments, deposits, and expenses** — expected, received, partial, late, and outstanding rent; payment methods and prepaid-check deposit reminders; security-deposit receipt and operator-approved settlement; owner-reported rent receipts; expenses, vendors, categories, and receipts.
5. **Owner management** — [planned owner accounting](active/owner-accounting/README.md) separates economic entitlement, custody and available funds. Review agreements, management fees, reserves and manual disbursements. Explain each amount in a finalized owner statement with selected evidence. Owner-reported rent and general concerns remain distinct.
6. **Listings, leads, and applicants** — manual listing creation, lead pipeline, showing schedule, offers and counteroffers, applications, lawful applicant qualification records, supporting financial evidence, and human approval decisions.
7. **Communications and reminders** — a manual local owner/tenant interaction ledger, typed property/lease/rent context, and task-based rent or renewal follow-up. It records completed or received contacts; it does not send or ingest messages in this slice.
8. **Maintenance intake** — start with manual evidence, then one qualified Gmail route with explicit coverage and recovery. Each message has one identity and independently reviewed problem items. Dedupe each effect. No automatic dismissal.
9. **Maintenance follow-through** — review matching, urgency, vendor inquiries, repeated follow-ups, appointments, physical verification and invoice differences. Deterministic spending authority and owner-safe repair history work without AI.
10. **Repairs** — operator-approved owner- or tenant-raised issues, reporter attribution, priority, quotes, assignment, cost, and work journals.
11. **Service providers** — configurable service categories, past work, preferred/avoid status, references, and external-review links.
12. **Reports** — occupancy, rent roll, delinquency, income/expenses, owner balances/disbursements, leasing funnel, and repair cost, all with drill-down.
13. **Lease intelligence** — review cited extracted fields, discrepancies, amendments and scoped questions. Owner statement explanations and remote assistants remain conditional. Generic document drafting, autonomous actions and legal research are excluded.

In the core operator workflow, the operator records or approves rent receipts and rental/property issues reported by owners or tenants and identifies who raised each item. Direct tenant and owner sign-in follow immediately after hosting: PAY-001 supplies the paid payment engine for PORTAL-001, and PORTAL-002 supplies owner access. The initial portal plan includes their required workflows and source prerequisites after hosting.

The [AI architecture](active/ai/README.md) governs optional capabilities. Enable on informed opt-in only. Stedana owns monitoring of its configured sources. Operator-authorized deterministic alerts are separate from external business actions.

In a later extension, standalone voice notes may be recorded in the application or imported as audio files. The MVP does not record phone calls. After successful transcription, the source audio does not need to be retained. The application keeps the recording or import metadata, editable transcript, AI summary, confidence information, and operator decision.

The current operator application records payment methods, including externally arranged automatic bank payments, without initiating transfers or storing online-banking credentials. Planned hosted PAY-001 adds processor-mediated collection through its separate tenant authorization boundary. A future-dated prepaid check covers one complete rent-expectation period, creates a property-local deposit reminder, and is not counted as received income until a confirmed correlated receipt/allocation handoff. Returned, voided, and replacement checks retain history without storing raw check or bank data.

## MVP scope boundaries

These boundaries apply to the initial hosted MVP (Pilot 0 and core operator workflows). The hosted platform includes managed operator identity, subscriptions, automated provisioning/recovery, and operational email. PAY-001 defines planned hosted tenant rent payments, individual tenant access, and payment-specific transactional email; PORTAL-001/002 define scoped tenant/owner portals; NOTIFY-001 and RENT-NOTICE-001 define paid automated notices; FIN-004 separately owns planned bank feeds/reconciliation. The backlog schedules hosted and portal delivery explicitly; design approval alone does not establish payment or portal availability.

- Initiating online rent payments or autopay, bank feeds, or reconciliation (planned in PAY-001 and FIN-004). The current operator app may record an externally arranged automatic-payment method.
- Advanced configurable roles and unscheduled public intake. SEC-002 team access is a hosted prerequisite for assisted setup. Tenant and owner portals remain separate.
- Unqualified automated email/SMS sending (planned in NOTIFY-001 and RENT-NOTICE-001).
- Listing syndication, automated or third-party tenant-screening integrations, or e-signature. Manual application and approval records are included.
- AI-assisted showing coordination, negotiation drafting, rent or renewal recommendations, and vacancy or delinquency risk scoring. AI-assisted documents and listing drafts are included with operator approval.
- Live reputation aggregation from Google, Yelp, Angi, or other third parties.
- Multi-unit apartment-building operations.
- Trust accounting, automated bank movement for owner disbursements, full bookkeeping, or commercial CAM reconciliation. OWNER-002 supports operator approval and records external disbursements. Only a separately qualified PAY-002 route can initiate a processor transfer with explicit authorization.

## Core data-model decisions

- A property may be self-owned, client-managed, or both through an explicit relationship record.
- Hosted production assigns one verified operator identity to one private workspace and subscription; multiple devices share full business permissions with revision conflicts rather than silent last-writer-wins saves. Local dev/demo mode runs one workspace without login.
- Hosted workspaces use platform-assigned private persistent directories outside container images, with separately reserved control/scratch capacity and verified encrypted off-host recovery; replacing a container does not delete its workspace. In local dev/demo mode, the selected workspace path lives in a machine-local locator outside both Git and the workspace, and the workspace itself has a stable ID and versioned, non-secret manifest.
- Attachment references are workspace-relative. Workspace relocation and restore verify the complete database-and-files set before switching the locator.
- A shared “space” concept supports homes, condos, townhomes, office suites, and later apartment units.
- The US-only MVP requires US property addresses and stores one canonical US IANA time zone inferred locally from each structured address; date-relative lease, finance, task, and reporting behavior uses that property zone rather than the server process's ambient time zone. International addresses, time zones, and currencies are deferred.
- One party/contact model supports owners, tenants, prospects, vendors, and companies in different roles.
- Financial entries use dated source records and drill-down allocations; settled records are voided/reversed rather than deleted.
- Owner-reported rent receipts record who reported them, when they were reported, how the owner received the funds, supporting evidence, and verification status so income is not counted twice.
- Owner disbursements retain the property, accounting period, amount, approval, payment date, method/reference, and status.
- Rent changes are effective-dated; historical rent is not overwritten.
- Applicant records distinguish lawful occupancy and lease-administration information from protected characteristics, which are not approval criteria.
- Applicant financial records retain the stated purpose, consent, source, received and verified dates, redaction status, decision use, and retention or deletion date.
- Lease-approval decisions retain the criteria applied, reviewer, decision, reasons, conditions, and any consumer-report adverse-action follow-up.
- Rent-adjustment rules are versioned by jurisdiction, effective date, source, and last verification; alerts retain the rule version and operator confirmation used for the calculation.
- Rent receipts retain an immutable actual payment-method snapshot; the product does not maintain an expected payment method. Future-dated checks remain scheduled instruments until their deposit is confirmed.
- Move-in and move-out condition reports preserve separate observations and supporting files for the lease's space. Comparisons may identify possible damage or maintenance needs, but only a separate operator-reviewed financial workflow may approve a security-deposit deduction or refund.
- Providers may have multiple configurable service categories, and AI suggestions retain their rationale, evidence, confidence, safety flags, and operator decision.
- Every rental or property issue records the reporter and reporter role—owner, tenant, manager, or staff—along with its category and communication history.
- Each admitted message retains its exact source revision, permitted attachments and provenance. Prevent replay from duplicating a decision while allowing several explicitly reviewed problems in one message.
- Voice-note intake retains the recorder, recorded or imported time, processing status, and editable transcript without requiring the source audio to remain after successful transcription.
- Retain approved source evidence, field-level provenance, matching rationale, operator edits, decisions and command receipts. Temporary unrelated messages expire under the governed policy.
- Work journals and key communication events are append-only history.
- Stable identifiers preserve relationships across records. Complete protected portability must preserve financial totals, attachments, ingested-message history, voice-note transcripts, AI output and review decisions. Exclude external account credentials and require reauthorization after restore. Ordinary spreadsheet exports exclude attachment contents and history.
