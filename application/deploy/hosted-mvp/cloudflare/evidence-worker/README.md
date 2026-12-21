# Cloudflare Create-Only Evidence Worker (`STORAGE-001.1`)

Independently enforces create-only object writes to the `epm-evidence` R2 bucket using the native Workers R2 binding (`onlyIf: { etagDoesNotMatch: "*" }`).

## Security Properties

- **Zero R2 S3 credentials in Cloudflare Secrets:** Uses only the native `EVIDENCE_BUCKET` R2 binding scoped to `epm-evidence` (never `epm-backups`).
- **Public-key-only verification:** Verifies per-operator short-lived Ed25519 bearer tokens minted by host-side `epm-r2-cred-issuer.service` using `WORKER_TOKEN_PUBLIC_KEY_B64`.
- **Create-only enforcement:** Rejects all methods except `PUT` (`405`), validates canonical `deployments/<deployment_id>/operators/<operator_id>/blobs/<64-hex-sha256>` keys and operator prefix match (`403`), maps native `put()` returning `null` explicitly to `412 Precondition Failed` (`{"code":"blob_already_exists"}`), and maps exceptions to `503`.

## Local Tests

```bash
node --test test/worker.test.mjs
```

## Deployment

```bash
wrangler deploy --var WORKER_TOKEN_PUBLIC_KEY_B64:<base64-raw-32-byte-ed25519-public-key>
```
