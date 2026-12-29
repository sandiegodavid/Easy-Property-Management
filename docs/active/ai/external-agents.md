# External assistant access

**Conditional sketch · 23–40 sessions for one qualified client.** Start only with at least three prospective or current customers requesting repeated concrete cross-application workflows, one demonstrably compatible client and a credible authorization, security and support model. No named client is assumed compatible. Managed AI never depends on MCP.

```mermaid
flowchart LR
  A[Qualified client] <--> M[Remote Streamable HTTP gateway]
  M <--> O[OAuth authorization]
  M --> C[Control plane routing]
  C --> W[Workspace grant and actor check]
  W --> R[Bounded redacted reads]
  W --> P[Proposal validation and receipt]
  P --> H[Needs action]
  H -->|Human in Stedana| D[Domain command]
```

## ASST-001 owns trust, MCP-001 owns transport

Use [Streamable HTTP](https://modelcontextprotocol.io/specification/latest/basic/transports) and [MCP authorization](https://modelcontextprotocol.io/specification/latest/basic/authorization). Qualify an exact protocol/client version. Use protected resource discovery, registered redirects, OAuth authorization code with PKCE, resource/audience checks and short-lived tokens. Never pass a client token to downstream services. Authenticate each operation and bind a trusted internal actor to the routed workspace. Reject wrong audience, expired/revoked grants and misrouting before context access. The gateway has no database, KMS, storage, domain-write or payment credentials.

**Settings → Connected assistants** shows client, workspace, requested tools, properties, purpose, disclosure, expiry (initial suggestion 30 days), recent use and pause/revoke. Store grant ID and revision, client, operator, workspace, allowed projections and effects, scope, expiry, status and limits. Read and propose are independent. Recheck current membership, entitlement, grant, recipient and limits for every call. Redact all PII even with OAuth. Use opaque references with local resolution. A propose-only grant conveys no underlying read access.

| Grant | First bounded tools |
|---|---|
| Read | list_open_issues, get_issue_summary, list_upcoming_appointments, list_pending_followups |
| Propose | propose_issue_update, propose_appointment, propose_followup_draft |
| Own receipt | get_proposal_status limited to the submitting grant, without unrelated business data |

## Proposing without read access

From the issue, the operator selects **Share proposal target**, an active client grant, one permitted effect and exact existing evidence. Show scope and expiry. Issue an opaque single-use handle for 15 minutes, bound server-side to client, grant revision, operator, workspace, restore generation, effect, target revision and evidence manifest. The operator transfers only the handle to the client. Never include record IDs, evidence or secrets in URLs, logs or tool responses. This requires no discovery grant or outbound work request.

Authenticate the active submitting grant first. Look up its own scoped intent key and digest before checking handle freshness. An exact retry or status lookup can recover the sanitized receipt after handle expiry or consumption. Changed reuse conflicts. A revoked grant cannot retrieve receipts. For new proposals, resolve the handle locally and check all bindings. Return the same unavailable response for stale, missing, expired, consumed or mismatched handles without revealing current revisions. Offer reissue only inside Stedana. Consume the handle atomically with proposal admission and receipt. The client gains no read permission.

A proposal binds producer identity, grant revision, intent key and digest, evidence, source revisions, permitted change and correlation. Authenticate before replay. Same key and body returns the same receipt. Changed reuse conflicts. Show external origin and exact effect in the same review queue. Acknowledgement means staged or rejected. Authenticated deep links bring the operator to Stedana for confirmation. Chat approval cannot commit. Audit reads, denials, proposal lifecycle and decisions. Revoke immediately, fence late results and revalidate outstanding proposals. Show connection health and expired/unsupported capabilities. Apply payload, request and outstanding-proposal limits. No general record search, raw evidence, financial ledger, sends, direct approvals, SQL or Admin tools.

Permit client-initiated scoped requests only under live authorization. ASST-INTAKE-001 may later supplement sources with independent evidence qualification and receipt history. Never equate agent heartbeat with mailbox coverage. Defer Stedana-initiated requests until discovery, expiry, cancellation, acknowledgement, interruption and result correlation work with a real client. No local server, tunnel or folder bridge for customers.

Test denied grants, same-client cross-workspace calls, revoked links, replay, client disconnect, missing evidence, duplicate submission and receipt isolation. Suspend on unauthorized disclosure. Stop investment if requests or repeated value do not materialize. Account for gateway/support cost independently of application inference. With discovery and reads disabled, prove all three proposal tools accept valid scoped handles. Race two keys, change the evidence, expire the handle before status lookup and revoke the grant before replay.
