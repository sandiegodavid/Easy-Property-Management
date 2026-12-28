# Hosted AI system

[Design index](README.md) · [Current architecture](../../ARCHITECTURE.md) · [Decision log](decisions.md)

An operator opens Home and sees a possible leak. Stedana can show when Gmail last synced, what the tenant reported, why a unit was suggested and what remains uncertain. Reviewing the evidence and approving the issue calls Maintenance. A later contractor reply gets its own receipt. Completing an appointment still leaves the question of a successful repair open.

## Component boundaries

```mermaid
flowchart TB
  UI[Operator browser] --> API
  subgraph Operator["One isolated operator container"]
    API[Application API] --> Review[Needs action and advisory previews]
    Jobs[Durable executor] --> Workflow[Bounded workflow handlers]
    API --> Workflow
    Workflow --> Context[Source context and redaction]
    Context --> Gov[AI Governance]
    Gov --> Validate[Evidence and domain validation]
    Validate --> Review
    Review -->|Human confirms| Command[Owning domain command]
    Command --> DB[(Workspace SQLite and audit)]
    Jobs --- DB
    Gov --- DB
  end
  subgraph Host["Host services"]
    Gmail[Mailbox connector]
    Gateway[Model gateway]
    Files[Evidence proxy]
    Control[Identity, grants, quotas and recovery fences]
  end
  Workflow <--> Gmail
  Gmail <--> Mail[Gmail API]
  Gov <--> Gateway
  Gateway <--> Provider[Qualified paid API]
  Workflow <--> Files
  Files <--> Storage[Encrypted evidence]
  Control --> API
  Control --> Gateway
  Control --> Gmail
  Control --> Admin[Admin health and incident review]
  Agent[Future external client] --> MCP[Remote MCP] --> Control
```

These are logical boundaries. Keep the existing React application, FastAPI modular monolith and one SQLite writer per workspace. Only host connectors need new service boundaries initially. Neither the control plane nor the gateways can issue domain commands. Keep credentials separate even if deployment tooling is shared. Host identity determines workspace membership, never a caller-supplied ID. [Hosted composition](../../hosting/ARCHITECTURE.md) remains authoritative for deployment.

| Existing component | Reuse | Missing before enablement |
|---|---|---|
| [AI Governance](../../modules/ai-governance.md) | Reservations, redaction interfaces, run and draft history, single-effect approval, recovery | Hosted routes and managed binding, versioned validators, result promotion, paid adapter, recovery and metering |
| [Intake](../../modules/intake.md) and [Files](../../modules/files.md) | Exact evidence, revisions, audit, verified bytes and replay | Temporary mailbox staging, admission from staging and per-problem review |
| [Home](../../modules/operator.md) and [Tasks](../../modules/tasks.md) | Attention, waiting, scheduling and drill-down | AI and source contributors, coverage and deduplication |
| Maintenance, Communications, Leases and Finance | Domain checks, revisions, receipts and corrections | Qualified proposal handlers, evidence bindings and guided discrepancies |
| Host operations | Identity, encrypted recovery, logs and cost monitoring | Grant checks, host gateway, monitoring capacity, incident review and separate AI accounting |

## Hosted Operator access

Today both hosted admission paths deny `/api/ai` and the shell disables AI Settings and saved reviews. A1a adds one explicit method and path policy shared by hosted middleware and managed business admission, intersected with registered operations and current session capabilities. Require the normal host, workspace, origin, CSRF, storage, edit and commit checks. Default deny including unlisted verbs, aliases and action types. Ordinary records access alone never enables inference.

| Slice and capability | Allowed Operator surface |
|---|---|
| A1a · `ai.settings` | `/settings/ai` reads `GET /api/ai/managed/settings` for availability, policy, destination and limits. Enrolled operators can `PUT /api/ai/managed/grants/{capability}` with expected revision and key to consent, pause, resume or revoke. Always allow withdrawal of an existing grant with valid workspace access |
| A1b · `ai.history` | `GET /api/ai/drafts`, `GET /api/ai/drafts/{id}` and `GET /api/ai/command-operations/by-key/{key}` filtered to authorized managed actions and original actor scope. Saved links at `/ai/review/:id` use the same checks |
| A1b · `ai.review` | `PATCH /api/ai/drafts/{id}` and `POST` to its `/approve` or `/dismiss` suffix only for registered advisory drafts with current review permission. Require draft version and key. Source-backed decisions use their owning contracts |
| A1d · `ai.follow_up` | Under `/api/maintenance-issues/{issueId}/follow-ups`, allow `POST /preview`, `POST /requests`, `GET /requests/{id}`, `GET /requests/by-key/{key}` and `POST /requests/{id}/cancel`. Start and preview require enrollment, grant and readiness. Scope recovery and cancellation to the original authorized operation |

A1b resolves the managed connection from host assignment, release qualification and operator consent. Only the host owns credentials and routing. Persist an opaque binding revision and provenance. Bypass local keyring configuration entirely. Deny customer connection management, credentials, probes, endpoint/model selection, profile and limit changes and arbitrary generation. A1d enables the first renderer and action only after A1c controls pass.

Unenrolled Settings explains availability and offers manual work. Pause, revocation or loss of enrollment fences generation and pending AI decisions. Cancel and permitted read-only history or original receipts remain available subject to current workspace, record and retention checks. Never reveal another workspace's existence. Test both admission paths with enabled and disabled Settings, direct links, forbidden methods, lost responses, revoked consent and removed membership.

## Authority for each interaction

| Interaction | Automatic work | Human boundary |
|---|---|---|
| Authorized observation | Capture, deduplicate, schedule, classify, audit and surface attention | Scope and processing must already be authorized |
| Operator asks for advice | Return validated cited answer or editable preview inline | Accepting text is advisory only |
| Background draft or proposed mutation | Persist a pending item and acknowledgement | Needs action, including when opened contextually. Show exact effects before confirmation |
| Consequential action | Recheck current evidence and permissions | Explicit domain confirmation for financial, contractual or assignment effects |
| Outbound action | None by AI | Operator sends in their own channel or uses an independently authorized domain workflow. Recording contact is separate |
| System alert | Deterministic rule to a verified operator who opted in | No generated wording, third-party communication, payment or dispatch |

For a complete low-risk item, one informed confirmation suffices. Otherwise prefill the existing form, identify missing information and preserve edits on conflict. A denial leaves normal manual commands available subject to ordinary permissions. Suggestions never teach standing policy. Store preferences, authority and history as explicit domain records. No invisible model memory, generic chat, autonomous loop or model tool access.

## Experience and scope

Use Home, issue detail, Lease, Money, Files and Settings. The non-editable summary bar toggles inline detail. Keep controls inside the panel, preserve focus and keyboard access, show progress without blocking navigation and recover the original request across devices. Keep sensitive text out of global previews, activity, URLs and analytics. Reveal authorized details only in the owning workflow. Follow [operator interaction](../../ui/operator-experience.md) and [client contracts](../../ui/frontend-architecture.md). Settings separates assistance, monitoring and external grants. Admin sees sanitized exceptions.

Only hosted delivery is commercial. Synthetic local demos and tests use fixtures. Portable recovery is separate. Exclude keep-or-sell scoring, screening, legal or ordinance research, generated reminders, generic document drafting, autonomous actions, external provider search and production BYOK. Scheduled reminders use application rules. Future discovery, new modalities or clients require separate decisions. Do not build a broker, orchestration language, dedicated vector store or another management console without measured need.

Use [phase estimates](delivery-plan.md) once across these boundaries. [Security](security-and-privacy.md), [release gates](evaluation-and-release.md) and [cost accounting](observability-and-economics.md) apply to every workflow, including conditional ones.
