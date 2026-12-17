# H07.5 — Recovery verification and Ready

Implemented for development on 2026-12-15. [Design](automated-provisioning.md#execution-and-evidence) · [Admin outbox](../../../database/admin-operations.md#invitation_outbox) · [Local profile](../../../../application/deploy/hosted-mvp/local-test/README.md#provisioning-profile)

## Delivered

- Protect rechecks the held runtime and authorized job, then asks the recovery owners to verify the Operator and Admin points. The Operator check restores encrypted content into disposable storage and compares workspace identity, SQLite integrity, business fingerprint and retained files with the live source. Control verification checks the restored assignment, authorization, reservation and host verification record. Neither restore switches a live database.
- HostedProtection uses the existing Operator and Admin capture services and downloads through their configured backup engines. Local Docker gives each assignment a separate recovery volume. The controller snapshots Admin and inventory on a separate volume and checks their hashes and restored contents. The progress history distinguishes local-only protection.
- On failure the reservation stays pending. Inspect the original result before retrying an uncertain capture. A repaired control backup can reuse the verified Operator point without rebuilding the workspace. An expired lease, mismatched receipt, superseding disable, changed revision or stale verification cannot publish Ready.
- One registry transaction records the Protect receipt with both point IDs and times, marks the job and operation successful, applies the release observation, converts the existing commitment to active, records disabled source access and protection, sets ready_for_claim and queues generation one. The worker checks a fresh proof within its 90-second lease. No separate Ready dispatch is necessary.
- The outbox holds a unique provider key, registry watermark and sender-encrypted token. The invitation stores its digest and seven-day expiry. Automatic assignments cannot use manual issuance, delivery confirmation or the legacy central claim path. The Admin progress panel shows the queued invitation and hides manual issuance.

## Focused validation

| Scope | Passed | Evidence |
| --- | ---: | --- |
| Assignment, worker, Admin control and HTTP | 46 | Empty/sample, wrong or stale proof, changed revision and disable, control capture failure and repair, receipt replay, rollback during sealing, one commitment and generation, manual bypass denial, key persistence and recipient binding |
| Admin and inventory schema | 5 | Automation ownership, uniqueness and stale schema rejection |
| Central invitation and claim regressions | 6 | Existing manual invitation, claim and retry behavior |
| Existing Docker recovery fixture | 3 | Capture, binding and reload |
| Disposable Docker Desktop | 1 | Both assignments reached Ready with two queued rows. Empty and seeded data remained isolated. Both hosts and cross-origin requests denied business access. Unknown host returned 404. Test removed its dynamic resources. |
| Admin Playwright components | 3 | Local and hosted progress through Ready, hidden manual issuance, existing manual flow |

Ruff and format checks passed on 24 Python files. Module complexity reported no findings. Frontend lint, formatting, typecheck, Compose profile validation and diff checks passed.

Repeat the Docker case from application/ using a dedicated test daemon and the current development image.

```bash
EPM_LOCAL_IMAGE_ID=epm-local-hosting-test:dev PYTHONPATH=apps/server:deploy/hosted-mvp/local-test \
  .venv/bin/python -m pytest -q apps/server/app/modules/host_agent/tests/provision_smoke.py
```

## Qualification and handoff

No hosted deployment, email, claim or activation occurred. Hosted tests exercised both recovery services with filesystem object storage, local KMS and simulated native host effects. The Docker test used an isolated image overlay, a private probe transport and a test sender key. It did not start the entire Compose stack. The local key initializer was tested separately.

Keep automatic creation disabled. The protected hosted composition must supply the scoped Operator service resolver, off-host control service and sender public key before rollout. Without the public key the worker stops at Protect. A missing recovery owner cannot verify the step. The development Admin schema assumes fresh stores. Preserve existing installations.

H07.6 must protect the exact post-Ready generation and dispatch journal before sending, enforce expiry and purge rules, and implement delivery and reissue. The envelope is URL-safe base64 of the ephemeral X25519 public key, 12-byte nonce and AES-GCM ciphertext with tag. Use HKDF-SHA256 with info epm/invitation/v1 and the ordered authenticated fields in provision_ready.sealed_generation. H07.7 owns automatic claim and activation. H07.8 owns deployment qualification.
