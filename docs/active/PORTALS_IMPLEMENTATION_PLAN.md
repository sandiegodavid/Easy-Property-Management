# Tenant and owner portal delivery plan

Status: planned for implementation after HOSTED-001; not delivered. This plan expands
PORTAL-001/002 in the [backlog](../FEATURE_BACKLOG.md). It does not add either portal
to the capacity-qualified Pilot 0 cohort. Use the [hosted foundation](../hosting/design/HOSTED_MVP_DESIGN.md),
[current module ownership](../ARCHITECTURE.md) and [payment design](PAY-001_DESIGN.md).

## Development and deployment

All four portals (Admin, Operator, Tenant, Owner) are **hosted-only in production** (hosted-first decision, December 11, 2026) and support local development and testing. See the [deployment matrix](../hosting/design/mvp/scope.md#development-and-production-deployment-boundary). Include isolated synthetic fixtures, local launch configuration, and role/origin tests in each portal's detailed design before implementation. Development-only test adapters cannot authorize production access or real transfers. Standalone local dev Operator launches must not register tenant/owner APIs or expose those portals. This does not change paid-hosted entitlements or include portals in Pilot 0.

## Independent portal releases

Tenant and Owner have separate versioned artifacts and deployment assignments, independent
of Admin and per-workspace Operator runtime releases. Their detailed designs must include
standalone build/package/serve contracts, required API/auth/schema compatibility, canary
and rollback/status handling. Reuse existing UI packages at build time without requiring
all portals to ship the same version. Validate each portal against all admitted source
versions it may reach; new shared backend capability needs an explicit compatible source
upgrade, not another workspace writer. Asset-only rollback never restores business data.
Active forms/payment attempts retain original identities across asset refresh; a refresh
must not initiate another transfer. This remains future portal delivery, not Pilot 0.

## Shared experience and authority

All three portals use the same source-owned rent, assessed late fees, lease terms and
payment states. Operator controls publication, corrections and handling; tenants and
owners get explicitly scoped projections, never operator API access. Pending bank
processing is not received money; payout is distinct from payment. Failed/stale reads
show unavailable/as-of rather than zero, with independent section loading/errors.

| Experience | Operator | Tenant | Owner |
| --- | --- | --- | --- |
| Rent | All managed leases, balances, allocations and exceptions | Granted lease balance and eligible payment amounts | Authorized properties/leases, rent activity and relevant totals |
| Late fees | Configure/preview/review/assess/waive/correct through FIN-009 | Published assessed charge and calculation basis; no assessment power | Published assessed charge/basis in authorized property context; no assessment power |
| Lease terms | Own contractual changes and select published terms/documents | Own lease's published rent, dates, obligations and approved documents | Authorized property's published lease terms; exclude unnecessary tenant personal evidence |
| Payment | PAY-001 collections/reconciliation and PAY-002 authorized outgoing routes | PAY-001 own authorization, payment/autopay, status/history/receipts/help | PAY-002 own authorized outgoing routes, recipient setup/status and incoming-payment history |
| Report issue/concern | Triage/respond through Maintenance or Owner management | Submit and follow own lease/property issues | Submit and follow own property concerns |
| Reports | Current Finance sources and owner statement workflows | Own payment history/receipts | Explicit-period authorized reports/statements with source drill-down/download |

Reuse responsive light/dark components, keyboard navigation, clear selected workspace/
property/lease, revision conflicts and original-operation recovery. Multiple devices may
act as the same identity; unknown outcomes require status lookup, never a new payment.
Only operators subscribe. Under the [subscription contract](../hosting/design/mvp/workspace-subscriptions.md), basic tenant and owner access is included on all paid tiers and eligible commercial trials once qualified.
Pilot 0 remains excluded. Provider eligibility, grants and payment reconciliation stay independent.
Unit capacity alone never revokes portal grants. On expiry stop new paid operations while preserving required historical access and payment wind-down.

Managed identity verifies issuer/subject; an operator-issued effective lease/owner
relationship grant authorizes access. Invite/revoke/rebind with revision and audit,
exclude former/future parties' data and revalidate on every request/download. A shared
email or guessed property ID is not a grant. General staff roles and public submission
links are not prerequisites. Tenant and owner sessions cannot inherit operator authority.

## PORTAL-001 — tenant slices

| Order | Delivery | Acceptance |
| --- | --- | --- |
| T01 | Operator participant invitation/grants/publication plus tenant enrollment/recovery, lease selection and shell | Exact host/issuer/grant; cross-lease/role denial; former tenant history narrowly bounded; revocation effective across devices. Reuse PAY-001 identity slice, not a second login system. |
| T02 | Rent, published lease terms and late-fee read composition; matching operator review/publication controls | Same Finance cents, revisions, due dates/property zone and assessed fee basis on both sides. Published fields/documents only; no internal notes, screening data or cotenant bank details. |
| T03 | Embed PAY-001 payment/history/help/autopay, adding assessed-fee allocation only after FIN-009 integration qualifies | Preview separates rent/fees, discloses order and consent, shows recipient/method/processing. No redirect-as-success or duplicate income. Preserve PAY-001 accounting/lifecycle/live-funds gates. |
| T04 | Report issue, safe evidence upload, receipt/status/follow-up and operator handling | Resolve property/lease/reporter from grant. Schema/size limits, idempotent submission and retained original receipt. Source-owned Maintenance issue/reporter history; attachment failure does not duplicate a committed issue. Tenant sees only published responses/status, never internal/provider private notes. |
| T05 | Full mobile/multi-device, revocation, downgrade, backup/restore and live qualification | Safe reads/history/help after collection ends; cancellation remains available; no historical grant revival. Issue submission after plan loss follows explicit current capability and never claims delivery when blocked. Show emergency contact guidance; submission is not monitored emergency dispatch. |
| T06 | Optional Zillow rental-experience review entry from the Stedana tenant portal | First verify Zillow currently supports tenant reviews for the intended rental/property or manager and that its terms allow this flow. Show an optional CTA to eligible current/former tenants and open Zillow's official submission flow; tenants author and submit directly. Do not incentivize, condition service/benefits on a review, steer sentiment, scrape Zillow, or submit on a tenant's behalf. If Zillow has no supported tenant review path, hold this slice for a scope decision. |

PORTAL-001 includes usable issue submission and tracking, not a general tenant chat or
unrestricted document library. It need not wait for INTAKE-001's later scoped-link channel.
The Zillow review entry is an external, tenant-controlled submission and is gated on a
verified official Zillow path. PAY-001 remains the sole payment engine; T01/T03 accept
its work rather than repeating it.

## PORTAL-002 — owner slices

| Order | Delivery | Acceptance |
| --- | --- | --- |
| O01 | Individual owner grants, operator publication controls, owner shell/property directory | Effective owner/property relationships, explicit historical access and revocation; multiple authorized properties selectable. Another owner's data denied, including exports and operation lookups. |
| O02 | Rent/assessed late fees/published lease terms and payment/history composition | Current source revisions/as-of and independent errors. Publish appropriate tenant details only; no tenant banking, screening evidence or operator internal notes. Separate rent, fees, expenses, received money and payout. |
| O03 | Concern submission/history/published responses and operator triage through OWNER-004 | Server-bound owner/property/reporter, safe optional evidence, duplicate-safe retry, source lifecycle and follow-up. Resolving concern does not change lease/money; no automatic provider assignment. |
| O04 | Scoped reports, statements and evidence using FIN-003 and [owner accounting A–D](owner-accounting/README.md) | Require explicit publication and exact current grant for the entire owner, scope, version and dates on every retrieval. No broad PDF for a partial grant. Distinguish property activity and owner entitlement. Exclude other ownership interests and private records. Balance/disbursement numbers require source-owned statement contracts, not a portal calculation. |
| O05 | Owner payment actions via PAY-002 and operator reconciliation | Actual owner's authorization and verified recipient/purpose; operator authority cannot silently authorize owner debit. Only provider-qualified routes visible. Incoming receipt is not payout; no separate portal ledger. |
| O06 | End-to-end privacy, mobile/device, downgrade/recovery and operational acceptance | Stable operation identities, no stale grant/session restoration, tenant/private-note exclusions, exact report totals and source links; supported reads/export retained on plan loss under current grants. |

Owner payment means the owner can authorize their own qualified payments and inspect
receipts/payouts. It does not permit collecting another party's funds or directing an
operator's bank account. Unsupported PAY-002 routes cannot be marked implemented merely
because a manual transfer can be recorded. Reports are included in PORTAL-002; advanced
configurable dashboards remain RPT-005, avoiding a circular dependency.

## FIN-009 — shared late-fee prerequisite

[Finance late fees](../modules/late-fees.md#portal-and-payment-contracts) is GA.
Portal acceptance requires the following integration checks:

1. Use source-owned assessed charges and frozen calculations in authorized lease
   or property context. Keep previews and private operator information inside
   the Operator workspace. Grant checks belong to the portal boundary.
2. Preserve separate rent and fee amounts and drill-downs. Confirm the displayed
   math and balances match Finance on all authorized views.
3. Qualify PAY-001 fee reservations, allocation, receipts and corrections against
   the Finance adapter before collecting fees. Show oldest eligible rent before
   eligible assessed fees and require separate consent for fee-inclusive autopay.

## Cross-feature validation

| Area | Required proof |
| --- | --- |
| Happy paths | Same rent/fee/terms/payment facts on all authorized portals; tenant issue and owner concern reach operator with original reporter; report totals drill down exactly. |
| Invalid combinations/privacy | Forged host/role/lease/owner/operation/download; unpublished/private fields; unsupported fee policies; expired/revoked grants; unqualified payment route; no false zero on failed reads. |
| Idempotency/concurrency | Double submit/device, issue attachment retry, fee assessment retry/changed key payload, manual receipt versus fee/payment reservation, changed source revision and provider event duplicates. |
| Rollback | Assessment/publication/submission plus audit/result rollback together; external payment unknown outcome reconciles without a second transfer. |
| Persistence/schema | Current source-owned schema/constraints, grant scope, policy snapshots, unique assessment/payment identity, integer cents and retained histories. |
| Backup/restore | Business records/files recover consistently; authority/session not revived; payment reconciliation before reopening; publication scope independently checked. |
| Performance | Bounded scoped lists/reports, set-based reads without per-property/lease fan-out; responsive async sections and bounded polling. |
| Browser/operations | Mobile/keyboard/themes, multiple devices, quota errors preserve input, stale-preview refresh, maintenance notice/drain and end-of-subscription transitions. |
