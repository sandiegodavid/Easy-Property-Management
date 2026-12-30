# Transport, secrets and disclosure

**Planned access boundary.** [Temporary onboarding Editors](../active/onboarding/ONBOARD-001_DESIGN.md) require a verified specialist identity and explicit Primary invitation. Apply the restricted purpose across every command and commit. Preserve separate invitation, manual actor, preparer, authorizer, job, download and revocation events. Exclude raw sources and temporary corrections from enduring audit payloads.

## Hosted production security boundary

Stedana is **hosted-first**. In production, [Hosted Live Architecture](../hosting/ARCHITECTURE.md) and [HOSTED-001](../hosting/design/mvp/delivery-plan.md#implementation-slices) enforce registered-origin routing behind Cloudflare Tunnel + Caddy, central managed login with host-only sessions, MFA Admin, restricted container/host authority (`SO_PEERCRED` proxies, zero cloud credentials inside containers), hosted R2 evidence CSE (`STORAGE-001`: container-side chunked `AES-256-GCM` `epm-evidence-cse-v1` with KMS-wrapped workspace KEKs in `recovery.sqlite`, `epm-blob-proxy` two-phase commit leases, and server-side allowlist/magic-byte/OOXML upload verification), and server-enforced unit-based entitlements (`SUB-001`–`SUB-003`: signed `apply_policy` into `access_meta` enforced pre-commit on unit-increasing writes). Tenant/owner actors require separate source-validated grants in [PORTAL-001/002](../active/PORTALS_IMPLEMENTATION_PLAN.md). Do not treat the local-client header or a hidden navigation item as hosted authorization. Hosted scheduled backups use platform-managed GCP Cloud KMS envelope encryption and Cloudflare R2 outside business archives, not an operator-entered portable-backup passphrase.

## Local development & demo loopback transport

When running locally for development, testing, or synthetic demos (without hosted login or tenant ACL), bind HTTP only to loopback. This does not make browser-origin protection optional: a foreign website must not be able to drive local writes or read sensitive workspace content.

[Browser transport middleware](../../application/apps/server/app/platform/browser_transport.py) validates loopback Host and exact Origin before routes. Same-origin browser requests are allowed; explicit loopback development origins are an opt-in host configuration. Null/foreign origins fail closed. Forwarded headers are not trusted.

CLI HTTP writes without Origin require `X-EPM-Local-Client: 1` and no browser Fetch Metadata/Referer. The marker is intent, not authentication, and never overrides a bad Origin. Browser requests use relative API paths and never add it.

Opening a registered public SPA page from an external link is allowed for GET/HEAD requests accepting HTML without an Origin header. When supplied, Fetch Metadata must identify document navigation. This exception serves the public entry page only: API reads, writes, cross-site fetches, frames and explicit foreign Origins retain their rejection rules.

## Files and packaged content

File paths/URLs are not public capabilities. Downloads verify recorded content, return safe attachment disposition, `X-Content-Type-Options: nosniff`, and `Cache-Control: no-store`, support authenticated R2 chunked `Range` decryption (`206 Partial Content`, `Accept-Ranges: bytes`), and enforce owning links; hosted uploads enforce category size caps, MIME/magic-byte sniffing, and OOXML zip-bomb defense. Secrets, workspace files, environment files, and source maps cannot enter the packaged public build. SPA fallback serves only registered supported HTML routes; unknown API paths/assets/follow-up routes cannot receive the app entry page.

## Secrets and AI

OS credential stores or the provider's host credential chain own secrets. Workspace tables, recovery, logs, audit and portable archives must not contain keys, grants, passphrases, raw account identifiers or unrestricted file locators. Credentials and assistant authorization are independent.

AI calls require explicit capabilities, redacted governed inputs and destination disclosure; pause gates optional AI while manual workflows remain usable. Production registries are currently empty. No assistant bridge or MCP endpoint is implied by an AI connection record.

## Sensitive history and reads

[Audit](../modules/audit.md) applies distinct contextual/global disclosure policies. [Intake](../modules/intake.md) commits a fail-closed sensitive-read event before returning evidence; caller-owned source adapters expose only safe facts. Metadata search does not index raw source text, documents or recovered form payloads.

## Planned bulk disclosure

[DATA-004](../active/DATA-004_DESIGN.md#7-audit-and-support) requires fresh Primary verification, per-operation authority and durable operational audit before releasing spreadsheet data. Keep admission receipts, audit and transient output separate from the source business snapshot. Record scoped outcomes without cell contents, filenames, grants or financial totals. Revoke delivery on authority loss. Support staff can intervene without reading the data.

## Code and validation

- [Transport tests](../../application/apps/server/app/platform/tests/test_browser_transport.py).
- [Web delivery tests](../../application/apps/server/app/platform/tests/test_web_delivery.py).
- [Web packaging tests](../../application/apps/server/app/platform/tests/test_web_packaging.py).
- [File tests](../../application/apps/server/app/modules/files/tests).
- [Intake tests](../../application/apps/server/app/modules/intake/tests).

These are executable validation entry points; consult active UI acceptance and [Hosted MVP acceptance](../hosting/qualification/HOSTED_MVP_ACCEPTANCE.md) for browser and hosted security/recovery proof.
